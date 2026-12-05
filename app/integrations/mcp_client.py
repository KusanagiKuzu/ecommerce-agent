import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import McpConnection


class McpError(RuntimeError):
    pass


class ToolCall(BaseModel):
    tool: str = Field(min_length=1, max_length=255)
    arguments: dict = Field(default_factory=dict)


def market_connection(db):
    chosen = db.scalar(
        select(McpConnection)
        .where(McpConnection.market_source.is_(True), McpConnection.enabled.is_(True))
        .order_by(McpConnection.priority.asc(), McpConnection.id.asc())
    )
    if chosen is not None:
        return chosen
    enabled = db.scalars(
        select(McpConnection)
        .where(McpConnection.enabled.is_(True))
        .order_by(McpConnection.priority.asc(), McpConnection.id.asc())
    )
    for connection in enabled:
        marker = f"{connection.name} {connection.endpoint}".lower()
        if "kleardata" in marker:
            return connection
    return None


def _http_status(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    if isinstance(exc, BaseExceptionGroup):
        for cause in exc.exceptions:
            status = _http_status(cause)
            if status:
                return status
    return None


def _http_client(headers=None, timeout=None, auth=None):
    return httpx.AsyncClient(
        headers=headers, auth=auth, follow_redirects=False,
        timeout=timeout or httpx.Timeout(12, read=45),
    )


class McpClient:
    def __init__(self, connection):
        self.endpoint = connection.endpoint
        self.transport = connection.transport
        self.headers = httpx.Headers(connection.headers or {})
        if connection.api_key:
            self.headers["Authorization"] = f"Bearer {connection.api_key}"

    @asynccontextmanager
    async def session(self, timeout=60):
        try:
            async with asyncio.timeout(timeout):
                if self.transport == "sse":
                    transport = sse_client(
                        self.endpoint, dict(self.headers), timeout=12, sse_read_timeout=60,
                        httpx_client_factory=_http_client,
                    )
                    async with transport as (reader, writer):
                        async with self._setup(reader, writer) as session:
                            yield session
                else:
                    async with _http_client(headers=self.headers) as client:
                        async with streamable_http_client(self.endpoint, http_client=client) as streams:
                            async with self._setup(streams[0], streams[1]) as session:
                                yield session
        except McpError:
            raise
        except TimeoutError:
            raise McpError("MCP 请求超时，请检查服务或稍后重试") from None
        except Exception as exc:
            status = _http_status(exc)
            if status == 401:
                if self.headers:
                    message = "MCP 鉴权失败（HTTP 401），请核对当前凭证是否由该服务签发且仍然有效"
                else:
                    message = "MCP 服务要求鉴权（HTTP 401），请填写服务签发的 Bearer 密钥或配置鉴权请求头"
            elif status == 403:
                message = "MCP 拒绝访问（HTTP 403），请核对账号或凭证是否有该 MCP 服务的访问权限"
            elif status:
                message = f"MCP 服务返回 HTTP {status}，请核对地址和传输方式"
            else:
                message = "MCP 连接或调用失败，请核对服务地址、传输方式和工具参数"
            raise McpError(message) from None

    @asynccontextmanager
    async def _setup(self, reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=45)) as session:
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
