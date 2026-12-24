import asyncio
import json
import math
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import McpConnection

DEFAULT_MCP_CONNECT_TIMEOUT = 20.0
DEFAULT_MCP_READ_TIMEOUT = 60.0
DEFAULT_MCP_SESSION_TIMEOUT = 90.0
DEFAULT_MCP_TRUST_ENV = False
HANDSHAKE_RETRY_LIMIT = 1
HANDSHAKE_RETRY_BACKOFF_SECONDS = 0.2
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def _read_positive_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    text = raw.strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError:
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


def get_mcp_connect_timeout() -> float:
    return _read_positive_float_env("MCP_CONNECT_TIMEOUT", DEFAULT_MCP_CONNECT_TIMEOUT)


def get_mcp_read_timeout() -> float:
    return _read_positive_float_env("MCP_READ_TIMEOUT", DEFAULT_MCP_READ_TIMEOUT)


def get_mcp_session_timeout() -> float:
    return _read_positive_float_env("MCP_SESSION_TIMEOUT", DEFAULT_MCP_SESSION_TIMEOUT)


def get_mcp_trust_env() -> bool:
    raw = os.getenv("MCP_TRUST_ENV")
    if raw is None:
        return DEFAULT_MCP_TRUST_ENV
    return raw.strip().lower() in _TRUTHY_ENV_VALUES


class McpError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        stage: str | None = None,
        diagnostic: dict[str, Any] | str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.stage = stage
        self.diagnostic = diagnostic


STDIO_READONLY_TOOL_WHITELIST = frozenset(
    {
        "observe",
        "extract",
        "search_products",
        "product_detail",
        "product_reviews",
        "query_metrics",
        "search_values",
        "query_details",
        "search_social_content",
        "discover",
        "docs",
        "connection_status",
        "get_pricing",
        "get_usage",
        "read_page",
        "list_items",
    }
)


def is_stdio_tool_allowed(tool_name: str, *, read_only_hint: bool | None = None) -> bool:
    return bool(
        isinstance(tool_name, str)
        and tool_name in STDIO_READONLY_TOOL_WHITELIST
        and read_only_hint is not False
    )


def ensure_stdio_tool_allowed(
    tool_name: str, *, read_only_hint: bool | None = None
) -> None:
    if not is_stdio_tool_allowed(tool_name, read_only_hint=read_only_hint):
        raise McpError(f"stdio MCP 工具 '{tool_name}' 不在只读白名单中，已禁止调用")


class ToolCall(BaseModel):
    tool: str = Field(min_length=1, max_length=255)
    arguments: dict = Field(default_factory=dict)


def market_connections(db) -> list[McpConnection]:
    """按优先级返回全部已启用的 MCP 连接（任一节点报错或无数据时自动按顺序向后切换）。"""
    if not hasattr(db, "scalars"):
        return []
    ordered = list(
        db.scalars(
            select(McpConnection)
            .where(McpConnection.enabled.is_(True))
            .order_by(
                McpConnection.market_source.desc(),
                McpConnection.priority.asc(),
                McpConnection.id.asc(),
            )
        )
    )
    result: list[McpConnection] = []
    seen_ids: set[int] = set()
    for connection in ordered:
        if connection.id in seen_ids:
            continue
        result.append(connection)
        seen_ids.add(connection.id)
    return result


def market_connection(db):
    conns = market_connections(db)
    return conns[0] if conns else None


def _iter_exception_chain(exc: BaseException | None) -> list[BaseException]:
    if exc is None:
        return []
    visited: set[int] = set()
    stack: list[BaseException] = [exc]
    chain: list[BaseException] = []
    while stack:
        current = stack.pop()
        obj_id = id(current)
        if obj_id in visited:
            continue
        visited.add(obj_id)
        chain.append(current)
        if current.__context__ is not None:
            stack.append(current.__context__)
        if current.__cause__ is not None:
            stack.append(current.__cause__)
        if isinstance(current, BaseExceptionGroup):
            for child in reversed(current.exceptions):
                stack.append(child)
    return chain


def _leaf_exceptions(exc: BaseException | None) -> list[BaseException]:
    """展开 BaseExceptionGroup 的叶子异常（不沿 __context__ 追溯，用于区分真实任务取消与内部子任务故障）。"""
    if exc is None:
        return []
    leaves: list[BaseException] = []
    stack: list[BaseException] = [exc]
    visited: set[int] = set()
    while stack:
        current = stack.pop()
        obj_id = id(current)
        if obj_id in visited:
            continue
        visited.add(obj_id)
        if isinstance(current, BaseExceptionGroup):
            for child in reversed(current.exceptions):
                stack.append(child)
        else:
            leaves.append(current)
    return leaves


def _is_pure_cancellation(exc: BaseException) -> bool:
    """仅当异常本身为 CancelledError，或 ExceptionGroup 的全部叶子异常均为 CancelledError 时判定为外部取消。

    anyio TaskGroup 在后台网络任务抛出 httpx.ConnectError 等真实异常时，会先取消内部协程再抛出
    __context__ 为 CancelledError 的 ExceptionGroup；这类情况包含真实网络故障，不应被当作外部取消放行。
    """
    if isinstance(exc, asyncio.CancelledError):
        return True
    if isinstance(exc, BaseExceptionGroup):
        leaves = _leaf_exceptions(exc)
        return bool(leaves) and all(isinstance(leaf, asyncio.CancelledError) for leaf in leaves)
    return False


def _contains_cancelled_error(exc: BaseException) -> bool:
    return any(isinstance(item, asyncio.CancelledError) for item in _iter_exception_chain(exc))


def _http_status(exc: BaseException) -> int | None:
    for item in _iter_exception_chain(exc):
        if isinstance(item, httpx.HTTPStatusError):
            return item.response.status_code
    return None


def _is_connect_or_proxy_error(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.ConnectTimeout, httpx.ConnectError, httpx.ProxyError))


def _is_retryable_handshake_error(exc: BaseException) -> bool:
    chain = _iter_exception_chain(exc)
    if any(isinstance(item, McpError) for item in chain):
        return False
    if _http_status(exc) is not None:
        return False
    return any(
        isinstance(
            item,
            (
                httpx.ConnectTimeout,
                httpx.ConnectError,
                httpx.ProxyError,
                httpx.ReadTimeout,
                httpx.TimeoutException,
                TimeoutError,
            ),
        )
        for item in chain
    )


def _resolve_positive_timeout(value: float | int | None, fallback: float) -> float:
    if isinstance(value, bool) or value is None:
        return fallback
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(parsed) or parsed <= 0:
        return fallback
    return parsed


def _resolve_http_timeout(timeout: httpx.Timeout | float | int | None = None) -> httpx.Timeout:
    default_connect = get_mcp_connect_timeout()
    default_read = get_mcp_read_timeout()
    if timeout is None:
        return httpx.Timeout(
            connect=default_connect,
            read=default_read,
            write=default_connect,
            pool=default_connect,
        )
    if isinstance(timeout, httpx.Timeout):
        connect = _resolve_positive_timeout(timeout.connect, default_connect)
        read = _resolve_positive_timeout(timeout.read, default_read)
        write = _resolve_positive_timeout(timeout.write, connect)
        pool = _resolve_positive_timeout(timeout.pool, connect)
        return httpx.Timeout(connect=connect, read=read, write=write, pool=pool)
    scalar = _resolve_positive_timeout(timeout, default_connect)
    return httpx.Timeout(connect=scalar, read=scalar, write=scalar, pool=scalar)


def create_mcp_http_client(headers=None, timeout=None, auth=None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=headers,
        auth=auth,
        follow_redirects=False,
        trust_env=get_mcp_trust_env(),
        timeout=_resolve_http_timeout(timeout),
    )


_http_client = create_mcp_http_client


def _build_mcp_error(
    exc: BaseException,
    *,
    transport: str,
    stage: str,
    has_headers: bool,
    retry_count: int,
    connect_timeout: float,
    read_timeout: float,
    session_timeout: float,
) -> McpError:
    chain = _iter_exception_chain(exc)
    status = _http_status(exc)
    exception_types = list(dict.fromkeys(type(item).__name__ for item in chain))

    if status == 401:
        error_code = "mcp_http_401"
        if has_headers:
            message = "MCP 鉴权失败（HTTP 401），请核对当前凭证是否由该服务签发且仍然有效"
        else:
            message = "MCP 服务要求鉴权（HTTP 401），请填写服务签发的 Bearer 密钥或配置鉴权请求头"
        hint = message
    elif status == 403:
        error_code = "mcp_http_403"
        message = "MCP 拒绝访问（HTTP 403），请核对账号或凭证是否有该 MCP 服务的访问权限"
        hint = message
    elif status is not None:
        error_code = f"mcp_http_{status}"
        message = f"MCP 服务返回 HTTP {status}，请核对地址和传输方式"
        hint = message
    elif transport == "stdio" and any(isinstance(item, TimeoutError) for item in chain):
        error_code = "mcp_read_timeout" if stage == "session" else "mcp_connect_timeout"
        message = "MCP stdio 连接或调用超时，已终止子进程"
        hint = message
    elif any(_is_connect_or_proxy_error(item) for item in chain):
        error_code = "mcp_connect_timeout"
        hint = "请检查公网连通性、防火墙，或尝试设置 MCP_TRUST_ENV=false 避开系统代理/TUN 冲突"
        message = f"MCP 连接或代理超时，{hint}"
    elif any(isinstance(item, httpx.ReadTimeout) for item in chain):
        error_code = "mcp_read_timeout"
        hint = "服务端查询耗时较长，可适当调大 MCP_READ_TIMEOUT 或 MCP_SESSION_TIMEOUT 后重试"
        message = f"MCP 服务端查询或读取超时，{hint}"
    elif any(isinstance(item, (TimeoutError, httpx.TimeoutException)) for item in chain):
        if stage == "connect":
            error_code = "mcp_connect_timeout"
            hint = "请检查公网连通性、防火墙，或尝试设置 MCP_TRUST_ENV=false 避开系统代理/TUN 冲突"
            message = f"MCP 连接或代理超时，{hint}"
        else:
            error_code = "mcp_read_timeout"
            hint = "服务端查询耗时较长，可适当调大 MCP_READ_TIMEOUT 或 MCP_SESSION_TIMEOUT 后重试"
            message = f"MCP 服务端查询或读取超时，{hint}"
    else:
        error_code = "mcp_connection_error"
        message = "MCP 连接或调用失败，请核对服务地址、传输方式和工具参数"
        hint = message

    diagnostic = {
        "error_code": error_code,
        "stage": stage,
        "transport": transport,
        "retry_count": retry_count,
        "trust_env": get_mcp_trust_env(),
        "connect_timeout": connect_timeout,
        "read_timeout": read_timeout,
        "session_timeout": session_timeout,
        "http_status": status,
        "exception_types": exception_types,
        "hint": hint,
    }
    return McpError(
        message,
        error_code=error_code,
        stage=stage,
        diagnostic=diagnostic,
    )


from app.services.mcp_permissions import CheckedSession, connection_ref
from app.services.tool_policy import PermissionDenied, current as permission_context


class McpClient:
    def __init__(self, connection):
        self.permission_connection = connection_ref(connection)
        self.endpoint = getattr(connection, "endpoint", "") or ""
        self.transport = connection.transport
        self.command = (getattr(connection, "command", "") or "").strip()
        raw_args = getattr(connection, "args", None) or []
        self.args = [str(item) for item in raw_args]
        raw_env = getattr(connection, "env", None) or {}
        self.env = (
            {str(k): str(v) for k, v in raw_env.items()}
            if isinstance(raw_env, dict)
            else {}
        )
        self.headers = httpx.Headers(getattr(connection, "headers", None) or {})
        api_key = getattr(connection, "api_key", "") or ""
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"

    def _checked_session(self, session, timer):
        return CheckedSession(session, self.permission_connection, timer) if permission_context.get() else session

    @asynccontextmanager
    async def session(self, timeout: float | None = None, *, handshake_retries=HANDSHAKE_RETRY_LIMIT):
        default_session_timeout = get_mcp_session_timeout()
        if timeout is None:
            session_timeout = default_session_timeout
        else:
            session_timeout = _resolve_positive_timeout(timeout, default_session_timeout)

        connect_timeout = min(get_mcp_connect_timeout(), session_timeout)
        read_timeout = min(get_mcp_read_timeout(), session_timeout)
        state: dict[str, Any] = {
            "stage": "connect",
            "yielded": False,
            "retries": 0,
        }

        try:
            if self.transport == "stdio":
                if not self.command:
                    raise McpError(
                        "MCP stdio 传输缺少可执行命令",
                        error_code="mcp_stdio_invalid",
                        stage="connect",
                    )
                params = StdioServerParameters(
                    command=self.command,
                    args=list(self.args),
                    env=self.env or None,
                )
                async with asyncio.timeout(session_timeout) as timer:
                    async with stdio_client(params) as (reader, writer):
                        state["stage"] = "initialize"
                        async with self._setup(
                            reader, writer, read_timeout=read_timeout
                        ) as session:
                            state["stage"] = "session"
                            state["yielded"] = True
                            yield self._checked_session(session, timer)
                return

            async with asyncio.timeout(session_timeout) as timer:
                for attempt in range(handshake_retries + 1):
                    try:
                        if self.transport == "sse":
                            transport = sse_client(
                                self.endpoint,
                                dict(self.headers),
                                timeout=connect_timeout,
                                sse_read_timeout=read_timeout,
                                httpx_client_factory=_http_client,
                            )
                            async with transport as (reader, writer):
                                state["stage"] = "initialize"
                                async with self._setup(
                                    reader, writer, read_timeout=read_timeout
                                ) as session:
                                    state["stage"] = "session"
                                    state["yielded"] = True
                                    yield self._checked_session(session, timer)
                            return
                        else:
                            http_timeout = httpx.Timeout(
                                connect=connect_timeout,
                                read=read_timeout,
                                write=connect_timeout,
                                pool=connect_timeout,
                            )
                            async with _http_client(
                                headers=self.headers, timeout=http_timeout
                            ) as client:
                                async with streamable_http_client(
                                    self.endpoint, http_client=client
                                ) as streams:
                                    state["stage"] = "initialize"
                                    async with self._setup(
                                        streams[0], streams[1], read_timeout=read_timeout
                                    ) as session:
                                        state["stage"] = "session"
                                        state["yielded"] = True
                                        yield self._checked_session(session, timer)
                            return
                    except BaseException as exc:
                        if isinstance(exc, (KeyboardInterrupt, SystemExit)) or _is_pure_cancellation(exc):
                            raise
                        if (
                            state["yielded"]
                            or attempt >= handshake_retries
                            or not _is_retryable_handshake_error(exc)
                        ):
                            raise
                        state["retries"] += 1
                        state["stage"] = "connect"
                        await asyncio.sleep(HANDSHAKE_RETRY_BACKOFF_SECONDS)
        except McpError:
            raise
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if _is_pure_cancellation(exc):
                raise
            for leaf in _leaf_exceptions(exc):
                if isinstance(leaf, PermissionDenied):
                    raise leaf from None
            raise _build_mcp_error(
                exc,
                transport=self.transport,
                stage=state["stage"],
                has_headers=bool(self.headers),
                retry_count=state["retries"],
                connect_timeout=connect_timeout,
                read_timeout=read_timeout,
                session_timeout=session_timeout,
            ) from None

    @asynccontextmanager
    async def _setup(self, reader, writer, *, read_timeout: float | None = None):
        effective_read = read_timeout if read_timeout is not None else get_mcp_read_timeout()
        async with ClientSession(
            reader, writer, read_timeout_seconds=timedelta(seconds=effective_read)
        ) as session:
            await session.initialize()
            yield session


async def listed_tools(session):
    tools = []
    cursor = None
    seen = set()
    while True:
        page = await session.list_tools(cursor)
        tools.extend(page.tools)
        cursor = page.nextCursor
        if not cursor:
            return tools
        if cursor in seen:
            raise McpError("MCP 服务返回了重复的工具分页游标")
        seen.add(cursor)


def tool_object(result):
    payload = result.structuredContent
    if not isinstance(payload, dict):
        for block in result.content:
            if block.type != "text":
                continue
            try:
                value = json.loads(block.text)
            except ValueError:
                continue
            if isinstance(value, dict):
                payload = value
                break
    if isinstance(payload, dict) and set(payload) == {"result"} and isinstance(payload["result"], dict):
        return payload["result"]
    return payload if isinstance(payload, dict) else None


def tool_error_message(
    result: Any,
    default: str = "MCP 工具返回错误，请核对调用参数和服务权限",
    *,
    max_len: int = 1500,
) -> str:
    """提取 MCP 工具返回 isError=True 时的真实报错原文，方便排查参数/配额/权限问题。"""
    parts: list[str] = []
    content = getattr(result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
            continue
        if isinstance(block, dict):
            b_text = block.get("text")
            if isinstance(b_text, str) and b_text.strip():
                parts.append(b_text.strip())
                continue
        if hasattr(block, "model_dump"):
            dumped = block.model_dump(exclude_none=True, mode="json")
            if dumped:
                parts.append(json.dumps(dumped, ensure_ascii=False))
    if not parts:
        structured = getattr(result, "structuredContent", None)
        if structured not in (None, "", {}, []):
            if isinstance(structured, str):
                parts.append(structured.strip())
            else:
                try:
                    parts.append(json.dumps(structured, ensure_ascii=False))
                except TypeError:
                    parts.append(str(structured))
    merged = "\n".join(p for p in parts if p).strip()
    if not merged:
        return default
    return merged[:max_len]
