import asyncio
import re
import time

from sqlalchemy import select

from app.db.models import McpConnection
from app.integrations.kleardata import supports_market_tools
from app.integrations.mcp_adapter import infer_platforms_from_tools
from app.integrations.mcp_client import McpClient, McpError, listed_tools, tool_object


# Display names for the marketplaces handled by the native query adapter.
PLATFORM_LABELS = {
    "tmall": "天猫", "taobao": "淘宝", "jd": "京东", "douyin": "抖音",
    "xhs": "小红书", "pdd": "拼多多", "1688": "1688", "amazon": "亚马逊",
    "shopee": "Shopee", "xianyu": "闲鱼",
}
FALLBACK_KLEARDATA_PLATFORMS = {
    "天猫": "tmall", "淘宝": "taobao", "京东": "jd", "抖音": "douyin", "小红书": "xhs",
}
_PLATFORM_CACHE: dict[tuple, tuple[float, dict[str, str]]] = {}
_PLATFORM_CACHE_TTL = 300.0


def _platform_values(tool):
    properties = tool.inputSchema.get("properties") or {}
    for field in ("platform", "marketplace"):
        schema = properties.get(field)
        if not isinstance(schema, dict):
            continue
        for variant in [schema, *(schema.get("anyOf") or []), *(schema.get("oneOf") or [])]:
            if not isinstance(variant, dict):
                continue
            for value in variant.get("enum") or [variant.get("const")]:
                if isinstance(value, str) and re.fullmatch(r"[\w .+()-]{1,40}", value):
                    yield value


async def _read_platforms(connection):
    platforms = {}
    try:
        async with McpClient(connection).session(25) as session:
            tools = await listed_tools(session)
            mapped = {config["tool"] for config in (connection.capabilities or {}).values()}
            for tool in tools:
                hint = tool.annotations.readOnlyHint if tool.annotations else None
                if tool.name not in {"discover", "docs", "list_tools", "connection_status"} and (
                    hint is True or (hint is not False and tool.name in mapped)
                ):
                    for value in _platform_values(tool):
                        platforms[PLATFORM_LABELS.get(value.lower(), value)] = value
                    for label, code in infer_platforms_from_tools([tool]).items():
                        platforms.setdefault(label, code)
            discovery = next((tool for tool in tools if tool.name == "discover"
                              and (not tool.annotations or tool.annotations.readOnlyHint is not False)
                              and {"platform", "operation_id", "offset", "limit"}.issubset(
                                  tool.inputSchema.get("properties") or {}
                              )), None)
            if not discovery or not supports_market_tools(tools):
                return platforms
            offset = 0
            for _ in range(3):
                result = await session.call_tool("discover", {"offset": offset, "limit": 30})
                page = tool_object(result) or {}
                if result.isError:
                    break
                for item in page.get("platforms") or []:
                    if not isinstance(item, dict):
                        continue
                    platform = item.get("platform")
                    for key in ("taobao", "tmall") if platform == "taobao-tmall" else (platform,):
                        if isinstance(key, str) and key in PLATFORM_LABELS:
                            platforms[PLATFORM_LABELS[key]] = key
                next_offset = page.get("next_offset")
                if type(next_offset) is not int or next_offset <= offset:
                    break
                offset = next_offset
    except (McpError, TimeoutError, asyncio.TimeoutError, Exception):
        pass
    if not platforms and (
        getattr(connection, "market_source", False)
        or "kleardata" in f"{getattr(connection, 'name', '')} {getattr(connection, 'endpoint', '')}".lower()
    ):
        return dict(FALLBACK_KLEARDATA_PLATFORMS)
    return platforms


async def load_market_platforms(sessions):
    with sessions() as db:
        connections = db.scalars(
            select(McpConnection)
            .where(McpConnection.enabled.is_(True))
            .order_by(
                McpConnection.market_source.desc(),
                McpConnection.priority.asc(),
                McpConnection.id.asc(),
            )
        ).all()
    if not connections:
        return {}
    cache_key = tuple((row.id, getattr(row, "revision", 0)) for row in connections)
    cached = _PLATFORM_CACHE.get(cache_key)
    now = time.monotonic()
    if cached and now - cached[0] < _PLATFORM_CACHE_TTL:
        return dict(cached[1])
    platforms = {}
    for source in await asyncio.gather(*(_read_platforms(row) for row in connections)):
        for label, code in source.items():
            platforms.setdefault(label, code)
    if platforms:
        _PLATFORM_CACHE[cache_key] = (now, dict(platforms))
    return platforms
