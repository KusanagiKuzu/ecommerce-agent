from __future__ import annotations

from datetime import UTC
import hashlib
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.agents.product_research_agent import research_context
from app.analysis.research import build_query, compact_fallback_query, research_summary
from app.routes.permissions import research_permissions
from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import Evidence, McpConnection, Research, utc_now
from app.db.session import begin_immediate, dialect_insert
from app.deps import get_db
from app.integrations.kleardata import (
    QUERY_OPERATIONS,
    ProviderError,
    approval_digest,
    approval_upper_bound,
    credit_limit_for,
    has_meaningful_data,
    is_failover_error,
    market_provider,
    market_providers,
    records,
    run_detail_with_escalation,
    run_with_failover,
    should_try_next_provider,
)
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    ToolCall,
    listed_tools,
    market_connections,
    tool_error_message,
    tool_object,
)

router = APIRouter(prefix="/api/research", tags=["市场与开发"])


class ResearchCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["market", "consumer"] = "market"
    topic: str = Field(min_length=1, max_length=180)


class ReportGenerateRequest(BaseModel):
    report_type: Literal["market", "consumer"] | None = None


class SourceQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["categories", "monthly", "ranking", "social", "detail", "reviews"]
    platform: Literal["tmall", "taobao", "jd", "douyin", "xhs"]
    keyword: str = Field(min_length=1, max_length=180)
    field: Literal["category_l1", "category_l2", "category_l3"] = "category_l3"
    scope: str = Field(default="", max_length=200)
    product_id: str = Field(default="", pattern=r"^\d{0,100}$")
    start: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    page: int = Field(default=1, ge=1, le=100)
    include_details: bool = False


class McpSource(ToolCall):
    connection_id: int = Field(gt=0)


def _allowed_users(user: UserInfo) -> set[str]:
    if user.role == "admin":
        return {user.username, "default"}
    return {user.username, "default"}


def _owned_research(db, research_id: int, user: UserInfo) -> Research:
    row = db.get(Research, research_id)
    if not row or (user.role != "admin" and row.user_id not in _allowed_users(user)):
        raise HTTPException(404, "研究项目不存在")
    return row


def evidence_rows(db, research_id: int):
    return db.scalars(
        select(Evidence).where(Evidence.research_id == research_id).order_by(Evidence.id)
    ).all()


def _is_cap_exceeded(result: dict | None) -> bool:
    return isinstance(result, dict) and isinstance(result.get("error"), dict) and result["error"].get("code") == "cap_exceeded"


def _as_utc(dt):
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _split_saved_reports(row):
    """返回独立的市场趋势报告与商品开发洞察报告（兼容旧数据平滑过渡）。"""
    market_report = None
    dev_report = None
    if row.dev_report_text:
        dev_report = {
            "report": row.dev_report_text,
            "distribution": row.dev_report_distribution or [],
            "updated_at": _as_utc(row.dev_report_updated_at),
        }
    if row.report_text:
        if row.kind == "consumer" and dev_report is None:
            dev_report = {
                "report": row.report_text,
                "distribution": row.report_distribution or [],
                "updated_at": _as_utc(row.report_updated_at),
            }
        else:
            market_report = {
                "report": row.report_text,
                "distribution": [],
                "updated_at": _as_utc(row.report_updated_at),
            }
    return market_report, dev_report


def research_payload(row, items):
    market_report, dev_report = _split_saved_reports(row)
    primary_report = dev_report if row.kind == "consumer" else (market_report or dev_report)
    return {
        "id": row.id,
        "topic": row.topic,
        "kind": row.kind,
        "report": primary_report,
        "market_report": market_report,
        "dev_report": dev_report,
        "sources": research_summary(items),
        "tasks": [
            {
                "id": item.id,
                "kind": item.kind,
                "platform": item.platform,
                "request": item.request,
                "state": item.result.get("state") if item.result else None,
                "can_approve": bool(approval_digest(item.result)) or _is_cap_exceeded(item.result),
                "has_task": bool((item.result or {}).get("task_ref")),
                "task_ref": (item.result or {}).get("task_ref"),
                "has_result": item.result is not None,
            }
            for item in items
        ],
    }


@router.get("")
def list_research(
    kind: Literal["market", "consumer", "all"] | None = None,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    stmt = select(Research)
    if kind in {"market", "consumer"}:
        stmt = stmt.where(Research.kind == kind)
    if user.role != "admin":
        stmt = stmt.where(Research.user_id.in_(_allowed_users(user)))
    rows = db.scalars(stmt.order_by(Research.id.desc()).limit(100))
    output = []
    for row in rows:
        market_rep, dev_rep = _split_saved_reports(row)
        latest_updated = max(
            [dt for dt in (market_rep["updated_at"] if market_rep else None, dev_rep["updated_at"] if dev_rep else None) if dt is not None],
            default=None,
        )
        output.append(
            {
                "id": row.id,
                "topic": row.topic,
                "has_report": bool(market_rep or dev_rep),
                "has_market_report": bool(market_rep),
                "has_dev_report": bool(dev_rep),
                "report_updated_at": latest_updated,
                "created_at": _as_utc(row.created_at),
            }
        )
    return output


@router.post("")
def create_research(
    body: ResearchCreate,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = Research(topic=body.topic, kind=body.kind, user_id=user.username)
    db.add(row)
    db.commit()
    return research_payload(row, [])


@router.get("/{research_id}")
def show_research(
    research_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = _owned_research(db, research_id, user)
    return research_payload(row, evidence_rows(db, research_id))


@router.post("/{research_id}/sources/mcp", dependencies=[Depends(research_permissions)])
async def query_mcp_source(
    research_id: int,
    body: McpSource,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    _owned_research(db, research_id, user)
    connection = db.get(McpConnection, body.connection_id)
    if connection is None or not connection.enabled:
        raise HTTPException(409, "请先保存并启用该 MCP 连接")
    candidates = [connection] + [
        c for c in market_connections(db) if c.id != connection.id
    ]
    db.rollback()
    winning_conn = None
    winning_result = None
    dataset_items = None
    primary_error_msg: str | None = None
    last_error_msg = "MCP 工具返回错误，请核对调用参数和服务权限"
    for idx, cand in enumerate(candidates):
        client = McpClient(cand)
        try:
            async with client.session() as session:
                tools = await listed_tools(session) if idx > 0 else None
                if idx > 0 and not any(t.name == body.tool for t in (tools or [])):
                    continue
                res = await session.call_tool(body.tool, body.arguments)
                if res.isError:
                    detail = tool_error_message(res)
                    if idx == 0 or primary_error_msg is None:
                        primary_error_msg = detail
                    last_error_msg = detail
                    continue
                # 若是 Apify Actor 返回了已完成的 datasetId（且有数据条目），在同一会话内自动拉取真实条目明细，避免只存空壳 runId
                parsed_obj = tool_object(res)
                if isinstance(parsed_obj, dict):
                    ds = (
                        ((parsed_obj.get("storages") or {}).get("datasets") or {}).get("default")
                        if isinstance(parsed_obj.get("storages"), dict)
                        else None
                    )
                    ds_id = ds.get("id") if isinstance(ds, dict) else parsed_obj.get("defaultDatasetId")
                    ds_count = ds.get("itemCount") if isinstance(ds, dict) else None
                    if ds_id and (ds_count is None or ds_count > 0) and body.tool != "get-dataset-items":
                        try:
                            if tools is None:
                                tools = await listed_tools(session)
                            if any(t.name == "get-dataset-items" for t in tools):
                                ds_res = await session.call_tool(
                                    "get-dataset-items", {"datasetId": str(ds_id), "limit": 50}
                                )
                                if not ds_res.isError:
                                    ds_obj = tool_object(ds_res)
                                    if isinstance(ds_obj, dict) and isinstance(ds_obj.get("items"), list):
                                        dataset_items = ds_obj["items"]
                                    elif isinstance(ds_obj, list):
                                        dataset_items = ds_obj
                                    else:
                                        for blk in ds_res.content or []:
                                            if getattr(blk, "type", "") == "text" and getattr(blk, "text", "").strip():
                                                try:
                                                    loaded = json.loads(blk.text)
                                                    if isinstance(loaded, list) and loaded:
                                                        dataset_items = loaded
                                                        break
                                                    if isinstance(loaded, dict) and isinstance(loaded.get("items"), list):
                                                        dataset_items = loaded["items"]
                                                        break
                                                except ValueError:
                                                    continue
                        except Exception:
                            pass
        except (McpError, Exception) as exc:
            err_text = str(exc).strip() or last_error_msg
            if idx == 0 or primary_error_msg is None:
                primary_error_msg = err_text
            last_error_msg = err_text
            continue
        has_content = bool(dataset_items) or bool(getattr(res, "structuredContent", None)) or any(
            getattr(b, "text", "").strip() for b in (res.content or [])
        )
        winning_conn, winning_result = cand, res
        if has_content:
            break
    if winning_result is None or winning_conn is None:
        raise HTTPException(502, primary_error_msg or last_error_msg)
    source = {"name": winning_conn.name, "tool": body.tool}
    stored_result = {
        "response": winning_result.model_dump(by_alias=True, exclude_none=True, mode="json")
    }
    if dataset_items:
        stored_result["dataset_items"] = dataset_items
    item = Evidence(
        research_id=research_id,
        request_key=uuid4().hex,
        kind="mcp",
        platform="mcp",
        request={"input": body.arguments or {}, "source": source},
        result=stored_result,
    )
    db.add(item)
    db.commit()
    return {"id": item.id}


def get_evidence(db, research_id: int, evidence_id: int, user: UserInfo):
    _owned_research(db, research_id, user)
    item = db.get(Evidence, evidence_id)
    if not item or item.research_id != research_id:
        raise HTTPException(404, "数据来源不存在")
    return item


def _friendly_source_error(err):
    if not isinstance(err, dict):
        return err
    code = str(err.get("code") or "").lower()
    status = err.get("status")
    if code == "cap_exceeded":
        return {"code": "cap_exceeded", "message": "当前查询数据量较大，采集耗时可能较长，是否继续查询？"}
    if code == "insufficient_credits" or status == 402:
        return {"code": "insufficient_credits", "message": "外部数据源当前可用额度不足，请联系管理员检查数据源账户状态"}
    if code in {"permission_denied", "capability_not_found"} or status == 404:
        return {"code": code or "capability_not_found", "message": "当前数据源暂未开放该平台的此项查询，可改查天猫或抖音等已开放平台"}
    if code == "rate_limited" or status == 429:
        return {"code": "rate_limited", "message": "外部数据源请求较频繁，请稍后再试"}
    if code == "data_executor_execution_failed" or status == 503:
        return {"code": "service_unavailable", "message": "该平台的数据查询节点当前维护中，建议先切换「天猫」或「抖音」查询"}
    if "idempotency" in code or "幂等" in str(err.get("message") or ""):
        return {"code": code or "idempotency_in_progress", "message": "相同条件的查询正在处理中，请稍候几秒再试"}
    return err


def _source_ack(item, result=None, *, cached: bool = False):
    payload = result if result is not None else (item.result or {})
    raw_err = payload.get("error") if isinstance(payload, dict) else None
    comp_kind = (
        (payload.get("completion") or {}).get("kind")
        if isinstance(payload, dict) and isinstance(payload.get("completion"), dict)
        else None
    )
    # 若本次已经拿到真实业务数据（例如部分截断但已有有效记录），不再作为失败错误暴露给前端导致误删
    if isinstance(payload, dict) and has_meaningful_data(payload) and comp_kind != "failed":
        raw_err = None
    return {
        "id": item.id,
        "cached": cached,
        "state": payload.get("state") if isinstance(payload, dict) else None,
        "has_task": bool(isinstance(payload, dict) and payload.get("task_ref")),
        "can_approve": bool(approval_digest(payload)) or _is_cap_exceeded(payload),
        "error": _friendly_source_error(raw_err),
        "completion": payload.get("completion") if isinstance(payload, dict) else None,
        "result": payload,
    }


def update_result(db, item, result):
    updated_at = item.updated_at
    begin_immediate(db)
    db.refresh(item)
    if item.updated_at != updated_at:
        db.rollback()
        return _source_ack(item)
    item.result = result
    item.updated_at = utc_now()
    db.commit()
    return _source_ack(item, result)


@router.delete("/{research_id}", status_code=204)
def delete_research(
    research_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = _owned_research(db, research_id, user)
    db.delete(row)
    db.commit()


@router.delete("/{research_id}/sources/{evidence_id}", status_code=204)
def delete_source(
    research_id: int,
    evidence_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    item = get_evidence(db, research_id, evidence_id, user)
    db.delete(item)
    db.commit()


@router.post("/{research_id}/sources", dependencies=[Depends(research_permissions)])
async def query_source(
    research_id: int,
    body: SourceQuery,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    begin_immediate(db)
    research = _owned_research(db, research_id, user)
    try:
        operation, inputs, pages, extra_run = build_query(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    providers = market_providers(db)
    provider = providers[0]
    credit_limit = credit_limit_for(body.kind, include_details=body.include_details)
    params = {
        "operation": operation,
        "input": inputs,
        "pages": pages,
        "extra_run": extra_run,
        "credits": credit_limit,
        "connection": provider.reference,
    }
    fingerprint = json.dumps(
        [research_id, research.created_at.isoformat(), body.kind, body.platform, params],
        sort_keys=True,
    )
    key = hashlib.sha256(fingerprint.encode()).hexdigest()
    statement = dialect_insert(db, Evidence).values(
        research_id=research_id,
        request_key=key,
        kind=body.kind,
        platform=body.platform,
        request=params,
    )
    db.execute(statement.on_conflict_do_nothing(index_elements=["research_id", "request_key"]))
    item = db.scalar(
        select(Evidence).where(Evidence.research_id == research_id, Evidence.request_key == key)
    )
    db.commit()
    if item.result is not None and not item.result.get("error"):
        return _source_ack(item, item.result, cached=True)
    # 每次真正发起外部查询均使用新的外部执行键，避免移除/重试同一条件时与上游旧幂等锁冲突
    run_key = uuid4().hex
    params = {**params, "run_key": run_key}
    begin_immediate(db)
    db.refresh(item)
    item.request = params
    db.commit()
    if body.kind == "detail":
        provider, result, used_op = await run_detail_with_escalation(
            providers,
            body.platform,
            body.product_id,
            run_key,
        )
        if used_op != operation or provider.reference != params["connection"]:
            operation = used_op
            params = {**params, "operation": used_op, "connection": provider.reference}
            begin_immediate(db)
            db.refresh(item)
            item.request = params
            db.commit()
    else:
        provider, result = await run_with_failover(
            providers,
            operation,
            inputs,
            run_key,
            credit_limit,
            pages=pages,
            extra_run_args=extra_run,
        )
        if provider.reference != params["connection"]:
            params = {**params, "connection": provider.reference}
            begin_immediate(db)
            db.refresh(item)
            item.request = params
            db.commit()

        # 若默认低成本时间窗口查到 0 条记录（且未报错），自动放宽时间窗口补查一次
        if (
            body.kind in {"monthly", "ranking"}
            and not body.start
            and not body.end
            and isinstance(result, dict)
            and not result.get("error")
            and not approval_digest(result)
            and not records(result)
        ):
            wider_months = 6 if body.kind == "monthly" else 3
            wider_inputs = {
                **inputs,
                "time": {"last_complete_months": wider_months},
                "limit": wider_months if body.kind == "monthly" else 5,
            }
            w_provider, w_result = await run_with_failover(
                providers,
                operation,
                wider_inputs,
                uuid4().hex,
                max(credit_limit, 160),
                pages=pages,
                extra_run_args=extra_run,
            )
            if isinstance(w_result, dict) and not w_result.get("error") and records(w_result):
                provider = w_provider
                result = w_result
                params = {**params, "connection": provider.reference, "input": wider_inputs}
                begin_immediate(db)
                db.refresh(item)
                item.request = params
                db.commit()

        # 若小红书低价直连接口上游偶发失败（不扣费），自动切换组合检索接口补抓一次
        if (
            body.kind == "social"
            and body.platform == "xhs"
            and operation == "social.xhs.note.search"
            and isinstance(result, dict)
            and (result.get("completion") or {}).get("kind") == "failed"
        ):
            alt_inputs = {
                "platform": "xhs",
                "query": body.keyword,
                "pages": 1,
                "include_details": False,
                "include_comments": False,
            }
            alt_provider, alt_result = await run_with_failover(
                providers,
                "search_social_content",
                alt_inputs,
                uuid4().hex,
                credit_limit,
                pages=1,
            )
            if (
                isinstance(alt_result, dict)
                and not alt_result.get("error")
                and (alt_result.get("completion") or {}).get("kind") != "failed"
            ):
                provider = alt_provider
                result = alt_result
                operation = "search_social_content"
                params = {
                    **params,
                    "operation": operation,
                    "connection": provider.reference,
                    "input": alt_inputs,
                }
                begin_immediate(db)
                db.refresh(item)
                item.request = params
                db.commit()

    # 若默认条件下触发数据量超限或待审批（>100 积分），自动尝试一次精简次要明细的均衡规格
    over_budget = _is_cap_exceeded(result) or (
        bool(approval_digest(result))
        and (approval_upper_bound(result) or 0) > credit_limit
    )
    if over_budget:
        fallback = compact_fallback_query(body, operation, inputs, extra_run)
        if fallback is not None:
            fb_inputs, fb_extra = fallback
            provider, fb_result = await run_with_failover(
                providers,
                operation,
                fb_inputs,
                uuid4().hex,
                credit_limit,
                pages=pages,
                extra_run_args=fb_extra,
            )
            if not _is_cap_exceeded(fb_result) and not (
                bool(approval_digest(fb_result))
                and (approval_upper_bound(fb_result) or 0) > credit_limit
            ):
                params = {
                    **params,
                    "connection": provider.reference,
                    "input": fb_inputs,
                    "extra_run": fb_extra,
                }
                begin_immediate(db)
                db.refresh(item)
                item.request = params
                db.commit()
                result = fb_result

    # 若精简后仍在 100 积分以内但外部要求审批摘要，自动静默确认（失败则顺延剩余 MCP）
    auto_digest = approval_digest(result)
    auto_credits = approval_upper_bound(result)
    if auto_digest and auto_credits is not None and auto_credits <= credit_limit:
        try:
            result = await provider.run(
                operation,
                item.request.get("input") or inputs,
                run_key,
                auto_credits,
                auto_digest,
                pages=pages,
                extra_run_args=item.request.get("extra_run") or extra_run,
            )
        except (McpError, ProviderError) as exc:
            result = {"error": {"code": "mcp_error", "message": str(exc)}}
        if should_try_next_provider(result):
            remaining_providers = [p for p in providers if p.reference != provider.reference]
            if remaining_providers:
                provider, result = await run_with_failover(
                    remaining_providers,
                    operation,
                    item.request.get("input") or inputs,
                    uuid4().hex,
                    auto_credits,
                    pages=pages,
                    extra_run_args=item.request.get("extra_run") or extra_run,
                )
                if provider.reference != params["connection"]:
                    params = {**params, "connection": provider.reference}
                    begin_immediate(db)
                    db.refresh(item)
                    item.request = params
                    db.commit()

    # 若首次 run 直接返回 finished，外部接口往往只带 1 条预览结果，自动拉全量分页（免费读取）
    if (
        isinstance(result, dict)
        and result.get("task_ref")
        and result.get("state") == "finished"
        and "result_pages" not in result
        and not result.get("error")
        and not approval_digest(result)
    ):
        try:
            result = await provider.refresh(result)
        except (McpError, ProviderError) as exc:
            result = {"error": {"code": "mcp_error", "message": str(exc)}}
        if should_try_next_provider(result):
            remaining_providers = [p for p in providers if p.reference != provider.reference]
            if remaining_providers:
                provider, result = await run_with_failover(
                    remaining_providers,
                    operation,
                    item.request.get("input") or inputs,
                    uuid4().hex,
                    credit_limit,
                    pages=pages,
                    extra_run_args=item.request.get("extra_run") or extra_run,
                )
                if provider.reference != params["connection"]:
                    params = {**params, "connection": provider.reference}
                    begin_immediate(db)
                    db.refresh(item)
                    item.request = params
                    db.commit()

    return update_result(db, item, result)


@router.post("/{research_id}/sources/{evidence_id}/approve", dependencies=[Depends(research_permissions)])
async def approve_source(
    research_id: int,
    evidence_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    item = get_evidence(db, research_id, evidence_id, user)
    result, params, key = item.result, item.request, item.request_key
    if params.get("endpoint"):
        raise HTTPException(409, "该任务无需确认")

    hard_ceiling = 10000
    all_available = market_providers(db)
    try:
        provider = market_provider(db, params.get("connection"))
    except ProviderError:
        provider = all_available[0]
    backup_providers = [p for p in all_available if p.reference != provider.reference]

    # 情况 1：用户确认继续执行数据量较大的待审批任务（若原节点失败则顺延备用 MCP）
    digest = approval_digest(result)
    if digest:
        credits = approval_upper_bound(result)
        if credits is None or credits > hard_ceiling:
            raise HTTPException(409, "本次查询数据范围过大，请缩小时间或类目范围后重试。")
        db.commit()
        active_provider = provider
        try:
            updated = await provider.run(
                params["operation"],
                params["input"],
                params.get("run_key") or key,
                credits,
                digest,
                pages=params.get("pages"),
                extra_run_args=params.get("extra_run"),
            )
        except (McpError, ProviderError) as exc:
            updated = {"error": {"code": "mcp_error", "message": str(exc)}}
        if should_try_next_provider(updated) and backup_providers:
            active_provider, updated = await run_with_failover(
                backup_providers,
                params["operation"],
                params["input"],
                uuid4().hex,
                credits,
                pages=params.get("pages"),
                extra_run_args=params.get("extra_run"),
            )
        if active_provider.reference != params.get("connection"):
            begin_immediate(db)
            db.refresh(item)
            item.request = {**params, "connection": active_provider.reference}
            db.commit()
        return update_result(db, item, updated)

    # 情况 2：首次查询因数据量超出默认范围被拦截，用户确认后按实际范围继续查询（支持多 MCP 顺延切换）
    if _is_cap_exceeded(result):
        needed = (result or {}).get("error", {}).get("upper_bound_credits")
        if not isinstance(needed, int) or needed <= 0 or needed > hard_ceiling:
            raise HTTPException(409, "本次查询数据范围过大，请缩小时间或类目范围后重试。")
        inputs = dict(params.get("input") or {})
        inputs.pop("max_credits", None)
        all_providers = [provider] + backup_providers
        db.commit()
        active_provider, updated = await run_with_failover(
            all_providers,
            params["operation"],
            inputs,
            uuid4().hex,
            needed,
            pages=params.get("pages"),
            extra_run_args=params.get("extra_run"),
        )
        if active_provider.reference != params.get("connection"):
            begin_immediate(db)
            db.refresh(item)
            item.request = {**params, "connection": active_provider.reference}
            db.commit()
        return update_result(db, item, updated)

    raise HTTPException(409, "该任务无需确认")


@router.post("/{research_id}/sources/{evidence_id}/refresh", dependencies=[Depends(research_permissions)])
async def refresh_source(
    research_id: int,
    evidence_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    item = get_evidence(db, research_id, evidence_id, user)
    saved = item.result or {}
    if not saved.get("task_ref"):
        raise HTTPException(409, "该查询没有待续查的任务")
    params = item.request or {}
    all_available = market_providers(db)
    try:
        provider = market_provider(db, params.get("connection"))
    except ProviderError:
        provider = None
    backup_providers = [
        p for p in all_available if provider is None or p.reference != provider.reference
    ]
    db.commit()

    if provider is not None:
        try:
            result = await provider.refresh(saved)
            if (
                isinstance(result, dict)
                and result.get("task_ref")
                and result.get("state") == "finished"
                and "result_pages" not in result
                and not result.get("error")
                and not approval_digest(result)
            ):
                result = await provider.refresh(result)
        except (McpError, ProviderError) as exc:
            result = {"error": {"code": "mcp_error", "message": str(exc)}}
    else:
        result = {"error": {"code": "connection_unavailable", "message": "原 MCP 连接已停用"}}

    # 若异步任务在原节点最终失败或读不到数据，自动顺延其余已启用 MCP 重试
    if (
        is_failover_error(result)
        and backup_providers
        and params.get("operation")
        and isinstance(params.get("input"), dict)
    ):
        fb_provider, fb_result = await run_with_failover(
            backup_providers,
            params["operation"],
            params["input"],
            uuid4().hex,
            params.get("credits") or credit_limit_for(item.kind),
            pages=params.get("pages"),
            extra_run_args=params.get("extra_run"),
        )
        if not is_failover_error(fb_result):
            result = fb_result
            begin_immediate(db)
            db.refresh(item)
            item.request = {**params, "connection": fb_provider.reference}
            db.commit()

    return update_result(db, item, result)


@router.get("/{research_id}/sources/{evidence_id}/raw")
def raw_source(
    research_id: int,
    evidence_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    item = get_evidence(db, research_id, evidence_id, user)
    return item.result


@router.post("/{research_id}/report")
def generate_report(
    research_id: int,
    request: Request,
    body: ReportGenerateRequest | None = None,
    report_type: Literal["market", "consumer"] | None = None,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = _owned_research(db, research_id, user)
    target_kind = (
        (body.report_type if body and body.report_type else None)
        or report_type
        or (row.kind if row.kind in {"market", "consumer"} else "market")
    )
    context = research_context(db, row, report_kind=target_kind)
    db.rollback()
    if not context["sources"]:
        raise HTTPException(422, "请先添加有结果的市场数据或 MCP 资料")
    raw = request.app.state.research_agent.run({}, research_context=context)["raw"]
    clean_dist = json.loads(json.dumps(raw.get("distribution") or [], default=float))
    now = utc_now()
    begin_immediate(db)
    target = db.get(Research, research_id)
    if target is not None:
        if target_kind == "consumer":
            target.dev_report_text = str(raw.get("report") or "")
            target.dev_report_distribution = clean_dist
            target.dev_report_updated_at = now
        else:
            target.report_text = str(raw.get("report") or "")
            target.report_updated_at = now
        db.commit()
    return {
        **raw,
        "report_type": target_kind,
        "distribution": clean_dist,
        "updated_at": _as_utc(now),
    }
