import asyncio
from datetime import UTC
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from app.auth.dependencies import get_current_admin, get_current_user
from app.auth.schemas import UserInfo
from app.db.models import CollectionReview, WatchPoll, utc_now, ManualCollection, McpConnection, Watch, WatchProductSearch, WatchSnapshot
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
    terminal_detail_error,
    market_provider,
    market_providers,
    run_detail_with_escalation,
    stale_quote,
    credit_exhausted,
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


def open_review(db, watch_id):
    return db.scalar(select(CollectionReview).filter_by(watch_id=watch_id, closed_at=None))


class ReviewDecision(BaseModel):
    outcome: Literal["未执行", "已结束并核对账单"]


# 单进程站点的短暂连接提示，不能作为持久化的异常或接管依据。
_read_progress: dict[int, tuple[object, str]] = {}


def watch_payload(row, review=None):
    last_error = row.last_error
    if last_error == "服务未提供可保存的竞品字段":
        last_error = "服务未提供可保存的商品字段"
    elif last_error == "insufficient_credits":
        last_error = "外部数据源可用额度不足，已停止采集，请先核实额度"
    return {
        "id": row.id,
        "name": row.name,
        "product_type": row.product_type,
        "url": row.url,
        "platform": row.platform,
        "product_id": row.product_id,
        "active": row.active,
        "last_error": last_error,
        "read_progress": _read_progress.get(row.id, (None, None))[1] if not review else None,
        "review_id": review.id if review else None,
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
    for source in sources:
        provider = KlearData(source)
        try:
            if not await provider.supports_detail_requests():
                continue
            quote = await provider.run(
                operation,
                inputs if is_task else {**inputs, "dry_run": True},
                f"watch-search-{search_id}" if is_task else f"watch-preview-{search_id}",
                credits=0 if is_task else None,
            )
        except Exception as exc:
            raise HTTPException(502, "未能确认报价，已停止搜索。") from exc
        if credit_exhausted(quote) or (isinstance(quote, dict) and stale_quote(quote)):
            raise HTTPException(409, "额度不足或报价失效，已停止搜索。")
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
    raise HTTPException(502, "已启用的 MCP 暂不支持这个平台的商品搜索。")


async def _run_watch_search(db, search, *, read_only=False):
    # 抢占发送权并在联网前落库。并发点击以及超时后同一请求均只允许续读。
    db.commit()
    begin_immediate(db)
    search = db.scalar(select(WatchProductSearch).filter_by(id=search.id)
                       .execution_options(populate_existing=True).with_for_update())
    if search is None:
        raise HTTPException(404, "商品搜索不存在。")
    if search.items is not None:
        return {"items": search.items}
    reference = search.connection
    platform = reference.get("platform", "jd")
    task_ref = reference.get("task_ref")
    if reference.get("blocked"):
        raise HTTPException(409, "原搜索需要重新核实报价或额度，未重复提交。")
    if not task_ref and reference.get("submitted"):
        raise HTTPException(409, "已发送查询，结果未确认。请核对原任务，未重复提交。")
    if not task_ref and read_only:
        raise HTTPException(409, "商品搜索尚未启动。")
    try:
        provider = market_provider(db, search.connection)
    except ProviderError as exc:
        raise HTTPException(409, "原数据源不可用，未改用其他连接。") from exc
    key = (
        f"watch-search-{search.id}"
        if "platform" in reference
        else f"jd-watch-search-{search.id}"
    )
    operation, inputs = _watch_search_input(platform, search.keyword)
    credits = search.credits
    if credits > MCP_QUERY_CREDIT_LIMIT:
        raise HTTPException(409, "本次搜索数据范围过大，请缩小搜索关键词后重试。")
    if not task_ref:
        quote = reference.get("quote")
        if quote and (stale_quote(quote) or not approval_digest(quote)):
            raise HTTPException(409, "原报价已失效，未提交查询。")
        reference = {**reference, "submitted": True}
        search.connection = reference
    db.commit()

    # 状态读取永远不能创建新任务。报价变更也不能沿用原选择自动确认。
    try:
        if task_ref:
            result = await provider.refresh({"task_ref": task_ref})
        else:
            result = await provider.run(operation, inputs, key, credits=credits, digest=approval_digest(quote))
            if result.get("task_ref"):
                reference = {**reference, "task_ref": result["task_ref"]}
                search.connection = reference
                db.commit()
            if (result.get("task_ref") and result.get("state") == "finished"
                    and "result_pages" not in result and not approval_requested(result)
                    and not credit_exhausted(result)):
                result = await provider.refresh(result)
    except (McpError, ProviderError, TimeoutError) as exc:
        raise HTTPException(502, "商品查询结果未确认，请核对原任务。") from exc
    if approval_requested(result) or credit_exhausted(result):
        search.connection = {**reference, "blocked": True}
        db.commit()
    if stale_quote(result):
        raise HTTPException(409, "商品搜索报价已变更，原审批失效，未自动重试。")
    meta = result.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    if approval_requested(result) or meta.get("approval_required"):
        raise HTTPException(409, "本次搜索数据范围过大或需要额外授权，请缩小搜索关键词后重试。")
    err = result.get("error")
    if credit_exhausted(result):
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
    reviews = {r.watch_id: r for r in db.scalars(select(CollectionReview).filter_by(closed_at=None))}
    return [watch_payload(row, reviews.get(row.id)) for row in rows]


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
    row = db.get(Watch, watch_id, with_for_update=True)
    if not row:
        raise HTTPException(404, "关注的商品不存在")
    if body.active and open_review(db, watch_id):
        raise HTTPException(409, "人工接管中，请先核对原任务。")
    row.active = body.active
    db.commit()
    return watch_payload(row)


@router.delete("/{watch_id}", status_code=204)
def delete_watch(watch_id: int, db=Depends(get_db)):
    begin_immediate(db)
    row = db.get(Watch, watch_id, with_for_update=True)
    if not row:
        raise HTTPException(404, "关注的商品不存在")
    if open_review(db, watch_id) or db.get(ManualCollection, watch_id):
        raise HTTPException(409, "原采集尚未核实，不能删除原回执。")
    db.execute(delete(WatchSnapshot).where(WatchSnapshot.watch_id == row.id))
    db.delete(row)
    db.commit()


@router.get("/{watch_id}/history")
def watch_history(watch_id: int, db=Depends(get_db)):
    row = _get_watch(db, watch_id)
    items = history_items(db, row.id)
    for item in items:
        item["captured_at"] = item["captured_at"].replace(tzinfo=UTC)
    return {"watch": watch_payload(row, open_review(db, watch_id)), "history": items}


@router.post("/{watch_id}/reviews")
def take_over(watch_id: int, actor: UserInfo = Depends(get_current_admin), db=Depends(get_db)):
    begin_immediate(db)
    watch = db.get(Watch, watch_id, with_for_update=True)
    if not watch:
        raise HTTPException(404, "关注的商品不存在")
    existing = open_review(db, watch_id)
    if existing:
        return watch_payload(watch, existing)
    job = db.get(ManualCollection, watch_id, with_for_update=True)
    if not watch.last_error or (job and not job.blocked and job.task_ref):
        raise HTTPException(409, "没有可接管的异常，或原任务仍需查回执。")
    if db.scalar(select(WatchPoll.watch_id).filter_by(watch_id=watch_id, done=False).where(
            WatchPoll.claimed_at.is_not(None))):
        raise HTTPException(409, "定时采集尚在处理，请等待回执。")
    review = CollectionReview(watch_id=watch_id, actor=actor.username,
                              request_key=job.request_key if job else None, reason=watch.last_error)
    watch.active = False
    db.add(review)
    db.commit()
    return watch_payload(watch, review)


@router.post("/{watch_id}/reviews/{review_id}/close")
def close_review(watch_id: int, review_id: int, body: ReviewDecision,
                 actor: UserInfo = Depends(get_current_admin), db=Depends(get_db)):
    begin_immediate(db)
    watch = db.get(Watch, watch_id, with_for_update=True)
    review = db.get(CollectionReview, review_id, with_for_update=True)
    if not watch or not review or review.watch_id != watch_id:
        raise HTTPException(404, "接管记录不存在")
    if review.closed_at:
        if review.outcome != body.outcome:
            raise HTTPException(409, "该记录已按其他结果归档。")
        return watch_payload(watch, open_review(db, watch_id))
    job = db.get(ManualCollection, watch_id, with_for_update=True)
    if (job.request_key if job else None) != review.request_key or watch.last_error != review.reason:
        raise HTTPException(409, "原任务已变化，未解除接管。")
    if job:
        db.delete(job)
    review.closed_at, review.closed_by, review.outcome = utc_now(), actor.username, body.outcome
    watch.active = False
    watch.last_error = None
    db.commit()
    return watch_payload(watch)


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
    begin_immediate(db)
    row = db.scalar(select(Watch).filter_by(id=watch_id).with_for_update())
    if row is None:
        raise HTTPException(404, "关注的商品不存在")
    if open_review(db, watch_id):
        raise HTTPException(409, "人工接管中，未提交新采集。")
    if row.platform not in DETAIL_OPERATIONS:
        raise HTTPException(422, f"暂不支持手动采集该平台商品：{row.platform}")
    job = db.get(ManualCollection, watch_id)
    if job:
        if job.blocked or not job.task_ref:
            raise HTTPException(409, "原采集需要人工核实，未重复提交。")
        try:
            provider = market_provider(db, job.connection)
        except ProviderError as exc:
            raise HTTPException(409, "原采集连接不可用，未切换数据源。") from exc
    else:
        provider = market_providers(db)[0]
        row.last_error = None
        job = ManualCollection(watch_id=watch_id, request_key=uuid4().hex, connection=provider.reference)
        db.add(job)
    key, task_ref = job.request_key, job.task_ref
    platform, product_id = row.platform, row.product_id
    db.commit()

    token = object()

    def remember_ref(ref):
        # 首次提交后先保存任务号。即使读回执时断网或取消，后续也只能查询原任务。
        nonlocal task_ref
        if task_ref == ref:
            return
        begin_immediate(db)
        pending = db.scalar(select(ManualCollection).filter_by(watch_id=watch_id, request_key=key)
                            .execution_options(populate_existing=True).with_for_update())
        if not pending or pending.blocked or pending.task_ref not in (None, ref):
            db.rollback()
            raise ProviderError("原采集状态已变化，已停止读取")
        pending.task_ref = task_ref = ref
        db.commit()

    def show_progress(message):
        _read_progress[watch_id] = (token, message)

    if isinstance(provider, KlearData):
        provider.before_task_read = remember_ref
        provider.on_read_retry = show_progress
    try:
        if task_ref:
            payload = await provider.refresh({"task_ref": task_ref})
        else:
            _, payload, _ = await run_detail_with_escalation(
                [provider], platform, product_id, key, single_query=True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        err_msg = str(exc).strip() or f"外部数据源连接异常（{type(exc).__name__}）"
        _record_watch_error(db, watch_id, err_msg)
        status_code = 503 if isinstance(exc, McpError) else 502
        raise HTTPException(status_code, f"本次商品快照采集失败：{err_msg}") from None
    finally:
        if _read_progress.get(watch_id, (None,))[0] is token:
            _read_progress.pop(watch_id, None)

    error = payload.get("error") or payload.get("read_error")
    begin_immediate(db)
    current = db.scalar(select(ManualCollection).filter_by(watch_id=watch_id, request_key=key)
                        .execution_options(populate_existing=True).with_for_update())
    if not current or current.blocked:
        raise HTTPException(409, "采集状态已更新，请刷新查看。")
    ref = payload.get("task_ref")
    if ref and task_ref and ref != task_ref:
        raise HTTPException(409, "回执与原任务不符，未保存快照。")
    if ref:
        current.task_ref = ref
    terminal = terminal_detail_error(payload)
    current.blocked = bool(terminal) or approval_requested(payload) or credit_exhausted(payload)
    db.commit()
    if approval_requested(payload):
        msg = "采集报价已变更，原审批失效，未自动重试。" if stale_quote(payload) else "本次采集需要额外确认。"
        _record_watch_error(db, watch_id, msg)
        raise HTTPException(409, msg)
    if credit_exhausted(payload):
        msg = "外部数据源可用额度不足，已停止采集。"
        _record_watch_error(db, watch_id, msg)
        raise HTTPException(409, msg)
    if terminal:
        _record_watch_error(db, watch_id, terminal)
        raise HTTPException(502, terminal)
    if not error and payload.get("state") in {"queued", "running", "cancel_requested"}:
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

    fields = {} if error else detail_snapshot(payload)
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
    completed = db.execute(delete(ManualCollection).filter_by(watch_id=watch_id, request_key=key, blocked=False))
    if completed.rowcount != 1:
        raise HTTPException(409, "采集状态已更新，请刷新查看。")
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
