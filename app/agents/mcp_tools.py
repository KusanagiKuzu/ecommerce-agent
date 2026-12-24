"""MCP 工具集成模块 —— 融合原版 StreamableHttpMCPClient / LangChain 适配与数据库多连接能力映射。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx
from jsonschema.exceptions import SchemaError, ValidationError
from jsonschema.validators import validator_for
from referencing import Registry
from referencing.exceptions import Unresolvable
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.db.models import CategoryAlias, McpConnection, McpQueryCache
from app.services.tool_policy import authorize, descriptor
from app.integrations.kleardata import (
    DETAIL_OPERATIONS,
    MCP_QUERY_CREDIT_LIMIT,
    QUERY_OPERATIONS,
    REVIEW_OPERATIONS,
    SALES_DATASETS,
    KlearData,
    approval_requested,
    credit_exhausted,
    stale_quote,
    extract_data_through,
    is_closed_calendar_month,
    latest_closed_calendar_month,
    native_records,
    normalize_cache_params,
    records,
    run_detail_with_escalation,
    run_with_failover,
    supports_market_tools,
)
from app.integrations.mcp_adapter import _extract_error_from_items
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    create_mcp_http_client,
    ensure_stdio_tool_allowed,
    is_stdio_tool_allowed,
    listed_tools,
    tool_error_message,
    tool_object,
)

DEFAULT_MCP_TRANSPORT = "streamable_http"
MCP_PROTOCOL_VERSION = "2025-03-26"

MARKET_OPERATIONS = sorted(
    set(DETAIL_OPERATIONS.values())
    | set(REVIEW_OPERATIONS.values())
    | {
        "search_products",
        "query_details",
        "search_social_content",
        "commerce.shopee.product.detail",
        "commerce.xianyu.product.detail",
        "commerce.xianyu.product.search",
    }
)
MARKET_QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "operation": {"type": "string", "enum": MARKET_OPERATIONS},
        "input": {"type": "object", "description": "按该操作的合同填写查询范围、商品 ID 或关键词"},
    },
    "required": ["operation", "input"],
    "additionalProperties": False,
}
DATASET_SCHEMA = {"type": "string", "enum": sorted(SALES_DATASETS), "description": "tmall 仅指天猫"}
VALUE_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "dataset": DATASET_SCHEMA,
        "field": {
            "type": "string",
            "enum": ["brand", "shop", "category_l1", "category_l2", "category_l3"],
        },
        "kw": {"type": "string", "minLength": 1, "maxLength": 100},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    },
    "required": ["dataset", "field", "kw"],
    "additionalProperties": False,
}
MONTHLY_SALES_SCHEMA = {
    "type": "object",
    "properties": {
        "dataset": DATASET_SCHEMA,
        "metrics": {
            "type": "array",
            "items": {"enum": ["units", "gmv", "asp"]},
            "minItems": 1,
            "uniqueItems": True,
            "description": "units=销量，gmv=销售额，asp=平均成交价",
        },
        "time": {
            "type": "object",
            "properties": {
                "last_complete_months": {"type": "integer", "minimum": 1, "maximum": 12},
                "start": {"type": "string", "pattern": r"^\d{4}-(0[1-9]|1[0-2])$"},
                "end": {"type": "string", "pattern": r"^\d{4}-(0[1-9]|1[0-2])$"},
            },
            "oneOf": [
                {"required": ["last_complete_months"]},
                {"required": ["start", "end"]},
            ],
            "additionalProperties": False,
        },
        "group_by": {
            "type": "array",
            "items": {"enum": ["month", "brand", "shop", "product_id", "title", "category_l3"]},
            "minItems": 1,
            "maxItems": 2,
            "description": "按月趋势选 ['month']；看头部品牌选 ['brand']；看头部店铺选 ['shop']；把大品牌/大品类拆成旗下子系列或热销小产品（带商品名称、销量、均价）选 ['product_id', 'title']",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 10,
            "description": "返回条数，排行默认取 8 条",
        },
        "filters": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "field": {
                        "enum": [
                            "brand",
                            "brand_id",
                            "shop",
                            "shop_id",
                            "product_id",
                            "category_l1",
                            "category_l2",
                            "category_l3",
                        ]
                    },
                    "op": {"enum": ["eq", "in"]},
                    "value": {"type": ["string", "integer"]},
                    "values": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": ["string", "integer"]},
                    },
                },
                "required": ["field", "op"],
                "additionalProperties": False,
                "oneOf": [
                    {"properties": {"op": {"const": "eq"}}, "required": ["value"]},
                    {"properties": {"op": {"const": "in"}}, "required": ["values"]},
                ],
            },
        },
    },
    "required": ["dataset", "metrics", "time", "filters"],
    "additionalProperties": False,
}
PRODUCT_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "dataset": DATASET_SCHEMA,
        "query": {"type": "string", "minLength": 1, "maxLength": 120, "description": "商品名称、系列名或型号关键词"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 12, "description": "返回商品条数，默认 10"},
    },
    "required": ["dataset", "query"],
    "additionalProperties": False,
}
SOCIAL_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {"type": "string", "enum": ["xhs", "douyin"], "description": "xhs=小红书，douyin=抖音"},
        "query": {"type": "string", "minLength": 1, "maxLength": 120, "description": "商品或品类关键词"},
        "include_details": {"type": "boolean", "description": "是否同时拉取前几篇代表笔记的详情与评论，默认 false"},
    },
    "required": ["platform", "query"],
    "additionalProperties": False,
}
PRODUCT_DETAIL_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {"type": "string", "enum": ["tmall", "jd", "douyin"], "description": "目标平台"},
        "product_id": {"type": "string", "minLength": 1, "maxLength": 100, "description": "平台商品 ID"},
    },
    "required": ["platform", "product_id"],
    "additionalProperties": False,
}
PRODUCT_REVIEWS_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {"type": "string", "enum": ["tmall", "jd"], "description": "目标平台"},
        "product_id": {"type": "string", "minLength": 1, "maxLength": 100, "description": "平台商品 ID"},
    },
    "required": ["platform", "product_id"],
    "additionalProperties": False,
}
MAX_TOOL_RESULT = 12000

_CATEGORY_MODIFIER_PREFIXES = (
    "便携式",
    "全自动",
    "多功能",
    "家用",
    "便携",
    "小型",
    "迷你",
    "智能",
    "无线",
    "新款",
    "户外",
    "专业",
    "高端",
    "轻量",
)


def _expand_category_keywords(kw: str) -> list[str]:
    """确定性拆解中文修饰前缀与复合词核心后缀，去重保序且排除原词。"""
    text = (kw or "").strip()
    if not text:
        return []

    candidates: list[str] = []

    def add(term: str) -> None:
        cleaned = term.strip()
        if len(cleaned) >= 2 and cleaned != text and cleaned not in candidates:
            candidates.append(cleaned)

    stripped = text
    changed = True
    while changed:
        changed = False
        for prefix in _CATEGORY_MODIFIER_PREFIXES:
            if stripped.startswith(prefix) and len(stripped) - len(prefix) >= 2:
                stripped = stripped[len(prefix) :].strip()
                add(stripped)
                changed = True
                break

    if len(text) >= 4:
        add(text[-3:])
        add(text[-2:])
    if len(stripped) >= 4 and stripped != text:
        add(stripped[-3:])
        add(stripped[-2:])

    return candidates


def _build_category_fallback_combos(field: str, kw: str) -> list[tuple[str, str]]:
    """为 category_l3/category_l2 构造最多 4 组 (field, kw) 回退查询组合。"""
    other_field = "category_l2" if field == "category_l3" else "category_l3"
    expanded = _expand_category_keywords(kw)
    combos: list[tuple[str, str]] = []

    def add_combo(target_field: str, target_kw: str) -> None:
        pair = (target_field, target_kw)
        if target_kw and pair not in combos and len(combos) < 4:
            combos.append(pair)

    for term in expanded:
        add_combo(field, term)
        add_combo(other_field, term)
        if len(combos) >= 4:
            break

    if len(combos) < 4:
        add_combo(other_field, kw)

    return combos[:4]


def _merge_search_values_fallback(
    fallback_data: dict[str, Any],
    primary_combo: tuple[str, str],
    additional_map: dict[str, tuple[str, str]],
) -> list[dict[str, Any]]:
    """汇总去重回退搜索候选值，按 (field, value) 去重并标注 field 与 matched_by。"""
    primary_field, primary_kw = primary_combo
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for row in records(fallback_data):
        if not isinstance(row, dict):
            continue
        group_name = row.get("name")
        if isinstance(group_name, str) and group_name in additional_map:
            default_field, default_kw = additional_map[group_name]
        else:
            default_field, default_kw = primary_field, primary_kw

        row_field = str(row.get("field") or default_field)
        matched_by = str(
            row.get("matched_by") or row.get("keyword") or row.get("kw") or default_kw
        )

        raw_val = row.get("value")
        if raw_val is None:
            for cand_key in ("label", "text", "title"):
                if row.get(cand_key) is not None:
                    raw_val = row[cand_key]
                    break
        if raw_val is None:
            continue
        val_str = str(raw_val).strip()
        if not val_str:
            continue

        dedup_key = (row_field, val_str)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        item = {
            k: v
            for k, v in row.items()
            if k not in {"name", "keyword", "kw"}
        }
        item["value"] = val_str
        item["field"] = row_field
        item["matched_by"] = matched_by
        merged.append(item)

    return merged


_CATEGORY_FIELDS = frozenset({"category_l1", "category_l2", "category_l3"})
_PRODUCT_SEARCH_DATASETS = frozenset({"tmall", "jd", "douyin"})
_PRODUCT_CATEGORY_FIELDS = ("category_l3", "category_l2", "category_l1", "category_name")
_PRODUCT_TITLE_FIELDS = ("title", "product_title", "product_name", "name")
_PRODUCT_CONTAINER_KEYS = (
    "item",
    "product",
    "products",
    "items",
    "source_data",
    "normalized",
    "data",
    "result",
    "rows",
    "results",
    "resultList",
    "result_pages",
)
_CATEGORY_FIELD_PRIORITY = {
    "category_l3": 0,
    "category_l2": 1,
    "category_l1": 2,
    "category_name": 3,
}


def _normalize_platform(platform: str) -> str:
    return str(platform or "").strip().lower()


def _normalize_user_term(term: str) -> str:
    return str(term or "").strip().lower()


def _lookup_category_alias(
    sessions, platform: str, user_term: str
) -> CategoryAlias | None:
    """查询本地已确认的类目同义词映射；兼容简化测试 session 替身。"""
    norm_platform = _normalize_platform(platform)
    norm_term = _normalize_user_term(user_term)
    if not norm_platform or not norm_term or sessions is None:
        return None
    try:
        with sessions() as db:
            has_scalar = callable(getattr(db, "scalar", None))
            has_execute = callable(getattr(db, "execute", None))
            if not has_scalar and not has_execute:
                return None
            stmt = select(CategoryAlias).where(
                CategoryAlias.platform == norm_platform,
                CategoryAlias.user_term == norm_term,
                CategoryAlias.confirmed.is_(True),
            )
            if has_scalar:
                return db.scalar(stmt)
            return db.execute(stmt).scalar_one_or_none()
    except OperationalError:
        return None


def _current_cache_date() -> date:
    """返回当前日期，用于月度大盘缓存的自然月闭合判断（便于单测隔离）。"""
    return date.today()


def _lookup_mcp_query_cache(
    sessions,
    *,
    dataset: str,
    normalized_params_hash: str,
    data_through: str,
) -> dict[str, Any] | None:
    """查询本地月度大盘快照缓存；兼容仅实现部分接口的测试 session 替身。"""
    if not dataset or not normalized_params_hash or not data_through or sessions is None:
        return None
    try:
        with sessions() as db:
            has_scalar = callable(getattr(db, "scalar", None))
            has_execute = callable(getattr(db, "execute", None))
            if not has_scalar and not has_execute:
                return None
            stmt = select(McpQueryCache).where(
                McpQueryCache.dataset == dataset,
                McpQueryCache.normalized_params_hash == normalized_params_hash,
                McpQueryCache.data_through == data_through,
            )
            row = (
                db.scalar(stmt)
                if has_scalar
                else db.execute(stmt).scalar_one_or_none()
            )
            if row is not None and isinstance(row.payload, dict):
                return dict(row.payload)
            return None
    except OperationalError:
        return None


def _save_mcp_query_cache(
    sessions,
    *,
    dataset: str,
    operation: str,
    normalized_params_hash: str,
    data_through: str,
    payload: dict[str, Any],
) -> None:
    """写入或更新本地月度大盘快照缓存；兼容简化测试 session 替身且不阻断主流程。"""
    if (
        not dataset
        or not operation
        or not normalized_params_hash
        or not data_through
        or not isinstance(payload, dict)
        or sessions is None
    ):
        return
    stored_payload = {
        key: value
        for key, value in payload.items()
        if key not in {"cache_hit"}
    }
    try:
        with sessions() as db:
            has_scalar = callable(getattr(db, "scalar", None))
            has_execute = callable(getattr(db, "execute", None))
            if (
                not (has_scalar or has_execute)
                or not callable(getattr(db, "add", None))
                or not callable(getattr(db, "commit", None))
            ):
                return
            stmt = select(McpQueryCache).where(
                McpQueryCache.dataset == dataset,
                McpQueryCache.normalized_params_hash == normalized_params_hash,
                McpQueryCache.data_through == data_through,
            )
            existing = (
                db.scalar(stmt)
                if has_scalar
                else db.execute(stmt).scalar_one_or_none()
            )
            if existing is not None:
                existing.operation = operation
                existing.payload = stored_payload
            else:
                db.add(
                    McpQueryCache(
                        dataset=dataset,
                        operation=operation,
                        normalized_params_hash=normalized_params_hash,
                        data_through=data_through,
                        payload=stored_payload,
                    )
                )
            db.commit()
    except (OperationalError, IntegrityError):
        return


def _resolve_product_search_dataset(
    dataset: str, *, taobao_only: bool
) -> str | None:
    norm = _normalize_platform(dataset)
    if norm in _PRODUCT_SEARCH_DATASETS:
        return norm
    if norm == "taobao" and not taobao_only:
        return "tmall"
    return None


def _extract_product_categories(
    payload: dict[str, Any], *, max_candidates: int = 5
) -> list[dict[str, Any]]:
    """从 search_products 返回的嵌套商品数据中提取高频归属类目与样本标题。"""
    if not isinstance(payload, dict):
        return []

    initial = native_records(payload)
    pending: list[dict[str, Any]] = list(reversed(initial)) if initial else [payload]
    visited: set[int] = set()
    counts: dict[tuple[str, str], int] = {}
    samples: dict[tuple[str, str], list[str]] = {}

    while pending:
        node = pending.pop()
        if not isinstance(node, dict):
            continue
        obj_id = id(node)
        if obj_id in visited:
            continue
        visited.add(obj_id)

        matched_field: str | None = None
        matched_value = ""
        for cat_field in _PRODUCT_CATEGORY_FIELDS:
            raw_cat = node.get(cat_field)
            if isinstance(raw_cat, str) and raw_cat.strip():
                matched_field = cat_field
                matched_value = raw_cat.strip()
                break

        if matched_field and matched_value:
            pair = (matched_field, matched_value)
            counts[pair] = counts.get(pair, 0) + 1
            title = next(
                (
                    node[t_key].strip()[:120]
                    for t_key in _PRODUCT_TITLE_FIELDS
                    if isinstance(node.get(t_key), str) and node[t_key].strip()
                ),
                "",
            )
            if title:
                bucket = samples.setdefault(pair, [])
                if title not in bucket and len(bucket) < 3:
                    bucket.append(title)
            continue

        for key in _PRODUCT_CONTAINER_KEYS:
            child = node.get(key)
            if isinstance(child, dict):
                pending.append(child)
            elif isinstance(child, list):
                pending.extend(
                    reversed([item for item in child if isinstance(item, dict)])
                )

    ranked = sorted(
        counts.items(),
        key=lambda item: (
            -item[1],
            _CATEGORY_FIELD_PRIORITY.get(item[0][0], 99),
            item[0][1],
        ),
    )
    return [
        {
            "field": cat_field,
            "value": cat_value,
            "count": count,
            "matched_by": "product_to_category",
            "sample_titles": samples.get((cat_field, cat_value), []),
        }
        for (cat_field, cat_value), count in ranked[:max_candidates]
    ]


@dataclass(frozen=True)
class ChatTool:
    connection_id: int
    revision: str
    source: str
    name: str
    description: str
    schema: dict
    market_query: bool
    operation: str | None = None
    directory: bool = False
    mapping: dict | None = None
    can_limit_credits: bool = False


class StreamableHttpMCPClient:
    """原版 Streamable HTTP 传输 MCP 客户端（支持完整 JSON-RPC initialize 握手与 SSE 响应解析）。"""

    def __init__(self, *, url: str, headers: Mapping[str, str] | None = None) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.session_id = ""
        self.initialized = False
        self._next_id = 1

    async def list_tools(self) -> dict[str, Any]:
        await self._ensure_initialized()
        return await self._request("tools/list", {})

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        await self._ensure_initialized()
        return await self._request("tools/call", {"name": name, "arguments": arguments})

    async def _ensure_initialized(self) -> None:
        if self.initialized:
            return
        await self._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "electric-agent", "version": "1.0.0"},
            },
        )
        await self._notify("notifications/initialized", {})
        self.initialized = True

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._post({"jsonrpc": "2.0", "method": method, "params": params})

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        response = await self._post(payload)
        message = _parse_mcp_response(response.text)
        if "error" in message:
            raise McpError(f"MCP error: {message['error']}")
        return message.get("result", {})

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            **self.headers,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id

        async with create_mcp_http_client() as client:
            response = await client.post(self.url, json=payload, headers=headers)
        response.raise_for_status()

        session_id = response.headers.get("Mcp-Session-Id")
        if session_id:
            self.session_id = session_id
        return response


def _parse_mcp_response(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    events: list[str] = []
    current_data: list[str] = []
    for raw_line in stripped.splitlines():
        line = raw_line.rstrip("\r")
        if not line.strip():
            if current_data:
                events.append("\n".join(current_data).strip())
                current_data = []
            continue
        if line.startswith("data:"):
            current_data.append(line.removeprefix("data:").strip())
    if current_data:
        events.append("\n".join(current_data).strip())

    parsed_messages: list[dict[str, Any]] = []
    for payload in events:
        if not payload or payload == "[DONE]":
            continue
        item = json.loads(payload)
        if isinstance(item, dict):
            parsed_messages.append(item)

    if parsed_messages:
        for msg in reversed(parsed_messages):
            if "result" in msg or "error" in msg:
                return msg
        return parsed_messages[-1]
    return json.loads(stripped)


def build_env_mcp_config(env: Mapping[str, str] | None = None) -> dict[str, Any] | None:
    """兼容环境变量配置的外部 MCP 服务器。"""
    env = os.environ if env is None else env
    if (env.get("MCP_SERVER_ENABLED") or "true").lower() != "true":
        return None
    url = (env.get("MCP_SERVER_URL") or env.get("SELLERSPRITE_MCP_URL") or "").strip()
    if not url:
        return None
    transport = (
        env.get("MCP_SERVER_TRANSPORT")
        or env.get("SELLERSPRITE_MCP_TRANSPORT")
        or DEFAULT_MCP_TRANSPORT
    ).strip()
    headers: dict[str, str] = {}
    raw_headers = (
        env.get("MCP_SERVER_HEADERS") or env.get("SELLERSPRITE_MCP_HEADERS") or ""
    ).strip()
    if raw_headers:
        loaded = json.loads(raw_headers)
        if isinstance(loaded, dict):
            headers.update({str(k): str(v) for k, v in loaded.items()})
    api_key = (
        env.get("MCP_SERVER_API_KEY")
        or env.get("SELLERSPRITE_API_KEY")
        or env.get("SELLERSPRITE_MCP_API_KEY")
        or ""
    ).strip()
    if api_key:
        header_name = (env.get("SELLERSPRITE_MCP_AUTH_HEADER") or "Authorization").strip()
        scheme = env.get("SELLERSPRITE_MCP_AUTH_SCHEME", "Bearer").strip()
        headers[header_name] = f"{scheme} {api_key}".strip() if scheme else api_key
    return {"env_mcp": {"url": url, "transport": transport, "headers": headers}}


async def load_chat_tools(sessions) -> tuple[dict[str, ChatTool], list[str]]:
    """读取数据库已启用的全部 MCP 连接，生成经过 JSON Schema 校验的聊天可调用工具表。"""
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

    async def read_catalog(connection):
        try:
            async with McpClient(connection).session(12) as session:
                return await listed_tools(session), None
        except McpError as exc:
            return [], str(exc)

    tools: dict[str, ChatTool] = {}
    notices: list[str] = []
    if not connections:
        return tools, notices

    async with asyncio.TaskGroup() as group:
        catalogs = [group.create_task(read_catalog(connection)) for connection in connections]

    market_suite_registered = False
    for connection, catalog in zip(connections, catalogs):
        remote_tools, problem = catalog.result()
        if problem:
            notices.append(f"{connection.name}：{problem}")
            continue
        market = supports_market_tools(remote_tools)
        mappings = connection.capabilities or {}
        registered = len(tools)
        # 多个同类市场数据 MCP 共享一套标准工具入口（仅绑定所选连接，避免隐式跨供应商扣费），
        # 避免重复注册几十个同名工具撑爆 64 工具上限并挤掉 Apify 等其他 MCP。
        if market and market_suite_registered and not mappings:
            continue
        for index, remote in enumerate(remote_tools):
            if market and market_suite_registered and remote.name in {
                "run",
                "task",
                "discover",
                "docs",
                "connection_status",
                "get_pricing",
                "get_usage",
                "export",
                "cancel",
            }:
                continue
            read_only = remote.annotations.readOnlyHint if remote.annotations else None
            stdio_allowed = False
            if connection.transport == "stdio":
                if not is_stdio_tool_allowed(remote.name, read_only_hint=read_only):
                    continue
                stdio_allowed = True
            market_query = market and remote.name == "run"
            connection_status = (
                market
                and remote.name == "connection_status"
                and not remote.inputSchema.get("properties")
            )
            mapped = [
                (capability, config)
                for capability, config in mappings.items()
                if config["tool"] == remote.name
            ]
            if not (
                market_query
                or connection_status
                or read_only is True
                or stdio_allowed
                or (mapped and read_only is not False)
            ):
                continue
            schema = (
                MARKET_QUERY_SCHEMA
                if market_query
                else {"type": "object", **remote.inputSchema}
            )
            try:
                validator_for(schema).check_schema(schema)
            except SchemaError:
                continue
            purpose = (
                "提交一项电商市场查询。按工具目录或已知合同填写操作和输入；"
                "平台和商品 ID 应来自用户或搜索结果。返回 task_ref 时可用 task 读取进度或结果。"
                if market_query
                else remote.description or "读取该服务提供的数据。"
            )
            name = f"mcp_{connection.id}_{index}"
            entries = (
                [(name, schema, purpose, None, None)]
                if (market_query or connection_status or read_only is True or stdio_allowed)
                else []
            )
            if market_query:
                entries.extend(
                    [
                        (
                            f"mcp_{connection.id}_search_values",
                            VALUE_SEARCH_SCHEMA,
                            "查找平台记录中的品牌、店铺或类目原名。已知商品 ID 或链接可直接查询。优先采用匹配明确的品牌原值。",
                            "search_values",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_monthly_sales",
                            MONTHLY_SALES_SCHEMA,
                            "查询平台月度销量（units）、销售额（gmv）和平均成交价（asp）。"
                            "可按 ['month'] 查月度趋势、按 ['brand'] 查头部品牌、按 ['shop'] 查头部店铺，"
                            "或按 ['product_id', 'title'] 把大品牌/大品类拆成热销子系列与具体小产品看销量和均价。tmall 仅覆盖天猫。",
                            "query_metrics",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_search_products",
                            PRODUCT_SEARCH_SCHEMA,
                            "按关键词匹配天猫、京东或抖音商品候选。仅引用实际返回字段，候选顺序不代表销量排名，缺价格不能报价，注意数据截止月份及截断标记。",
                            "search_products",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_search_social",
                            SOCIAL_SEARCH_SCHEMA,
                            "检索小红书（xhs）或抖音（douyin）关于某商品/品类的真实种草笔记、用户口碑、热门话题与痛点讨论。",
                            "search_social_content",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_product_detail",
                            PRODUCT_DETAIL_SCHEMA,
                            "按商品 ID 获取天猫、京东或抖音单个商品的详细价格、规格参数、主卖点与属性。",
                            "product_detail",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_product_reviews",
                            PRODUCT_REVIEWS_SCHEMA,
                            "按商品 ID 获取天猫或京东单个商品的买家真实评价与评分，用于分析好评亮点和差评痛点。",
                            "product_reviews",
                            None,
                        ),
                    ]
                )
            elif read_only is not False:
                for number, (capability, config) in enumerate(mapped):
                    entries.append(
                        (
                            f"{name}_mapped_{number}",
                            _mapped_schema(schema, config),
                            f"{capability}。{purpose}",
                            None,
                            config,
                        )
                    )
            for alias, contract, description, operation, mapping in entries:
                directory = remote.name in {"discover", "connection_status", "docs", "list_tools"}
                label = operation or remote.name
                tools[alias] = ChatTool(
                    connection.id,
                    connection.revision,
                    connection.name,
                    remote.name,
                    f"{connection.name} / {label}。{description[:1600]}",
                    contract,
                    market_query,
                    operation,
                    directory,
                    mapping,
                    market_query
                    and "max_credits" in (remote.inputSchema.get("properties") or {}),
                )
                if len(tools) == 64:
                    return tools, notices
        if market and len(tools) > registered:
            market_suite_registered = True
        if len(tools) == registered:
            notices.append(f"{connection.name}：暂无可在聊天中调用的只读或适配取数工具。")
    return tools, notices


def _mapped_schema(schema: dict, config: dict) -> dict:
    canonical = {
        target: source for source, target in (config.get("argument_map") or {}).items()
    }
    if not canonical:
        return schema
    return {
        **schema,
        "properties": {
            canonical.get(key, key): value
            for key, value in schema.get("properties", {}).items()
        },
        "required": [canonical.get(key, key) for key in schema.get("required", [])],
    }


def tool_arguments(schema: dict, arguments: str | dict) -> dict[str, Any]:
    try:
        values = json.loads(arguments) if isinstance(arguments, str) else arguments
        if not isinstance(values, dict):
            raise ValueError("expected object")
        schema_validator = validator_for(schema)
        schema_validator(schema, registry=Registry()).validate(values)
    except (ValueError, TypeError, SchemaError, ValidationError, Unresolvable):
        raise McpError("工具参数不符合要求，请按参数结构重试") from None
    return values


_HEAVY_NESTED_KEYS = frozenset(
    {
        "skus",
        "variants",
        "attributes",
        "specs",
        "specifications",
        "props",
        "images",
        "main_imgs",
        "item_imgs",
        "gallery",
        "imageUrls",
        "image_urls",
        "source_data",
        "extended_data",
        "raw",
        "html",
        "descriptionHtml",
        "detailHtml",
        "categoryCrumbs",
        "reviews",
        "comments",
    }
)


def _compact_list_entry(item: Any) -> Any:
    """对多条列表中的单条超长记录做通用瘦身：优先剥离体积庞大的嵌套明细，完整保留全部标量与核心业务字段。"""
    if not isinstance(item, dict):
        return item
    compacted: dict[str, Any] = {}
    for k, v in item.items():
        if v in (None, "", [], {}):
            continue
        if k in _HEAVY_NESTED_KEYS:
            continue
        if isinstance(v, (dict, list)):
            raw_v = json.dumps(v, ensure_ascii=False, default=str)
            if len(raw_v) > 260:
                continue
        elif isinstance(v, str) and len(v) > 360:
            v = v[:360] + "…"
        compacted[k] = v
    return compacted or item


def _serialize_tool_payload(data: Any, max_len: int) -> str:
    """将工具返回序列化为 JSON；超长时先通用瘦身每条记录的冗长嵌套明细以保住全部条数，仍超长时再按条数裁剪。"""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    if len(payload) <= max_len:
        return payload
    if isinstance(data, dict):
        trimmed = dict(data)
        trimmed["truncated"] = True
        list_keys = ("results", "items", "data", "rows", "result_pages", "values", "matches")
        # 第一步：不丢任何条目，先对多条列表中的超长嵌套字段做通用瘦身
        for key in list_keys:
            val = trimmed.get(key)
            if isinstance(val, list) and len(val) > 1:
                trimmed[key] = [_compact_list_entry(entry) for entry in val]
        candidate = json.dumps(trimmed, ensure_ascii=False, default=str)
        if len(candidate) <= max_len:
            return candidate
        # 第二步：若瘦身后仍超长，再按条数逐步缩减并标记 total_count
        for key in list_keys:
            val = trimmed.get(key)
            if isinstance(val, list) and len(val) > 1:
                keep = len(val)
                while keep > 1:
                    keep = max(1, keep // 2)
                    trimmed[key] = val[:keep]
                    trimmed.setdefault("total_count", len(val))
                    candidate = json.dumps(trimmed, ensure_ascii=False, default=str)
                    if len(candidate) <= max_len:
                        return candidate
        candidate = json.dumps(trimmed, ensure_ascii=False, default=str)
        if len(candidate) <= max_len:
            return candidate
    suffix = "\n（结果已截取）"
    return payload[:max_len - len(suffix)] + suffix


async def execute_chat_tool(
    sessions,
    tool: ChatTool,
    arguments: str | dict,
    request_key: str,
    *,
    taobao_only: bool = False,
    quote_only: bool = False,
    inferred_scope: bool = False,
) -> tuple[str, bool]:
    values = tool_arguments(tool.schema, arguments)

    with sessions() as db:
        connection = db.get(McpConnection, tool.connection_id)
        if not connection or not connection.enabled or connection.revision != tool.revision:
            raise McpError("MCP 连接配置已变更，请重新发送问题")
        if connection.transport == "stdio":
            ensure_stdio_tool_allowed(tool.name)

    if tool.market_query:
        zero_budget = quote_only or inferred_scope
        if zero_budget and not tool.can_limit_credits:
            raise McpError("该数据源暂不支持预检查询范围")
        operation = tool.operation or values["operation"]
        inputs = dict(values if tool.operation else values["input"])
        if taobao_only and tool.operation and inputs.get("dataset") == "tmall":
            raise McpError("此月度销量数据只覆盖天猫；请先确认是否使用天猫口径")
        if tool.operation == "search_values":
            raw_limit = inputs.get("limit")
            inputs["limit"] = max(1, min(20, int(raw_limit))) if isinstance(raw_limit, int) else 15
        extra_run_args = None
        pages = None
        if tool.operation == "search_products":
            raw_limit = inputs.get("limit")
            inputs["limit"] = max(1, min(12, int(raw_limit))) if isinstance(raw_limit, int) else 10
        elif tool.operation == "search_social_content":
            want_details = bool(inputs.get("include_details"))
            plat = inputs["platform"]
            pages = 1
            if want_details:
                extra_run_args = {
                    "include_details": True,
                    "max_detail_items": 6,
                    "include_comments": True,
                    "max_comment_items": 6,
                }
            if plat == "xhs":
                operation = "social.xhs.note.search"
                inputs = {"query": inputs["query"]}
            else:
                inputs = {
                    "platform": plat,
                    "query": inputs["query"],
                    "pages": 1,
                    "include_details": want_details,
                    "include_comments": want_details,
                }
                if want_details:
                    inputs["detail_item_limit"] = 6
                    inputs["max_comments"] = 25
        elif tool.operation == "product_detail":
            plat = inputs["platform"]
            operation = DETAIL_OPERATIONS[plat]
            inputs = {"item_id": inputs["product_id"]}
        elif tool.operation == "product_reviews":
            plat = inputs["platform"]
            operation = REVIEW_OPERATIONS[plat]
            key_name = "sku_id" if plat == "jd" else "product_id"
            inputs = {key_name: inputs["product_id"]}
            pages = 1
        if tool.operation == "query_metrics":
            group_by = inputs.get("group_by")
            if not isinstance(group_by, list) or not group_by:
                group_by = ["month"]
            if group_by == ["month"]:
                time_spec = inputs.get("time") if isinstance(inputs.get("time"), dict) else {}
                months_count = int(time_spec.get("last_complete_months") or 3)
                if time_spec.get("start") and time_spec.get("end"):
                    try:
                        sy, sm = map(int, str(time_spec["start"]).split("-")[:2])
                        ey, em = map(int, str(time_spec["end"]).split("-")[:2])
                        months_count = max(1, min(12, (ey - sy) * 12 + (em - sm) + 1))
                    except ValueError:
                        months_count = 3
                inputs.update(group_by=["month"], limit=max(1, min(12, months_count)))
            else:
                req_limit = inputs.get("limit")
                safe_limit = max(1, min(10, int(req_limit))) if isinstance(req_limit, int) else 8
                order_metric = "gmv" if "gmv" in (inputs.get("metrics") or []) else "units"
                cleaned_group = ["product_id", "title"] if "product_id" in group_by else group_by[:1]
                inputs.update(
                    group_by=cleaned_group,
                    limit=safe_limit,
                    order_by=[{"field": order_metric, "dir": "desc"}],
                )
        if {
            "max_credits",
            "approved_plan_digest",
            "quote_token",
            "idempotency_key",
        }.intersection(inputs):
            raise McpError("聊天取数参数不能包含费用批准或重试字段")
        if quote_only and tool.operation in {"query_metrics", "search_values"}:
            inputs["dry_run"] = True
        # 官方商品候选接口以 dry_run 预览，max_credits=0 会触发参数错误。
        product_preview = zero_budget and operation == "search_products"
        if product_preview:
            if connection.endpoint.rstrip("/") != "https://api.kleardata.ai/mcp" or not tool.operation:
                raise McpError("该来源未验证商品预询价能力，未发起查询")
            inputs["dry_run"] = True

        alias_hit_data: dict[str, Any] | None = None
        if (
            tool.operation == "search_values"
            and inputs.get("field") in _CATEGORY_FIELDS
        ):
            orig_kw = str(inputs.get("kw") or inputs.get("keyword") or "").strip()
            alias = _lookup_category_alias(
                sessions, str(inputs.get("dataset") or ""), orig_kw
            )
            if alias is not None:
                alias_hit_data = {
                    "dataset": inputs.get("dataset"),
                    "field": alias.field,
                    "kw": orig_kw,
                    "alias_hit": True,
                    "credits_used": 0,
                    "values": [
                        {
                            "field": alias.field,
                            "value": alias.canonical_value,
                            "matched_by": "category_alias",
                            "user_term": alias.user_term,
                            "confirmed": True,
                        }
                    ],
                }

        if alias_hit_data is not None:
            data = alias_hit_data
        else:
            cache_dataset, cache_params_hash = (
                normalize_cache_params(operation, inputs)
                if tool.operation in QUERY_OPERATIONS
                else ("", "")
            )
            cache_eligible = (
                tool.operation in QUERY_OPERATIONS
                and cache_dataset in SALES_DATASETS
                and not zero_budget
                and not inputs.get("dry_run")
            )
            cache_today = _current_cache_date()
            expected_data_through: str | None = None
            if cache_eligible:
                if tool.operation == "query_metrics":
                    param_through = extract_data_through(None, inputs)
                    if param_through is not None:
                        if is_closed_calendar_month(param_through, today=cache_today):
                            expected_data_through = param_through
                    elif (
                        isinstance(inputs.get("time"), Mapping)
                        and inputs["time"].get("last_complete_months")
                    ):
                        expected_data_through = latest_closed_calendar_month(
                            today=cache_today
                        )
                elif tool.operation == "search_values":
                    param_through = extract_data_through(None, inputs)
                    if param_through is not None:
                        if is_closed_calendar_month(param_through, today=cache_today):
                            expected_data_through = param_through
                    else:
                        expected_data_through = latest_closed_calendar_month(
                            today=cache_today
                        )

            cached_payload = (
                _lookup_mcp_query_cache(
                    sessions,
                    dataset=cache_dataset,
                    normalized_params_hash=cache_params_hash,
                    data_through=expected_data_through,
                )
                if cache_eligible and expected_data_through
                else None
            )
            if cached_payload is not None:
                cache_scope = {"operation": operation, **inputs}
                await authorize(descriptor(None, "read_mcp_cache", cache_scope), cache_scope)
                data = dict(cached_payload)
                data["cache_hit"] = True
                data["credits_used"] = 0
            else:
                identity = json.dumps(
                    [request_key, tool.connection_id, tool.revision, operation, inputs],
                    sort_keys=True,
                )
                key = hashlib.sha256(identity.encode()).hexdigest()
                klear_providers = [KlearData(connection)]
                if tool.operation == "product_detail" and not zero_budget:
                    active_klear, data, _used_op = await run_detail_with_escalation(
                        klear_providers,
                        str(values.get("platform") or ""),
                        str(values.get("product_id") or ""),
                        key,
                        single_query=True,
                        poll_attempts=3,
                        poll_interval=2.0,
                    )
                else:
                    credit_cap = MCP_QUERY_CREDIT_LIMIT if tool.can_limit_credits else None
                    if zero_budget:
                        credit_cap = None if product_preview else 0
                    active_klear, data = await run_with_failover(
                        klear_providers,
                        operation,
                        inputs,
                        key,
                        credits=credit_cap,
                        pages=pages,
                        wait_seconds=0 if zero_budget else 12,
                        extra_run_args=extra_run_args,
                    )
                if (
                    tool.operation == "search_values"
                    and not zero_budget
                    and inputs.get("field") in {"category_l3", "category_l2"}
                    and isinstance(data, dict)
                    and not approval_requested(data)
                    and not data.get("error")
                    and not records(data)
                ):
                    orig_field = str(inputs["field"])
                    orig_kw = str(inputs.get("kw") or "").strip()
                    combos = _build_category_fallback_combos(orig_field, orig_kw)
                    if combos:
                        primary_field, primary_kw = combos[0]
                        limit = inputs["limit"]
                        fallback_inputs: dict[str, Any] = {
                            "dataset": inputs["dataset"],
                            "field": primary_field,
                            "kw": primary_kw,
                            "limit": limit,
                        }
                        additional_map: dict[str, tuple[str, str]] = {}
                        if len(combos) > 1:
                            additional_searches = []
                            for idx, (alt_field, alt_kw) in enumerate(combos[1:4], start=1):
                                alt_name = f"alt_{idx}"
                                additional_map[alt_name] = (alt_field, alt_kw)
                                additional_searches.append(
                                    {
                                        "name": alt_name,
                                        "field": alt_field,
                                        "kw": alt_kw,
                                        "limit": limit,
                                    }
                                )
                            fallback_inputs["additional_searches"] = additional_searches
                        fallback_identity = json.dumps(
                            [
                                request_key,
                                tool.connection_id,
                                tool.revision,
                                operation,
                                "fallback",
                                fallback_inputs,
                            ],
                            sort_keys=True,
                        )
                        fallback_key = hashlib.sha256(fallback_identity.encode()).hexdigest()
                        active_klear, fallback_data = await run_with_failover(
                            [active_klear],
                            operation,
                            fallback_inputs,
                            fallback_key,
                            credits=MCP_QUERY_CREDIT_LIMIT if tool.can_limit_credits else None,
                            pages=pages,
                            wait_seconds=12,
                            extra_run_args=extra_run_args,
                        )
                        if (
                            isinstance(fallback_data, dict)
                            and not approval_requested(fallback_data)
                            and not fallback_data.get("error")
                        ):
                            merged_values = _merge_search_values_fallback(
                                fallback_data,
                                (primary_field, primary_kw),
                                additional_map,
                            )
                            if merged_values:
                                data = dict(fallback_data)
                                data["values"] = merged_values
                                data["expanded_from"] = orig_kw

                if (
                    tool.operation == "search_values"
                    and not zero_budget
                    and inputs.get("field") in _CATEGORY_FIELDS
                    and isinstance(data, dict)
                    and not approval_requested(data)
                    and not data.get("error")
                    and not records(data)
                ):
                    orig_kw = str(inputs.get("kw") or inputs.get("keyword") or "").strip()
                    product_dataset = _resolve_product_search_dataset(
                        str(inputs.get("dataset") or ""), taobao_only=taobao_only
                    )
                    if orig_kw and product_dataset:
                        product_inputs = {
                            "dataset": product_dataset,
                            "query": orig_kw,
                            "limit": 10,
                        }
                        prod_identity = json.dumps(
                            [
                                request_key,
                                tool.connection_id,
                                tool.revision,
                                "search_products",
                                "product_to_category",
                                product_inputs,
                            ],
                            sort_keys=True,
                        )
                        prod_key = hashlib.sha256(prod_identity.encode()).hexdigest()
                        klear, product_data = await run_with_failover(
                            [active_klear],
                            "search_products",
                            product_inputs,
                            prod_key,
                            credits=MCP_QUERY_CREDIT_LIMIT if tool.can_limit_credits else None,
                            wait_seconds=12,
                        )
                        if (
                            isinstance(product_data, dict)
                            and not approval_requested(product_data)
                            and not product_data.get("error")
                        ):
                            inferred_values = _extract_product_categories(product_data)
                            if (
                                not inferred_values
                                and product_data.get("task_ref")
                                and product_data.get("state") == "finished"
                            ):
                                refreshed = await klear.refresh(product_data)
                                if isinstance(refreshed, dict) and not refreshed.get("read_error"):
                                    product_data = refreshed
                                    inferred_values = _extract_product_categories(product_data)
                            if inferred_values:
                                data = {
                                    "dataset": inputs.get("dataset"),
                                    "search_products_dataset": product_dataset,
                                    "field": inputs.get("field"),
                                    "kw": orig_kw,
                                    "expanded_from": orig_kw,
                                    "product_inferred": True,
                                    "confirmation_required": True,
                                    "confirmation_prompt": (
                                        f"未直接查到「{orig_kw}」的标准类目，已通过检索在售商品反推出高频归属类目。"
                                        "请向用户简短确认是否采用候选类目；用户确认后调用 confirm_category_alias 固化映射。"
                                    ),
                                    "values": inferred_values,
                                }

                if (
                    cache_eligible
                    and isinstance(data, dict)
                    and not approval_requested(data)
                    and not data.get("error")
                    and records(data)
                    and not _extract_error_from_items(records(data))
                ):
                    if tool.operation == "query_metrics":
                        resolved_data_through = (
                            extract_data_through(data, inputs) or expected_data_through
                        )
                    else:
                        resolved_data_through = (
                            extract_data_through(data, None) or expected_data_through
                        )
                    if is_closed_calendar_month(
                        resolved_data_through, today=cache_today
                    ):
                        _save_mcp_query_cache(
                            sessions,
                            dataset=cache_dataset,
                            operation=operation,
                            normalized_params_hash=cache_params_hash,
                            data_through=str(resolved_data_through),
                            payload=data,
                        )
    else:
        if quote_only and not tool.directory:
            raise McpError("请先确认查询范围后再继续")
        mapping = tool.mapping or {}
        names = mapping.get("argument_map") or {}
        call_args = {names.get(key, key): value for key, value in values.items()}
        timeout_sec = mapping.get("timeout") or 30
        async with McpClient(connection).session(timeout_sec) as session:
            response = await session.call_tool(tool.name, call_args)
        if response.isError:
            raise McpError(tool_error_message(response))
        data = tool_object(response) or [
            block.text for block in response.content if block.type == "text"
        ]

    if isinstance(data, dict) and stale_quote(data):
        raise McpError("供应商报价已变更，原审批失效。请核实新报价。", error_code="approval_stale")
    if tool.market_query and product_preview and isinstance(data, dict) and not data.get("error"):
        estimate = (data.get("meta") or {}).get("upper_bound_credits")
        if type(estimate) is not int or estimate < 0:
            raise McpError("预询价未返回有效积分上限，未继续查询")
        return json.dumps({"dry_run": True, "upper_bound_credits": estimate}), False
    if isinstance(data, dict) and approval_requested(data):
        raise McpError("当前查询数据量较大，请缩小查询范围或换更具体的类目重试")
    if isinstance(data, dict) and (data.get("error") or credit_exhausted(data)):
        err = data.get("error") or data.get("read_error")
        code = str(err.get("code") or "").lower() if isinstance(err, dict) else ""
        status = err.get("status") if isinstance(err, dict) else None
        if credit_exhausted(data):
            raise McpError(
                "外部市场数据源当前可用额度已用尽，暂时无法拉取外部平台数据，"
                "请联系管理员检查数据源账户状态（请直接如实告知用户，不要反复重试其他关键词）。",
                error_code="insufficient_credits",
            )
        if code in {"permission_denied", "capability_not_found"} or status == 404:
            raise McpError("外部数据源暂未开放该平台的此项查询能力，可优先尝试天猫或抖音等已开放平台。")
        if code == "rate_limited" or status == 429:
            raise McpError("外部数据源请求较频繁，请稍后再试。")
        raise McpError("外部数据源暂时未返回该条件的有效数据")
    if _extract_error_from_items(records(data) if isinstance(data, dict) else data if isinstance(data, list) else []):
        raise McpError("外部数据源仅返回错误条目，未取得有效数据。请检查服务权限和额度。")
    if not data:
        raise McpError("外部数据源暂时未返回该条件的有效数据")
    text = _serialize_tool_payload(data, MAX_TOOL_RESULT)
    has_rows = isinstance(data, dict) and any(
        data.get(field)
        for field in (
            "data",
            "rows",
            "items",
            "results",
            "result_pages",
            "matches",
            "values",
        )
    )
    progress = isinstance(data, dict) and bool(data.get("task_ref")) and not has_rows
    only_status = (tool.name == "task" and values.get("view") != "results") or (
        tool.operation and not has_rows
    )
    return text, not (tool.directory or progress or only_status or quote_only)
