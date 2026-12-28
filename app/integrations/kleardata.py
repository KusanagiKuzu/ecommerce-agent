import asyncio
from collections.abc import Mapping
from datetime import date
import hashlib
import json
import logging
import os
import re
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4
from app.db.models import McpConnection
from app.services.tool_policy import PermissionDenied
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    listed_tools,
    market_connection,
    market_connections,
    tool_error_message,
    tool_object,
)

logger = logging.getLogger(__name__)


def _env_credit_limit(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)).strip())
        return max(10, value)
    except (TypeError, ValueError):
        return default


TASK_QUERY = "电商运营工作台获取市场与商品公开数据"
MCP_QUERY_CREDIT_LIMIT = _env_credit_limit("MCP_QUERY_CREDIT_LIMIT", 100)

OPERATION_CREDIT_LIMITS = {
    "categories": ("MCP_LIMIT_CATEGORIES", 100),
    "social": ("MCP_LIMIT_SOCIAL", 100),
    "social_details": ("MCP_LIMIT_SOCIAL_DETAILS", 100),
    "detail": ("MCP_LIMIT_DETAIL", 100),
    "reviews": ("MCP_LIMIT_REVIEWS", 100),
    "monthly": ("MCP_LIMIT_MONTHLY", 100),
    "ranking": ("MCP_LIMIT_RANKING", 100),
}


def credit_limit_for(kind: str, *, include_details: bool = False) -> int:
    """按不同查询类型返回对应的单次积分保险上限（均支持通过 .env 覆盖）。"""
    key = "social_details" if kind == "social" and include_details else kind
    if key in OPERATION_CREDIT_LIMITS:
        env_name, default_val = OPERATION_CREDIT_LIMITS[key]
        return _env_credit_limit(env_name, default_val)
    return _env_credit_limit("MCP_QUERY_CREDIT_LIMIT", MCP_QUERY_CREDIT_LIMIT)
DETAIL_OPERATIONS = {
    "tmall": "commerce.taobao.product.detail.v2",
    "taobao": "commerce.taobao.product.detail.v2",
    "jd": "commerce.jd.product.detail",
    "douyin": "commerce.douyin.product.detail",
}
DETAIL_OPERATION_ESCALATION = {
    "tmall": [
        ("commerce.taobao.product.detail.v2", 100),
        ("commerce.taobao.product.detail", 100),
        ("commerce.taobao.product.detail.v3", 160),
    ],
    "taobao": [
        ("commerce.taobao.product.detail.v2", 100),
        ("commerce.taobao.product.detail", 100),
        ("commerce.taobao.product.detail.v3", 160),
    ],
    "jd": [("commerce.jd.product.detail", 120)],
    "douyin": [("commerce.douyin.product.detail", 100)],
}
REVIEW_OPERATIONS = {
    "tmall": "commerce.taobao.product.reviews",
    "taobao": "commerce.taobao.product.reviews",
    "jd": "commerce.jd.product.reviews",
}
QUERY_OPERATIONS = {"query_metrics", "search_values"}
SALES_DATASETS = {"tmall", "jd", "douyin"}


class ProviderError(McpError):
    pass


def supports_market_tools(tools):
    parameters = {tool.name: tool.inputSchema.get("properties") or {} for tool in tools}
    return ({"operation", "input", "idempotency_key"}.issubset(parameters.get("run", {}))
            and {"task_ref", "view"}.issubset(parameters.get("task", {})))


def market_provider(db, reference=None):
    if not reference:
        connection = market_connection(db)
        if connection is None:
            raise ProviderError("请在市场商品动态的「商品数据源」中选择已适配的连接，也可直接选择 MCP 工具取数")
    else:
        connection = db.get(McpConnection, reference["id"])
        if (connection is None or not connection.enabled
                or connection.revision != reference["revision"]):
            raise ProviderError("请启用创建该查询时使用的 MCP 连接，再继续读取任务")
    return KlearData(connection)


def market_providers(db, reference=None) -> list["KlearData"]:
    """返回按优先级排序的全部可用市场数据源连接列表，供自动容灾/额度切换使用。"""
    if reference:
        return [market_provider(db, reference)]
    connections = market_connections(db)
    if not connections:
        raise ProviderError("请在「MCP 对接」中配置并启用至少一个可用的市场数据源连接")
    providers = [KlearData(conn) for conn in connections]
    available = [provider for provider in providers if provider._cached_supports_run() is not False]
    if not available:
        raise ProviderError("暂无可用的市场查询连接，请检查数据源或稍后重试")
    return available


_CREDIT_EXHAUSTED_CODES = frozenset(
    {
        "insufficient_credits",
        "quota_exceeded",
    }
)


def credit_exhausted(payload: Any) -> bool:
    """判断是否因账户积分/额度耗尽失败（用于决定是否跳过更贵的详情档位）。"""
    if not isinstance(payload, dict):
        return False
    err = payload.get("error") or payload.get("read_error")
    if not isinstance(err, dict):
        return False
    code = str(err.get("code") or "").strip().lower()
    if code == "cap_exceeded":
        return False
    return code in _CREDIT_EXHAUSTED_CODES or err.get("status") == 402


def has_meaningful_data(payload: Any) -> bool:
    """判断返回载荷中是否已包含实际可用的业务数据记录。"""
    if not isinstance(payload, dict):
        return False
    if records(payload):
        return True
    for key in ("data", "values", "items", "rows", "results", "result_pages", "matches"):
        val = payload.get(key)
        if isinstance(val, list) and len(val) > 0:
            # 过滤空壳分页（如 [{"results": []}]）
            if key == "result_pages":
                if any(
                    isinstance(p, dict) and bool(p.get("results") or p.get("data") or p.get("items"))
                    for p in val
                ):
                    return True
            else:
                return True
        elif isinstance(val, dict) and len(val) > 0:
            return True
    return False


def is_failover_error(payload: Any) -> bool:
    """判断本次返回是否报错或任务失败（已有有效数据时不误判；除 cap_exceeded 外一律自动顺延下一 MCP）。"""
    if not isinstance(payload, dict):
        return True
    comp = payload.get("completion")
    comp_kind = comp.get("kind") if isinstance(comp, dict) else None
    if comp_kind == "failed" or payload.get("state") == "cancelled":
        return True
    # 若本次已经拿到真实业务数据（例如 truncated 部分截断），视为有效成功，不再浪费额度顺延重查
    if has_meaningful_data(payload):
        return False
    err = payload.get("error") or payload.get("read_error")
    if err:
        if isinstance(err, dict):
            code = str(err.get("code") or "").strip().lower()
            if code == "cap_exceeded":
                return False
        return True
    return False


def should_try_next_provider(payload: Any) -> bool:
    """判断当前 MCP 返回是否需要继续尝试下一个 MCP 连接：报错、失败或未拿到有效数据时均继续下查。"""
    if not isinstance(payload, dict):
        return True
    if approval_requested(payload) or credit_exhausted(payload):
        return False
    err = payload.get("error")
    if isinstance(err, dict) and str(err.get("code") or "").strip().lower() == "cap_exceeded":
        return False
    comp = payload.get("completion")
    comp_kind = comp.get("kind") if isinstance(comp, dict) else None
    if has_meaningful_data(payload) and comp_kind != "failed":
        return False
    if is_failover_error(payload):
        return True
    meta = payload.get("meta")
    if isinstance(meta, dict) and meta.get("status") == "preview":
        return False
    state = payload.get("state")
    task_ref = payload.get("task_ref")
    if task_ref and state in {"queued", "running", "cancel_requested"}:
        return False
    if task_ref and state == "finished" and "results" not in payload and "result_pages" not in payload:
        return comp_kind == "empty"
    if comp_kind == "empty":
        return True
    return True


def _summarize_exception(exc: BaseException) -> str:
    """将 ExceptionGroup 展开为可读的根因描述，避免日志与报错只显示 unhandled errors in a TaskGroup。"""
    if isinstance(exc, BaseExceptionGroup):
        parts: list[str] = []
        stack: list[BaseException] = list(reversed(exc.exceptions))
        while stack:
            item = stack.pop()
            if isinstance(item, BaseExceptionGroup):
                stack.extend(reversed(item.exceptions))
            else:
                msg = str(item).strip()
                parts.append(f"{type(item).__name__}: {msg}" if msg else type(item).__name__)
        if parts:
            return "; ".join(dict.fromkeys(parts))
    msg = str(exc).strip()
    return msg or type(exc).__name__


def _keep_previous(exc, operation, previous):
    code = getattr(exc, "error_code", None)
    timeout = isinstance(exc, TimeoutError) or code in {"mcp_read_timeout", "mcp_connect_timeout"}
    if previous and (timeout or code == "mcp_connection_error"):
        logger.warning("MCP %s 备用连接异常（%s），保留先前结果", operation, code or type(exc).__name__)
        return True
    if timeout or code in _CREDIT_EXHAUSTED_CODES:
        raise exc
    return False


async def run_with_failover(
    providers: list["KlearData"],
    operation: str,
    inputs: dict,
    key: str,
    credits: int | None = None,
    *,
    digest=None,
    pages=None,
    wait_seconds: int = 12,
    extra_run_args: dict | None = None,
) -> tuple["KlearData", dict]:
    """按优先级尝试连接。额度不足、拒绝或超时立即停止。"""
    import asyncio

    if not providers:
        raise ProviderError("暂无可用的市场数据源连接")
    first_empty: tuple["KlearData", dict] | None = None
    first_service_error: tuple["KlearData", dict] | None = None
    last_exc: Exception | None = None
    for idx, provider in enumerate(providers):
        attempt_key = key if idx == 0 else uuid4().hex
        try:
            result = await provider.run(
                operation,
                inputs,
                attempt_key,
                credits=credits,
                digest=digest,
                pages=pages,
                wait_seconds=wait_seconds,
                extra_run_args=extra_run_args,
            )
            # 若异步任务直接返回 finished 但尚未拉取全量结果分页，在此自动免费拉取，
            # 避免外部返回空结果/read_error 时错过顺延下一个 MCP 的机会
            if (
                isinstance(result, dict)
                and result.get("task_ref")
                and result.get("state") == "finished"
                and "result_pages" not in result
                and not approval_requested(result)
                and not is_failover_error(result)
                and not has_meaningful_data(result)
            ):
                result = await provider.refresh(result)
        except (asyncio.CancelledError, PermissionDenied):
            raise
        except Exception as exc:
            previous = first_empty or first_service_error
            if _keep_previous(exc, operation, previous):
                return previous
            last_exc = exc
            if idx + 1 < len(providers):
                logger.warning(
                    "MCP 连接 id=%s 调用异常（%s），自动顺延至下一个连接 id=%s",
                    provider.reference.get("id"),
                    _summarize_exception(exc),
                    providers[idx + 1].reference.get("id"),
                )
                continue
            break

        if credit_exhausted(result) or not should_try_next_provider(result):
            return provider, result

        if is_failover_error(result):
            if first_service_error is None:
                first_service_error = (provider, result)
            err = result.get("error") or result.get("read_error") or (result.get("completion") or {})
            if idx + 1 < len(providers):
                logger.warning(
                    "MCP 连接 id=%s 返回错误（%s），自动顺延至下一个连接 id=%s",
                    provider.reference.get("id"),
                    err.get("code") or err.get("status") or err.get("kind")
                    if isinstance(err, dict)
                    else err,
                    providers[idx + 1].reference.get("id"),
                )
                continue
        else:
            if first_empty is None:
                first_empty = (provider, result)
            if idx + 1 < len(providers):
                logger.info(
                    "MCP 连接 id=%s 返回空数据，继续顺延检查下一个连接 id=%s",
                    provider.reference.get("id"),
                    providers[idx + 1].reference.get("id"),
                )
                continue

    if first_empty is not None:
        return first_empty
    if first_service_error is not None:
        return first_service_error
    if last_exc is not None:
        if isinstance(last_exc, McpError):
            raise last_exc
        raise ProviderError(f"市场数据源连接异常：{_summarize_exception(last_exc)}") from last_exc
    raise ProviderError("所有已启用的市场数据源连接均调用失败")


def terminal_detail_error(payload):
    """已终止的采集不能生成快照。授权额度不代表实际结算。"""
    if payload.get("state") == "cancelled":
        return "商品采集已取消，未生成新快照。"
    if payload.get("state") != "finished" or _object_at(payload, "completion").get("kind") != "failed":
        return None
    failed = any(isinstance(step, dict) and step.get("reason_code") == "collection_failed"
                 for step in payload.get("steps") or [])
    reason = "供应商采集失败（collection_failed）" if failed else "商品详情任务失败"
    return reason + "，未生成新快照。价格和促销均未核实。"


def _detail_failed_or_empty(payload: Any) -> bool:
    """判断单品详情任务是否明确失败或无有效返回（可用于触发切换下一 MCP 或升级高配接口）。"""
    if not isinstance(payload, dict):
        return True
    comp = payload.get("completion")
    comp_kind = comp.get("kind") if isinstance(comp, dict) else None
    if comp_kind in {"failed", "empty"} or payload.get("state") == "cancelled":
        return True
    if payload.get("state") in {"queued", "running", "cancel_requested"} and payload.get("task_ref"):
        return False
    if has_meaningful_data(payload):
        return False
    if payload.get("error") or payload.get("read_error"):
        return True
    return True


async def run_detail_with_escalation(
    providers: list["KlearData"],
    platform: str,
    product_id: str,
    key: str,
    *,
    single_query: bool = False,
    poll_attempts: int = 5,
    poll_interval: float = 2.5,
) -> tuple["KlearData", dict, str]:
    """
    先用便宜版单品详情接口按优先级依次尝试全部已启用 MCP 连接；
    若某连接失败/异常/无有效数据则立即顺延下一个连接；若本档位全部连接均无有效数据，
    再自动按梯队升级至标准版 / 完整版接口补抓。
    返回 (winning_provider, payload, winning_operation)。
    """
    import asyncio

    chain = DETAIL_OPERATION_ESCALATION.get(platform)
    if not chain:
        op = DETAIL_OPERATIONS.get(platform)
        if not op:
            raise ProviderError(f"暂不支持采集该平台商品：{platform}")
        chain = [(op, MCP_QUERY_CREDIT_LIMIT)]

    if not providers:
        raise ProviderError("暂无可用的市场数据源连接")

    # 聊天只允许本次选择的来源和首档操作，不自动重复付费。
    if single_query:
        chain = chain[:1]
    active_providers = list(providers[:1] if single_query else providers)
    first_empty: tuple["KlearData", dict, str] | None = None
    first_service_error: tuple["KlearData", dict, str] | None = None
    last_exc: Exception | None = None

    for tier_idx, (operation, tier_credits) in enumerate(chain):
        budget = min(MCP_QUERY_CREDIT_LIMIT, tier_credits, credit_limit_for("detail"))

        for p_idx, provider in enumerate(active_providers):
            attempt_key = key if (tier_idx == 0 and p_idx == 0) else uuid4().hex
            try:
                payload = await provider.run(
                    operation,
                    {"item_id": product_id},
                    attempt_key,
                    credits=budget,
                )
                if credit_exhausted(payload):
                    return provider, payload, operation
                # 查询预算不等于对供应商新报价的审批。
                if approval_requested(payload):
                    return provider, payload, operation
                for _ in range(poll_attempts):
                    if credit_exhausted(payload) or approval_requested(payload):
                        return provider, payload, operation
                    if payload.get("state") in {"queued", "running"} and payload.get("task_ref"):
                        await asyncio.sleep(poll_interval)
                        payload = await provider.refresh(payload)
                    else:
                        break
                if (
                    isinstance(payload, dict)
                    and payload.get("state") == "finished"
                    and payload.get("task_ref")
                    and "results" not in payload
                    and "result_pages" not in payload
                    and not approval_requested(payload)
                    and not is_failover_error(payload)
                ):
                    payload = await provider.refresh(payload)
            except (asyncio.CancelledError, PermissionDenied):
                raise
            except Exception as exc:
                previous = first_empty or first_service_error
                if _keep_previous(exc, operation, previous):
                    return previous
                if single_query:
                    raise
                last_exc = exc
                logger.warning(
                    "单品详情 %s/%s (%s) 连接 id=%s 异常（%s），自动顺延下一连接",
                    platform,
                    product_id,
                    operation,
                    provider.reference.get("id"),
                    _summarize_exception(exc),
                )
                continue

            if approval_requested(payload) or not _detail_failed_or_empty(payload):
                return provider, payload, operation

            if credit_exhausted(payload):
                return provider, payload, operation

            if is_failover_error(payload) or approval_requested(payload):
                if first_service_error is None:
                    first_service_error = (provider, payload, operation)
            else:
                if first_empty is None:
                    first_empty = (provider, payload, operation)

        if tier_idx + 1 < len(chain):
            logger.warning(
                "商品 %s/%s 使用 %s 全部连接未抓到有效数据，自动升级至 %s 补抓",
                platform,
                product_id,
                operation,
                chain[tier_idx + 1][0],
            )

    if first_empty is not None:
        return first_empty
    if first_service_error is not None:
        return first_service_error
    if last_exc is not None:
        if isinstance(last_exc, McpError):
            raise last_exc
        raise ProviderError(f"市场数据源连接异常：{_summarize_exception(last_exc)}") from last_exc
    raise ProviderError("所有已启用的市场数据源连接均未能采集该商品详情")


async def _call(session, tool, arguments):
    raw = await session.call_tool(tool, arguments)
    payload = tool_object(raw)
    if payload is not None and (not raw.isError or "error" in payload or approval_requested(payload)):
        return payload
    if raw.isError:
        detail = tool_error_message(raw, default="")
        if detail:
            raise ProviderError(f"市场数据 MCP 调用 {tool} 失败：{detail}")
        raise ProviderError(f"市场数据 MCP 拒绝了 {tool} 调用，请检查服务权限和参数")
    raise ProviderError("市场数据 MCP 返回了无法识别的数据")


_MARKET_RUN_CAPABILITY_CACHE: dict[tuple, tuple[float, bool]] = {}
_MARKET_RUN_CAPABILITY_TTL = 600.0


def task_read_attempts():
    try:
        return max(1, min(5, int(os.getenv("KLEARDATA_READ_ATTEMPTS", "3"))))
    except ValueError:
        return 3


def transient_read_error(exc):
    if exc.error_code in {"mcp_connect_timeout", "mcp_read_timeout", "mcp_http_502",
                          "mcp_http_503", "mcp_http_504", "mcp_http_500", "mcp_http_408"}:
        return True
    detail = exc.diagnostic if isinstance(exc.diagnostic, dict) else {}
    return exc.error_code == "mcp_connection_error" and bool(
        {"ReadError", "WriteError", "RemoteProtocolError"} & set(detail.get("exception_types", [])))


class KlearData:
    on_read_retry = None
    before_task_read = None

    async def _read_task(self, read, value):
        # 仅重连原任务。禁用内层握手重试，避免两层次数相乘。
        limit = task_read_attempts()
        for attempt in range(1, limit + 1):
            try:
                async with self.client.session(handshake_retries=0) as session:
                    return await read(session, value)
            except McpError as exc:
                if not transient_read_error(exc):
                    raise
                if attempt == limit:
                    raise McpError(f"KlearData 原任务已尝试读取 {limit} 次，仍无法连接，未重新提交。",
                                   error_code=exc.error_code, diagnostic=exc.diagnostic, stage=exc.stage) from exc
                message = f"KlearData 连接暂时中断，正在尝试读取原任务（第 {attempt + 1}/{limit} 次），不会重新提交。"
                logger.info(message)
                if self.on_read_retry:
                    self.on_read_retry(message)
                await asyncio.sleep(2 ** (attempt - 1))

    def __init__(self, connection):
        self.client = McpClient(connection)
        self.client.headers.setdefault("Accept-Language", "zh-CN")
        self.reference = {"id": connection.id, "revision": connection.revision}
        self.market_source = bool(getattr(connection, "market_source", False))
        if not self.market_source and urlsplit(self.client.endpoint).hostname in {"mcp.apify.com", "api.apify.com"}:
            self._set_supports_run(False)

    def _cap_cache_key(self) -> tuple:
        return (self.reference.get("id"), self.reference.get("revision"), self.client.endpoint, self.market_source)

    def _cached_supports_run(self) -> bool | None:
        import time

        entry = _MARKET_RUN_CAPABILITY_CACHE.get(self._cap_cache_key())
        if entry is None:
            return None
        ts, supported = entry
        if time.monotonic() - ts > _MARKET_RUN_CAPABILITY_TTL:
            _MARKET_RUN_CAPABILITY_CACHE.pop(self._cap_cache_key(), None)
            return None
        return supported

    def _set_supports_run(self, supported: bool) -> None:
        import time

        _MARKET_RUN_CAPABILITY_CACHE[self._cap_cache_key()] = (time.monotonic(), supported)

    async def supports_detail_requests(self):
        cached = self._cached_supports_run()
        if cached is not None:
            return cached
        async with self.client.session(25) as session:
            supported = supports_market_tools(await listed_tools(session))
        self._set_supports_run(supported)
        return supported

    async def run(
        self,
        operation: str,
        inputs: dict,
        key: str,
        credits: int | None = None,
        digest=None,
        pages=None,
        *,
        wait_seconds: int = 12,
        extra_run_args: dict | None = None,
    ):
        cached_support = self._cached_supports_run()
        if cached_support is False:
            raise ProviderError("该 MCP 连接未提供标准市场查询工具 run，已跳过")
        payload = {
            "operation": operation,
            "input": inputs,
            "idempotency_key": key,
            "wait_seconds": wait_seconds,
            "task_query": TASK_QUERY,
        }
        if extra_run_args:
            payload.update(extra_run_args)
        if credits is not None:
            payload["max_credits"] = credits
        if digest:
            payload["approved_plan_digest"] = digest
        if pages is not None:
            payload["pages"] = pages
        try:
            async with self.client.session() as session:
                if cached_support is None:
                    tools = await listed_tools(session)
                    has_run = any(t.name == "run" for t in tools)
                    self._set_supports_run(has_run)
                    if not has_run:
                        raise ProviderError("该 MCP 连接未提供标准市场查询工具 run，已跳过")
                return await _call(session, "run", payload)
        except (McpError, TimeoutError):
            # 只缓存握手或工具探测失败，业务调用超时不改变已知能力。
            if cached_support is None and self._cached_supports_run() is None:
                self._set_supports_run(False)
            raise

    async def task_status(self, task_ref):
        return await self._read_task(self._status, task_ref)

    async def _status(self, session, task_ref):
        return await _call(session, "task", {"task_ref": task_ref, "view": "status", "task_query": TASK_QUERY})

    async def find_approval(self, operation, key):
        args = {"view": "status", "task_query": TASK_QUERY}
        async with self.client.session() as session:
            for _ in range(3):
                page = await _call(session, "task", args)
                for item in page.get("tasks") or []:
                    ref = item.get("task_ref")
                    if item.get("operation") != operation or item.get("state") != "awaiting_approval" or not ref:
                        continue
                    state = await _call(session, "task", {"task_ref": ref, "view": "status", "task_query": TASK_QUERY})
                    if _object_at(state, "control").get("idempotency_key") == key:
                        return state
                cursor = page.get("next_page_ref")
                if not cursor or cursor == args.get("page_ref"):
                    break
                args["page_ref"] = cursor
        return {}

    async def refresh(self, saved: dict) -> dict:
        ref = saved.get("task_ref")
        if not ref:
            return saved
        if self.before_task_read:
            self.before_task_read(ref)
        return await self._read_task(self._refresh, saved)

    async def _refresh(self, session, saved):
        ref = saved["task_ref"]
        args = {"task_ref": ref, "task_query": TASK_QUERY}
        state = await _call(session, "task", {**args, "view": "status"})
        if state.get("task_ref") not in (None, ref):
            raise ProviderError("原任务编号不匹配，已停止读取")
        if state.get("error"):
            return {**saved, "read_error": state["error"]}
        result = {**saved, **state, "task_ref": ref}
        result.pop("read_error", None)
        if state.get("state") not in {"finished", "cancelled"}:
            return result
        if not (state.get("progress") or {}).get("result_items") and (
            state.get("completion") or {}
        ).get("kind") == "failed":
            return result
        pages, cursor, seen = [], None, set()
        for _ in range(200):
            query = {**args, "view": "results"}
            if cursor:
                query["result_ref"] = cursor
            page = await _call(session, "task", query)
            if page.get("task_ref") not in (None, ref):
                raise ProviderError("结果页与原任务不匹配，已停止读取")
            if page.get("error"):
                return {**result, "read_error": page["error"], "result_pages": pages}
            pages.append(page)
            cursor = page.get("next_result_ref")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
        return {**result, "result_pages": pages, "result_truncated": bool(cursor)}


def _object_at(node, key):
    value = node.get(key)
    return value if isinstance(value, dict) else {}


def stale_quote(payload: dict) -> bool:
    error = _object_at(payload, "error")
    return any(node.get("kind") == "approval_stale" or node.get("code") == "approval_stale"
               for node in (payload, error, _object_at(payload, "control"), _object_at(error, "control")))


def approval_requested(payload: dict) -> bool:
    error = _object_at(payload, "error")
    control = _object_at(payload, "control") or _object_at(error, "control")
    return stale_quote(payload) or payload.get("state") == "awaiting_approval" or any(
        node.get("code") == "max_credits_required" or "approval" in str(node.get("code", ""))
        or node.get("kind") in {"approval_required", "approval_stale"}
        or node.get("approval_required") for node in (payload, error, control)
    )


def approval_digest(payload: dict | None) -> str | None:
    if not payload or stale_quote(payload) or not approval_requested(payload):
        return None
    error = _object_at(payload, "error")
    plan = _object_at(payload, "plan") or _object_at(error, "plan")
    control = _object_at(payload, "control") or _object_at(error, "control")
    for node in (payload, plan, control, error, _object_at(error, "details"),
                 _object_at(payload, "next_action"), _object_at(error, "next_action")):
        for key in ("approved_plan_digest", "plan_digest", "digest"):
            if isinstance(node.get(key), str) and node[key]:
                return node[key]
    return None


def approval_upper_bound(payload: dict) -> int | None:
    error = payload.get("error")
    containers = [payload.get("plan"), payload.get("billing"), payload.get("control")]
    if isinstance(error, dict):
        containers.extend((error, error.get("plan"), error.get("details")))
    for item in [payload, *containers]:
        if isinstance(item, dict):
            value = item.get("upper_bound_credits")
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
    control = _object_at(payload, "control") or _object_at(_object_at(payload, "error"), "control")
    value = control.get("max_credits")
    if control.get("kind") == "approval_required" and type(value) is int and value >= 0:
        return value
    return None


def _recover_truncated_fragment(raw: str) -> list[dict]:
    """当超大响应分片被截断导致完整 JSON 校验失败时，抢救已拉取分片中完整的社媒条目或归一化头部。"""
    recovered: list[dict] = []
    decoder = json.JSONDecoder()
    needle = '"aweme_info":{'
    pos = 0
    seen_ids: set[str] = set()
    while True:
        idx = raw.find(needle, pos)
        if idx == -1:
            break
        obj_start = idx + len('"aweme_info":')
        try:
            aweme, end_pos = decoder.raw_decode(raw, obj_start)
        except ValueError:
            pos = obj_start + 1
            continue
        pos = end_pos
        if not isinstance(aweme, dict):
            continue
        aweme_id = str(aweme.get("aweme_id") or "").strip()
        desc = str(aweme.get("desc") or "").strip()
        if not aweme_id or aweme_id in seen_ids or not desc:
            continue
        seen_ids.add(aweme_id)
        author_obj = aweme.get("author") if isinstance(aweme.get("author"), dict) else {}
        stats = aweme.get("statistics") if isinstance(aweme.get("statistics"), dict) else {}
        recovered.append(
            {
                "aweme_id": aweme_id,
                "title": desc[:140],
                "text": desc,
                "author": author_obj.get("nickname") or "",
                "engagement": {
                    "likes": stats.get("digg_count"),
                    "comments": stats.get("comment_count"),
                    "saves": stats.get("collect_count"),
                    "shares": stats.get("share_count"),
                },
                "published_at": aweme.get("create_time"),
                "url": f"https://www.douyin.com/video/{aweme_id}",
            }
        )
    if recovered:
        return recovered

    marker = ',"source_data":'
    cut = raw.find(marker)
    if cut != -1:
        for suffix in ("}}", "}"):
            try:
                parsed = json.loads(raw[:cut] + suffix)
                if isinstance(parsed, dict):
                    return [parsed]
            except ValueError:
                continue
    return []


def _resolved_items(pages):
    groups = {}
    for page in pages:
        for item in page.get("results") or []:
            if not isinstance(item, dict):
                continue
            fragment = item.get("fragment") or item
            if "json_text" in fragment and (item.get("item_ref") or fragment.get("item_ref")):
                ref = item.get("item_ref") or fragment["item_ref"]
                groups.setdefault(ref, []).append(fragment)
            else:
                yield item
    for fragments in groups.values():
        if all(isinstance(part.get("index"), int) for part in fragments):
            fragments.sort(key=lambda part: part["index"])
        raw = "".join(part["json_text"] for part in fragments)
        digest = fragments[0].get("sha256")
        if digest and hashlib.sha256(raw.encode()).hexdigest() != digest:
            for item in _recover_truncated_fragment(raw):
                yield item
            continue
        try:
            value = json.loads(raw)
            if isinstance(value, dict):
                yield value
        except ValueError:
            for item in _recover_truncated_fragment(raw):
                yield item
            continue


_GROUP_VALUE_KEYS = ("data", "rows", "items", "matches", "values")
_GROUP_META_KEYS = ("field", "name", "keyword", "kw")
_CONTAINER_KEYS = (
    "error",
    "task_ref",
    "meta",
    "data",
    "rows",
    "items",
    "results",
    "matches",
    "values",
    "additional_results",
    "searches",
)


def _group_meta(node: dict, default_name: str | None = None) -> dict[str, str]:
    meta = {
        key: node[key]
        for key in _GROUP_META_KEYS
        if isinstance(node.get(key), str) and node[key]
    }
    if default_name and "name" not in meta:
        meta["name"] = default_name
    return meta


def _is_search_group(node: object) -> bool:
    return isinstance(node, dict) and any(
        isinstance(node.get(key), (list, dict)) for key in _GROUP_VALUE_KEYS
    )


def _flatten_group_items(group: dict, default_name: str | None = None) -> list[dict]:
    meta = _group_meta(group, default_name=default_name)
    output: list[dict] = []
    for key in _GROUP_VALUE_KEYS:
        nested = group.get(key)
        if isinstance(nested, list):
            for item in nested:
                if isinstance(item, dict):
                    output.append({**meta, **item})
                elif isinstance(item, str):
                    output.append({**meta, "value": item})
            if output:
                return output
        elif isinstance(nested, dict):
            rows = records(nested)
            if rows:
                return [{**meta, **row} for row in rows]
    return output


def _extract_additional_groups(container: object) -> list[dict]:
    output: list[dict] = []
    if isinstance(container, list):
        for item in container:
            if _is_search_group(item):
                output.extend(_flatten_group_items(item))
            elif isinstance(item, dict):
                output.append(item)
    elif isinstance(container, dict):
        for name, item in container.items():
            name_str = str(name)
            if _is_search_group(item):
                output.extend(_flatten_group_items(item, default_name=name_str))
            elif isinstance(item, list):
                for entry in item:
                    if isinstance(entry, dict):
                        output.append({"name": name_str, **entry})
                    elif isinstance(entry, str):
                        output.append({"name": name_str, "value": entry})
    return output


def records(payload: dict | None) -> list[dict]:
    if not payload:
        return []
    if "result_pages" in payload:
        return list(_resolved_items(payload["result_pages"]))
    if "task_ref" in payload and "results" in payload:
        return list(_resolved_items([payload]))

    has_additional = any(key in payload for key in ("additional_results", "searches"))
    top_meta = _group_meta(payload) if has_additional else {}
    primary_rows: list[dict] = []
    for key in ("data", "rows", "items", "results", "matches", "values"):
        data = payload.get(key)
        if isinstance(data, list) and data:
            if key == "results" and any(_is_search_group(row) for row in data):
                rows: list[dict] = []
                for row in data:
                    if _is_search_group(row):
                        rows.extend(_flatten_group_items(row))
                    elif isinstance(row, dict):
                        rows.append(row)
            else:
                rows = [row for row in data if isinstance(row, dict)]
                if key in {"matches", "values"}:
                    rows.extend({"value": row} for row in data if isinstance(row, str))
            if rows:
                primary_rows = [{**top_meta, **row} for row in rows] if top_meta else rows
                break
        if isinstance(data, dict):
            rows = records(data)
            if rows:
                primary_rows = [{**top_meta, **row} for row in rows] if top_meta else rows
                break

    if has_additional:
        extra_rows: list[dict] = []
        for extra_key in ("additional_results", "searches"):
            if extra_key in payload:
                extra_rows.extend(_extract_additional_groups(payload.get(extra_key)))
        combined = primary_rows + extra_rows
        if combined:
            return combined
    elif primary_rows:
        return primary_rows

    return [] if any(key in payload for key in _CONTAINER_KEYS) else [payload]


def native_records(payload: dict) -> list[dict]:
    items = records(payload)
    raw_pages = [item["source_data"] for item in items if isinstance(item.get("source_data"), dict)]
    if raw_pages:
        return [row for data in raw_pages for row in records(data)]
    output = []
    for item in items:
        data = item.get("normalized") or item.get("data")
        if isinstance(data, dict):
            output.extend(records(data))
        else:
            output.append(item)
    return output


_CACHE_IGNORED_PARAM_KEYS = frozenset(
    {
        "dry_run",
        "max_credits",
        "request_key",
        "idempotency_key",
        "approved_plan_digest",
        "quote_token",
        "wait_seconds",
        "task_query",
    }
)
_ORDER_INSENSITIVE_LIST_KEYS = frozenset(
    {"metrics", "group_by", "filters", "values", "fields"}
)
_MONTH_PREFIX_RE = re.compile(
    r"^(\d{4})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?(?:[T\s].*)?$"
)
_DATA_THROUGH_KEYS = ("data_through", "dataThrough")
_NESTED_DATA_THROUGH_CONTAINERS = (
    "meta",
    "data",
    "coverage",
    "summary",
    "info",
    "pagination",
)
_NESTED_DATA_THROUGH_KEYS = (
    "data_through",
    "dataThrough",
    "latest_month",
    "end_month",
    "through",
)
_ROW_DATE_KEYS = (
    "data_through",
    "dataThrough",
    "month",
    "stat_month",
    "period",
    "date",
    "day",
)


def _normalize_year_month(value: Any) -> str | None:
    if isinstance(value, Mapping):
        months = [
            parsed
            for v in value.values()
            if (parsed := _normalize_year_month(v)) is not None
        ]
        return max(months) if months else None
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    match = _MONTH_PREFIX_RE.match(raw)
    if not match:
        return None
    year = int(match.group(1))
    month = int(match.group(2))
    day_text = match.group(3)
    if day_text is not None:
        try:
            date(year, month, int(day_text))
        except ValueError:
            return None
    return f"{year:04d}-{month:02d}"


def latest_closed_calendar_month(*, today: date | None = None) -> str:
    """返回指定日期（默认当天）对应的上一个已完整结束的自然月 YYYY-MM。"""
    ref_day = today or date.today()
    if ref_day.month == 1:
        return f"{ref_day.year - 1:04d}-12"
    return f"{ref_day.year:04d}-{ref_day.month - 1:02d}"


def _canonicalize_cache_value(value: Any, *, key_name: str | None = None) -> Any:
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for raw_key in sorted(value.keys(), key=lambda item: str(item)):
            str_key = str(raw_key)
            if str_key in _CACHE_IGNORED_PARAM_KEYS:
                continue
            item_val = value[raw_key]
            if item_val is None:
                continue
            if str_key == "dataset" and isinstance(item_val, str):
                normalized[str_key] = item_val.strip().lower()
            elif str_key in {"kw", "keyword"} and isinstance(item_val, str):
                normalized[str_key] = item_val.strip()
            else:
                normalized[str_key] = _canonicalize_cache_value(
                    item_val, key_name=str_key
                )
        return normalized
    if isinstance(value, (list, tuple)):
        items = [_canonicalize_cache_value(item) for item in value]
        if key_name in _ORDER_INSENSITIVE_LIST_KEYS:
            items.sort(
                key=lambda item: json.dumps(
                    item, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
            )
        return items
    return value


def normalize_cache_params(
    operation: str, params: Mapping[str, Any]
) -> tuple[str, str]:
    """过滤非业务运行期参数并对等价结构稳定归一化，返回 (dataset, sha256_hex)。"""
    dataset = str(params.get("dataset") or "").strip().lower() if isinstance(params, Mapping) else ""
    canonical_params = (
        _canonicalize_cache_value(params) if isinstance(params, Mapping) else {}
    )
    canonical_obj = {
        "operation": str(operation or "").strip(),
        "dataset": dataset,
        "params": canonical_params,
    }
    serialized = json.dumps(
        canonical_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return dataset, hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def extract_data_through(
    payload: Any, params: Mapping[str, Any] | None = None
) -> str | None:
    """从 KlearData 返回体或请求 time 参数中提取截止自然月 YYYY-MM。"""
    if isinstance(payload, Mapping):
        for key in _DATA_THROUGH_KEYS:
            parsed = _normalize_year_month(payload.get(key))
            if parsed:
                return parsed
        for container_key in _NESTED_DATA_THROUGH_CONTAINERS:
            nested = payload.get(container_key)
            if isinstance(nested, Mapping):
                for key in _NESTED_DATA_THROUGH_KEYS:
                    parsed = _normalize_year_month(nested.get(key))
                    if parsed:
                        return parsed
        row_months: list[str] = []
        for row in records(dict(payload)):
            if not isinstance(row, Mapping):
                continue
            for key in _ROW_DATE_KEYS:
                parsed = _normalize_year_month(row.get(key))
                if parsed:
                    row_months.append(parsed)
                    break
        if row_months:
            return max(row_months)

    if isinstance(params, Mapping):
        time_spec = params.get("time")
        if isinstance(time_spec, Mapping):
            for key in ("end", "month", "data_through"):
                parsed = _normalize_year_month(time_spec.get(key))
                if parsed:
                    return parsed
        for key in ("data_through", "month", "end"):
            parsed = _normalize_year_month(params.get(key))
            if parsed:
                return parsed

    return None


def is_closed_calendar_month(
    data_through: str | None, *, today: date | None = None
) -> bool:
    """严格判断 data_through 对应自然月是否严格早于 today 所在自然月。"""
    normalized = _normalize_year_month(data_through)
    if not normalized:
        return False
    ref_day = today or date.today()
    year = int(normalized[:4])
    month = int(normalized[5:7])
    return (year, month) < (ref_day.year, ref_day.month)
