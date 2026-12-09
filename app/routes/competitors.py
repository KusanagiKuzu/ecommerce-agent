import asyncio
from datetime import UTC
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import McpConnection, Watch, WatchProductSearch, WatchSnapshot
from app.db.session import begin_immediate, dialect_insert
from app.deps import get_db
from app.integrations.kleardata import (
    DETAIL_OPERATIONS,
    MCP_QUERY_CREDIT_LIMIT,
    KlearData,
    ProviderError,
    approval_digest,
    approval_requested,
    approval_upper_bound,
    is_failover_error,
    market_provider,
    market_providers,
    run_detail_with_escalation,
    run_with_failover,
    should_try_next_provider,
)
from app.integrations.market_platforms import load_market_platforms
from app.integrations.mcp_client import McpError, market_connections
from app.services.competitors import (
    WATCH_PRODUCT_URLS,
    detail_snapshot,
    group_changes,
    history_items,
    product_identity,
    watch_search_items,
)

router = APIRouter(
    prefix="/api/competitors",
    tags=["市场商品动态"],
    dependencies=[Depends(get_current_user)],
)


class WatchCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    product_type: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=180)
    url: str = Field(min_length=1, max_length=1000)


class WatchUpdate(BaseModel):
    active: bool


class ProductSearch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    keyword: str = Field(min_length=1, max_length=128)
    platform: Literal["jd", "taobao", "tmall", "douyin"] = "jd"
    request_id: UUID | None = None


class AnalysisScope(BaseModel):
    days: int = Field(default=7, ge=1, le=30)
    product_type: str = Field(default="", max_length=120)


def watch_payload(row):
    last_error = row.last_error
    if last_error == "服务未提供可保存的竞品字段":
        last_error = "服务未提供可保存的商品字段"
    elif last_error == "insufficient_credits":
        last_error = "外部数据源可用额度不足（已支持自动切换备用连接，请点击立即采集）"
    return {
        "id": row.id,
        "name": row.name,
        "product_type": row.product_type,
        "url": row.url,
        "platform": row.platform,
        "product_id": row.product_id,
        "active": row.active,
        "last_error": last_error,
    }


def _identity(url):
    try:
        return product_identity(url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _get_watch(db, watch_id):
    row = db.get(Watch, watch_id)
    if not row:
        raise HTTPException(404, "关注的商品不存在")
    return row


def _watch_search_input(platform, keyword):
    if platform == "taobao":
        return "commerce.taobao.product.search", {"keyword": keyword, "tmall": False}
    return "search_products", {"dataset": platform, "query": keyword, "limit": 10}


@router.get("/product-search/platforms")
async def watch_search_platforms(request: Request):
    available = await load_market_platforms(request.app.state.sessions)
    return [
        {"value": value, "label": label}
        for label, value in available.items()
        if value in WATCH_PRODUCT_URLS
    ]


async def _create_watch_search(db, body, search_id):
    sources = market_connections(db)
    db.commit()
    if not sources:
        raise HTTPException(409, "请先启用支持商品搜索的 MCP 连接。")
    operation, inputs = _watch_search_input(body.platform, body.keyword)
    is_task = body.platform == "taobao"
    adapted_fallback_source = None
    for source in sources:
        provider = KlearData(source)
        try:
            is_native = await provider.is_native_kleardata()
        except asyncio.CancelledError:
            raise
        except Exception:
            continue
        if not is_native:
            try:
                if adapted_fallback_source is None and await provider.supports_operation(
                    operation, inputs
                ):
                    adapted_fallback_source = provider
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            continue
        try:
            quote = await provider.run(
                operation,
                inputs if is_task else {**inputs, "dry_run": True},
                f"watch-search-{search_id}" if is_task else f"watch-preview-{search_id}",
                credits=0 if is_task else None,
            )
        except asyncio.CancelledError:
            raise
        except (McpError, ProviderError, Exception):
            continue
        if not isinstance(quote, dict) or is_failover_error(quote):
            continue
        meta = quote.get("meta") or {}
        credits = (
            approval_upper_bound(quote)
            if is_task
            else (
                meta.get("upper_bound_credits")
                if isinstance(meta, dict) and meta.get("status") == "preview"
                else None
            )
        )
        if type(credits) is not int or credits <= 0 or (
            is_task and not approval_digest(quote)
        ):
            continue
        if credits > MCP_QUERY_CREDIT_LIMIT:
            raise HTTPException(409, "本次搜索数据范围过大，请缩小搜索关键词后重试。")
        reference = {
            **provider.reference,
            "platform": body.platform,
            "quote": quote if is_task else None,
        }
        statement = (
            dialect_insert(db, WatchProductSearch)
            .values(
                id=search_id,
                keyword=body.keyword,
                connection=reference,
                credits=credits,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        db.execute(statement)
        search = db.get(WatchProductSearch, search_id)
        db.commit()
        return search
    if adapted_fallback_source is not None:
        reference = {
            **adapted_fallback_source.reference,
            "platform": body.platform,
            "quote": None,
        }
        statement = (
            dialect_insert(db, WatchProductSearch)
            .values(
                id=search_id,
                keyword=body.keyword,
                connection=reference,
                credits=0,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        db.execute(statement)
        search = db.get(WatchProductSearch, search_id)
        db.commit()
        return search
    raise HTTPException(502, "已启用的 MCP 暂不支持这个平台的商品搜索。")


async def _run_watch_search(db, search, *, read_only=False):
    if search.items is not None:
        return {"items": search.items}
    reference = search.connection
    platform = reference.get("platform", "jd")
    task_ref = reference.get("task_ref")
    if not task_ref and read_only:
        raise HTTPException(409, "商品搜索尚未启动。")
    all_available = market_providers(db)
    try:
        provider = market_provider(db, search.connection)
    except ProviderError:
        provider = all_available[0]
        task_ref = None
    backup_providers = [
        p for p in all_available if p.reference != provider.reference
    ]
    key = (
        f"watch-search-{search.id}"
        if "platform" in reference
        else f"jd-watch-search-{search.id}"
    )
    operation, inputs = _watch_search_input(platform, search.keyword)
    credits = search.credits
    if credits > MCP_QUERY_CREDIT_LIMIT:
        raise HTTPException(409, "本次搜索数据范围过大，请缩小搜索关键词后重试。")
    db.commit()

    async def _try_backups(candidates: list[KlearData]):
        nonlocal provider, key, reference
        failover_key = uuid4().hex
        fb_provider, fb_result = await run_with_failover(
            candidates,
            operation,
            inputs,
            failover_key,
            credits=credits,
        )
        if approval_requested(fb_result):
            fb_upper = approval_upper_bound(fb_result)
            fb_digest = approval_digest(fb_result)
            if fb_upper is not None and 0 < fb_upper <= MCP_QUERY_CREDIT_LIMIT and fb_digest:
                try:
                    fb_result = await fb_provider.run(
                        operation, inputs, failover_key, credits=fb_upper, digest=fb_digest
                    )
                except (McpError, ProviderError) as exc:
                    fb_result = {"error": {"code": "mcp_error", "message": str(exc)}}
        if fb_result.get("task_ref") and fb_result.get("state") == "finished" and "result_pages" not in fb_result:
            try:
                fb_result = await fb_provider.refresh(fb_result)
            except (McpError, ProviderError) as exc:
                fb_result = {"error": {"code": "mcp_error", "message": str(exc)}}
        provider = fb_provider
        key = failover_key
        reference = {**reference, **provider.reference}
        reference.pop("task_ref", None)
        begin_immediate(db)
        row_search = db.get(WatchProductSearch, search.id)
        if row_search is not None:
            row_search.connection = reference
        db.commit()
        return fb_result

    if task_ref:
        try:
            result = await provider.refresh({"task_ref": task_ref})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            result = {"error": {"code": "mcp_error", "message": str(exc)}}
        if should_try_next_provider(result) and backup_providers:
            result = await _try_backups(backup_providers)
    else:
        quote = reference.get("quote")
        try:
            result = await provider.run(
                operation, inputs, key, credits=credits, digest=approval_digest(quote)
            )
            if quote and approval_requested(result):
                ref = result.get("task_ref") or quote.get("task_ref")
                renewed = await (
                    provider.task_status(ref)
                    if ref
                    else provider.find_approval(operation, key)
                )
                updated, digest = approval_upper_bound(renewed), approval_digest(renewed)
                if renewed.get("state") in {"queued", "running", "finished"}:
                    result = renewed
                elif updated is not None and 0 < updated <= MCP_QUERY_CREDIT_LIMIT and digest:
                    result = await provider.run(
                        operation, inputs, key, credits=updated, digest=digest
                    )
            if result.get("task_ref") and result.get("state") == "finished" and "result_pages" not in result:
                result = await provider.refresh(result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            result = {"error": {"code": "mcp_error", "message": str(exc)}}
        pending_now = result.get("state") in {"queued", "running", "cancel_requested"} and bool(
            result.get("task_ref")
        )
        parsed_empty = (not pending_now) and not watch_search_items(platform, result)
        if (should_try_next_provider(result) or parsed_empty) and backup_providers:
            result = await _try_backups(backup_providers)
    meta = result.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    if approval_requested(result) or meta.get("approval_required"):
        raise HTTPException(409, "本次搜索数据范围过大或需要额外授权，请缩小搜索关键词后重试。")
    err = result.get("error")
    if isinstance(err, dict) and (err.get("code") == "insufficient_credits" or err.get("status") == 402):
        raise HTTPException(502, "外部数据源当前可用额度不足，请联系管理员检查数据源账户状态。")
    if err or result.get("read_error") or meta.get("status") == "preview":
        raise HTTPException(502, "外部数据源暂未返回可读取的商品搜索结果。")
    pending = result.get("state") in {"queued", "running", "cancel_requested"} and bool(
        result.get("task_ref")
    )
    if not pending and not any(
        isinstance(result.get(field), list)
        for field in ("data", "results", "result_pages")
    ):
        raise HTTPException(502, "MCP 暂未返回可读取的商品搜索结果。")
    begin_immediate(db)
    db.refresh(search)
    if search.items is None:
        if pending:
            search.connection = {**reference, "task_ref": result["task_ref"]}
        else:
            search.items = watch_search_items(platform, result)
    db.commit()
    return (
        {"search_id": search.id, "pending": True}
        if search.items is None
        else {"items": search.items}
    )


@router.post("/product-search")
async def search_watch_products(body: ProductSearch, db=Depends(get_db)):
    search_id = body.request_id.hex if body.request_id else uuid4().hex
    search = db.get(WatchProductSearch, search_id) or await _create_watch_search(
        db, body, search_id
    )
    if (
        search.keyword != body.keyword
        or search.connection.get("platform", "jd") != body.platform
    ):
        raise HTTPException(409, "搜索条件已更新，请重新提交搜索。")
    return await _run_watch_search(db, search)


@router.get("/product-search/{search_id}")
async def watch_search_status(search_id: UUID, db=Depends(get_db)):
    search = db.get(WatchProductSearch, search_id.hex)
    if search is None:
        raise HTTPException(404, "商品搜索不存在，请重新搜索。")
    return await _run_watch_search(db, search, read_only=True)


@router.get("")
def list_watches(db=Depends(get_db)):
    rows = db.scalars(select(Watch).order_by(Watch.id))
    return [watch_payload(row) for row in rows]


@router.get("/analysis")
def competitor_analysis(scope: AnalysisScope = Depends(), db=Depends(get_db)):
    return group_changes(db, **scope.model_dump())


@router.post("/analysis/report")
def competitor_analysis_report(
    request: Request, scope: AnalysisScope = Depends(), db=Depends(get_db)
):
    comparison = group_changes(db, **scope.model_dump(), include_evidence=True)
    if not comparison["totals"]["compared"]:
        raise HTTPException(422, "选定范围内暂无可比较的商品快照，请等待后续定时采集")
    db.rollback()
    return {
        "report": request.app.state.research_agent.analyze_competitors(
            {"scope": scope.model_dump(), **comparison},
            group=True,
        )
    }


@router.post("")
def create_watch(body: WatchCreate, db=Depends(get_db)):
    platform, product_id = _identity(body.url)
    statement = dialect_insert(db, Watch).values(
        **body.model_dump(), platform=platform, product_id=product_id, active=True
    )
    db.execute(statement.on_conflict_do_nothing(index_elements=["platform", "product_id"]))
    row = db.scalar(
        select(Watch).where(Watch.platform == platform, Watch.product_id == product_id)
    )
    db.commit()
    return watch_payload(row)


@router.patch("/{watch_id}")
def update_watch(watch_id: int, body: WatchUpdate, db=Depends(get_db)):
    begin_immediate(db)
    row = _get_watch(db, watch_id)
    row.active = body.active
    db.commit()
    return watch_payload(row)


@router.delete("/{watch_id}", status_code=204)
def delete_watch(watch_id: int, db=Depends(get_db)):
    begin_immediate(db)
    row = _get_watch(db, watch_id)
    db.execute(delete(WatchSnapshot).where(WatchSnapshot.watch_id == row.id))
    db.delete(row)
    db.commit()


@router.get("/{watch_id}/history")
def watch_history(watch_id: int, db=Depends(get_db)):
    row = _get_watch(db, watch_id)
    items = history_items(db, row.id)
    for item in items:
        item["captured_at"] = item["captured_at"].replace(tzinfo=UTC)
    return {"watch": watch_payload(row), "history": items}


def _record_watch_error(db, watch_id: int, message: str) -> None:
    try:
        db.rollback()
        begin_immediate(db)
        target = db.get(Watch, watch_id)
        if target is not None:
            target.last_error = str(message)[:500]
        db.commit()
    except Exception:
        db.rollback()


@router.post("/{watch_id}/collect")
async def collect_watch_now(watch_id: int, db=Depends(get_db)):
    row = _get_watch(db, watch_id)
    operation = DETAIL_OPERATIONS.get(row.platform)
    if not operation:
        raise HTTPException(422, f"暂不支持手动采集该平台商品：{row.platform}")
    providers = market_providers(db)
    product_id = row.product_id
    platform = row.platform
    db.commit()

    key = uuid4().hex
    try:
        provider, payload, _used_op = await run_detail_with_escalation(
            providers,
            platform,
            product_id,
            key,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        err_msg = str(exc).strip() or f"外部数据源连接异常（{type(exc).__name__}）"
        _record_watch_error(db, watch_id, err_msg)
        status_code = 503 if isinstance(exc, McpError) else 502
        raise HTTPException(status_code, f"本次商品快照采集失败：{err_msg}") from None

    error = payload.get("error") or payload.get("read_error")
    if approval_requested(payload):
        msg = "本次采集数据范围过大或需要额外确认。"
        _record_watch_error(db, watch_id, msg)
        raise HTTPException(409, msg)
    if payload.get("state") in {"queued", "running", "cancel_requested"}:
        pending_msg = "数据源仍在采集中，暂未生成新快照，请稍等几秒后再次点击「立即采集」。"
        _record_watch_error(db, watch_id, pending_msg)
        return JSONResponse(
            status_code=202,
            content={
                "ok": False,
                "status": "pending",
                "detail": pending_msg,
                "field_count": 0,
            },
        )

    fields = detail_snapshot(payload)
    if not fields:
        if isinstance(error, dict):
            code = str(error.get("code") or "").lower()
            if code == "insufficient_credits" or error.get("status") == 402:
                msg = "所有已启用的外部数据源当前可用额度均不足，请检查账户状态。"
            else:
                msg = f"外部数据源暂未返回该商品详情（{error.get('message') or code or '上游失败'}），请稍后重试。"
        elif error:
            msg = f"外部数据源暂未返回该商品详情（{error}），请稍后重试。"
        else:
            comp_kind = (payload.get("completion") or {}).get("kind")
            msg = f"数据源未返回可保存的商品字段（状态：{payload.get('state')}/{comp_kind or 'empty'}），请稍后重试。"
        _record_watch_error(db, watch_id, msg)
        raise HTTPException(502, msg)

    begin_immediate(db)
    target = _get_watch(db, watch_id)
    target.last_error = None
    snap = WatchSnapshot(
        watch_id=target.id,
        source="mcp",
        source_ref=key,
        data=fields,
        raw=payload,
    )
    db.add(snap)
    db.commit()
    return {
        "ok": True,
        "status": "completed",
        "snapshot_id": snap.id,
        "fields": fields,
        "field_count": len(fields),
        "detail": f"已完成本次商品快照采集（共保存 {len(fields)} 项商品字段）",
    }


@router.post("/{watch_id}/report")
def watch_report(watch_id: int, request: Request, db=Depends(get_db)):
    report = watch_history(watch_id, db)
    if not report["history"]:
        raise HTTPException(422, "暂无商品快照，请等待定时采集")
    report["history"] = report["history"][:25]
    db.rollback()
    return {"report": request.app.state.research_agent.analyze_competitors(report)}
