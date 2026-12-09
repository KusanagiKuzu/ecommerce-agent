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
from app.integrations.kleardata import (
    DETAIL_OPERATIONS,
    MCP_QUERY_CREDIT_LIMIT,
    QUERY_OPERATIONS,
    REVIEW_OPERATIONS,
    SALES_DATASETS,
    KlearData,
    approval_digest,
    approval_requested,
    approval_upper_bound,
    extract_data_through,
    is_closed_calendar_month,
    is_failover_error,
    latest_closed_calendar_month,
    native_records,
    normalize_cache_params,
    records,
    run_detail_with_escalation,
    run_with_failover,
    should_try_next_provider,
    supports_market_tools,
)
from app.integrations.mcp_adapter import (
    _extract_error_from_items,
    fetch_apify_items_if_needed,
    infer_operation_from_tool_call,
    is_remote_tool_safe_for_chat,
)
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    create_mcp_http_client,
    ensure_stdio_tool_allowed,
    get_mcp_read_timeout,
    is_stdio_tool_allowed,
    listed_tools,
    market_connections,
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
        "operation": {
            "type": "string",
            "minLength": 1,
            "maxLength": 120,
            "description": "平台业务操作标识（如 search_products、commerce.taobao.product.search、commerce.jd.product.detail 等）",
        },
        "input": {"type": "object", "description": "按该操作的合同填写查询范围、商品 ID 或关键词"},
    },
    "required": ["operation", "input"],
    "additionalProperties": False,
}
DATASET_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": 40,
    "description": "平台代号（如 tmall、taobao、jd、douyin、pdd、1688、amazon、shopee 等；月度大盘统计优先使用 tmall/jd/douyin）",
}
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
        "dataset": {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "description": "目标平台代号（如 taobao、tmall、jd、douyin、1688、pdd、amazon、shopee 等）",
        },
        "query": {"type": "string", "minLength": 1, "maxLength": 120, "description": "商品名称、系列名或型号关键词"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 12, "description": "返回商品条数，默认 10"},
    },
    "required": ["dataset", "query"],
    "additionalProperties": False,
}
SOCIAL_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "description": "社媒平台代号（如 xhs=小红书，douyin=抖音，或其它已接入社媒平台）",
        },
        "query": {"type": "string", "minLength": 1, "maxLength": 120, "description": "商品或品类关键词"},
        "include_details": {"type": "boolean", "description": "是否同时拉取前几篇代表笔记的详情与评论，默认 false"},
    },
    "required": ["platform", "query"],
    "additionalProperties": False,
}
PRODUCT_DETAIL_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "description": "目标平台代号（如 taobao、tmall、jd、douyin、1688、pdd、amazon、shopee 等）",
        },
        "product_id": {"type": "string", "minLength": 1, "maxLength": 100, "description": "平台商品 ID 或链接"},
    },
    "required": ["platform", "product_id"],
    "additionalProperties": False,
}
PRODUCT_REVIEWS_SCHEMA = {
    "type": "object",
    "properties": {
        "platform": {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "description": "目标平台代号（如 taobao、tmall、jd、amazon 等）",
        },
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
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return [], str(exc) or type(exc).__name__

    tools: dict[str, ChatTool] = {}
    notices: list[str] = []
    if not connections:
        return tools, notices

    async with asyncio.TaskGroup() as group:
        catalogs = [group.create_task(read_catalog(connection)) for connection in connections]

    market_suite_registered = False
    first_ready_connection = None
    for connection, catalog in zip(connections, catalogs):
        remote_tools, problem = catalog.result()
        if problem:
            notices.append(f"{connection.name}：{problem}")
            continue
        if first_ready_connection is None and remote_tools:
            first_ready_connection = connection
        market = supports_market_tools(remote_tools)
        mappings = connection.capabilities or {}
        registered = len(tools)
        # 多个同类市场数据 MCP 共享一套标准工具入口（执行时会自动按优先级顺序容灾切换），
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
            remote_safe = False
            if connection.transport == "stdio":
                if not is_stdio_tool_allowed(remote.name, read_only_hint=read_only):
                    continue
                stdio_allowed = True
            else:
                remote_safe = is_remote_tool_safe_for_chat(remote)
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
                or stdio_allowed
                or remote_safe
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
                "提交一项跨平台电商市场查询（自动按优先级顺延全部已启用 MCP）。按工具目录或已知合同填写操作和输入；"
                "返回 task_ref 时会自动轮询或用 task 读取结果。"
                if market_query
                else remote.description or "调用该外部 MCP 服务获取实时数据。"
            )
            name = f"mcp_{connection.id}_{index}"
            entries = (
                [(name, schema, purpose, None, None)]
                if (market_query or connection_status or read_only is True or stdio_allowed or remote_safe)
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
                            "或按 ['product_id', 'title'] 把大品牌/大品类拆成热销子系列与具体小产品看销量和均价。",
                            "query_metrics",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_search_products",
                            PRODUCT_SEARCH_SCHEMA,
                            "按关键词搜索全平台在售商品列表（支持 taobao、tmall、jd、douyin、1688、pdd 等，含商品标题、价格、销量、店铺与商品 ID，自动跨全部已启用 MCP 顺延）。",
                            "search_products",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_search_social",
                            SOCIAL_SEARCH_SCHEMA,
                            "检索小红书（xhs）、抖音（douyin）等社媒平台关于某商品/品类的真实种草笔记、用户口碑、热门话题与痛点讨论（自动跨全部已启用 MCP 顺延）。",
                            "search_social_content",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_product_detail",
                            PRODUCT_DETAIL_SCHEMA,
                            "按商品 ID 或链接获取任意电商平台（taobao、tmall、jd、douyin 等）单个商品的详细价格、销量、规格参数、主卖点与属性（自动跨全部已启用 MCP 顺延）。",
                            "product_detail",
                            None,
                        ),
                        (
                            f"mcp_{connection.id}_product_reviews",
                            PRODUCT_REVIEWS_SCHEMA,
                            "按商品 ID 获取电商平台（taobao、tmall、jd 等）单个商品的买家真实评价与评分，用于分析好评亮点和差评痛点（自动跨全部已启用 MCP 顺延）。",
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
            notices.append(f"{connection.name}：暂无可在聊天中调用的适配取数工具。")

    # 若当前没有启用/连通任何标准市场套件 MCP（例如仅启用了 Apify 或自定义第三方 MCP），
    # 自动补充统一的跨 MCP 标准高层入口，确保所有已启用 MCP 均可按优先级顺延协作。
    if not market_suite_registered and first_ready_connection is not None and len(tools) < 60:
        conn = first_ready_connection
        universal_entries = [
            (
                f"mcp_{conn.id}_search_products",
                PRODUCT_SEARCH_SCHEMA,
                "按关键词搜索全平台在售商品列表（支持 taobao、tmall、jd、douyin、1688、pdd 等，含商品标题、价格、销量、店铺与商品 ID，自动跨全部已启用 MCP 顺延）。",
                "search_products",
            ),
            (
                f"mcp_{conn.id}_search_social",
                SOCIAL_SEARCH_SCHEMA,
                "检索小红书（xhs）、抖音（douyin）等社媒平台的真实种草笔记、用户口碑与痛点讨论（自动跨全部已启用 MCP 顺延）。",
                "search_social_content",
            ),
            (
                f"mcp_{conn.id}_product_detail",
                PRODUCT_DETAIL_SCHEMA,
                "按商品 ID 或链接获取任意电商平台（taobao、tmall、jd、douyin 等）单个商品的价格、销量、规格参数与卖点（自动跨全部已启用 MCP 顺延）。",
                "product_detail",
            ),
            (
                f"mcp_{conn.id}_product_reviews",
                PRODUCT_REVIEWS_SCHEMA,
                "按商品 ID 获取电商平台单个商品的买家真实评价与评分（自动跨全部已启用 MCP 顺延）。",
                "product_reviews",
            ),
        ]
        for alias, contract, description, operation in universal_entries:
            if len(tools) >= 64:
                break
            tools.setdefault(
                alias,
                ChatTool(
                    conn.id,
                    conn.revision,
                    conn.name,
                    "run",
                    f"全平台统一取数 / {operation}。{description}",
                    contract,
                    True,
                    operation,
                    False,
                    None,
                    False,
                ),
            )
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
                    trimmed["truncated"] = True
                    trimmed["total_count"] = len(val)
                    candidate = json.dumps(trimmed, ensure_ascii=False, default=str)
                    if len(candidate) <= max_len:
                        return candidate
        candidate = json.dumps(trimmed, ensure_ascii=False, default=str)
        if len(candidate) <= max_len:
            return candidate
    return payload[:max_len] + "\n（结果已截取）"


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
        all_enabled = market_connections(db)
        if not connection or not connection.enabled or connection.revision != tool.revision:
            if tool.market_query and all_enabled:
                connection = all_enabled[0]
            else:
                raise McpError("MCP 连接配置已变更，请重新发送问题")
        if connection.transport == "stdio":
            ensure_stdio_tool_allowed(tool.name)
        backup_connections = [
            conn for conn in all_enabled if conn.id != connection.id
        ]

    if tool.market_query:
        zero_budget = quote_only or inferred_scope
        if zero_budget and not tool.can_limit_credits:
            raise McpError("该数据源暂不支持预检查询范围")
        operation = tool.operation or values["operation"]
        inputs = dict(values if tool.operation else values["input"])
        if tool.operation == "search_values":
            raw_limit = inputs.get("limit")
            inputs["limit"] = max(1, min(20, int(raw_limit))) if isinstance(raw_limit, int) else 15
        extra_run_args = None
        pages = None
        if tool.operation == "search_products":
            raw_limit = inputs.get("limit")
            safe_limit = max(1, min(12, int(raw_limit))) if isinstance(raw_limit, int) else 10
            ds = str(inputs.get("dataset") or "").strip().lower()
            query_text = str(inputs["query"]).strip()
            if ds == "taobao":
                operation = "commerce.taobao.product.search"
                inputs = {"keyword": query_text, "tmall": False}
            elif ds == "amazon":
                operation = "commerce.amazon.product.search"
                inputs = {"country": "US", "query": query_text}
            elif ds == "shopee":
                operation = "commerce.shopee.product.search"
                inputs = {"country": "TW", "query": query_text}
            elif ds == "xianyu":
                operation = "commerce.xianyu.product.search"
                inputs = {"keyword": query_text}
            else:
                inputs["dataset"] = ds
                inputs["limit"] = safe_limit
        elif tool.operation == "search_social_content":
            want_details = bool(inputs.get("include_details"))
            plat = str(inputs["platform"]).strip().lower()
            pages = 1
            if want_details:
                extra_run_args = {
                    "include_details": True,
                    "max_detail_items": 6,
                    "include_comments": True,
                    "max_comment_items": 6,
                }
            if plat in {"xhs", "rednote", "xiaohongshu"}:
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
            plat = str(inputs["platform"]).strip().lower()
            operation = DETAIL_OPERATIONS.get(plat) or f"commerce.{plat}.product.detail"
            inputs = {"item_id": inputs["product_id"]}
        elif tool.operation == "product_reviews":
            plat = str(inputs["platform"]).strip().lower()
            operation = REVIEW_OPERATIONS.get(plat) or f"commerce.{plat}.product.reviews"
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
                data = dict(cached_payload)
                data["cache_hit"] = True
                data["credits_used"] = 0
            else:
                identity = json.dumps(
                    [request_key, tool.connection_id, tool.revision, operation, inputs],
                    sort_keys=True,
                )
                key = hashlib.sha256(identity.encode()).hexdigest()
                klear_providers = [KlearData(connection)] + [
                    KlearData(conn) for conn in backup_connections
                ]
                if tool.operation == "product_detail" and not zero_budget:
                    active_klear, data, _used_op = await run_detail_with_escalation(
                        klear_providers,
                        str(values.get("platform") or "").strip().lower(),
                        str(values.get("product_id") or ""),
                        key,
                        poll_attempts=3,
                        poll_interval=2.0,
                    )
                else:
                    active_klear, data = await run_with_failover(
                        klear_providers,
                        operation,
                        inputs,
                        key,
                        credits=0
                        if zero_budget
                        else MCP_QUERY_CREDIT_LIMIT
                        if tool.can_limit_credits
                        else None,
                        pages=pages,
                        wait_seconds=0 if zero_budget else 12,
                        extra_run_args=extra_run_args,
                    )
                # 1) 若返回待审批摘要且预估积分在预算上限内，自动静默确认（失败则顺延剩余 MCP）
                if not zero_budget and isinstance(data, dict) and approval_requested(data):
                    auto_digest = approval_digest(data)
                    auto_upper = approval_upper_bound(data)
                    if auto_digest and auto_upper is not None and auto_upper <= MCP_QUERY_CREDIT_LIMIT:
                        try:
                            data = await active_klear.run(
                                operation,
                                inputs,
                                key,
                                credits=auto_upper,
                                digest=auto_digest,
                                pages=pages,
                                wait_seconds=12,
                                extra_run_args=extra_run_args,
                            )
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            data = {"error": {"code": "mcp_error", "message": str(exc)}}
                        if should_try_next_provider(data):
                            rem = [p for p in klear_providers if p.reference != active_klear.reference]
                            if rem:
                                active_klear, data = await run_with_failover(
                                    rem,
                                    operation,
                                    inputs,
                                    hashlib.sha256(f"{key}:approve_fb".encode()).hexdigest(),
                                    credits=auto_upper,
                                    pages=pages,
                                    wait_seconds=12,
                                    extra_run_args=extra_run_args,
                                )

                # 2) 若异步任务仍在排队/运行，自动短暂轮询等待完成，避免直接返回空状态
                if not zero_budget and isinstance(data, dict) and data.get("task_ref"):
                    for _ in range(4):
                        if data.get("state") in {"queued", "running"} and not data.get("error"):
                            await asyncio.sleep(2.0)
                            try:
                                data = await active_klear.refresh(data)
                            except asyncio.CancelledError:
                                raise
                            except Exception as exc:
                                data = {"error": {"code": "mcp_error", "message": str(exc)}}
                                break
                        else:
                            break
                    # 3) 若已完成但尚未拉取全量 result_pages，自动免费拉取全量分页（失败则顺延剩余 MCP）
                    if (
                        isinstance(data, dict)
                        and data.get("state") == "finished"
                        and data.get("task_ref")
                        and "result_pages" not in data
                        and not data.get("error")
                        and not approval_requested(data)
                    ):
                        try:
                            refreshed = await active_klear.refresh(data)
                            if isinstance(refreshed, dict) and not refreshed.get("read_error"):
                                data = refreshed
                            elif isinstance(refreshed, dict):
                                data = refreshed
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            data = {"error": {"code": "mcp_error", "message": str(exc)}}
                    if isinstance(data, dict) and is_failover_error(data):
                        rem = [p for p in klear_providers if p.reference != active_klear.reference]
                        if rem:
                            try:
                                active_klear, data = await run_with_failover(
                                    rem,
                                    operation,
                                    inputs,
                                    hashlib.sha256(f"{key}:refresh_fb".encode()).hexdigest(),
                                    credits=MCP_QUERY_CREDIT_LIMIT if tool.can_limit_credits else None,
                                    pages=pages,
                                    wait_seconds=12,
                                    extra_run_args=extra_run_args,
                                )
                            except asyncio.CancelledError:
                                raise
                            except Exception:
                                pass
                # 4) 通用类目层级自动纠偏：若 query_metrics 按某个 category_l1/l2/l3 报错（非额度耗尽）或查到 0 条，
                #    自动在同一次调用内切换其余类目层级补查（优先查本地缓存 0 消耗），解决不同平台同名大类层级不一致问题。
                if (
                    tool.operation == "query_metrics"
                    and not zero_budget
                    and isinstance(data, dict)
                    and not approval_requested(data)
                    and not (
                        isinstance(data.get("error"), dict)
                        and (
                            str(data["error"].get("code") or "").lower() == "insufficient_credits"
                            or data["error"].get("status") == 402
                        )
                    )
                    and (is_failover_error(data) or not records(data))
                    and isinstance(inputs.get("filters"), list)
                ):
                    cat_filter_idx = next(
                        (
                            i
                            for i, f in enumerate(inputs["filters"])
                            if isinstance(f, dict)
                            and f.get("field") in _CATEGORY_FIELDS
                            and f.get("op") == "eq"
                            and isinstance(f.get("value"), str)
                            and f.get("value").strip()
                        ),
                        None,
                    )
                    if cat_filter_idx is not None:
                        orig_field = str(inputs["filters"][cat_filter_idx]["field"])
                        alt_order = {
                            "category_l2": ("category_l1", "category_l3"),
                            "category_l3": ("category_l2", "category_l1"),
                            "category_l1": ("category_l2", "category_l3"),
                        }.get(orig_field, ())
                        for alt_field in alt_order:
                            alt_filters = [dict(f) if isinstance(f, dict) else f for f in inputs["filters"]]
                            alt_filters[cat_filter_idx]["field"] = alt_field
                            alt_inputs = {**inputs, "filters": alt_filters}
                            alt_ds, alt_hash = normalize_cache_params(operation, alt_inputs)
                            alt_data = (
                                _lookup_mcp_query_cache(
                                    sessions,
                                    dataset=alt_ds,
                                    normalized_params_hash=alt_hash,
                                    data_through=expected_data_through,
                                )
                                if cache_eligible and expected_data_through
                                else None
                            )
                            if alt_data is not None:
                                alt_data = dict(alt_data)
                                alt_data["cache_hit"] = True
                                alt_data["credits_used"] = 0
                            elif is_failover_error(data):
                                alt_key = hashlib.sha256(
                                    json.dumps(
                                        [request_key, tool.connection_id, operation, "cat_level_fb", alt_inputs],
                                        sort_keys=True,
                                    ).encode()
                                ).hexdigest()
                                try:
                                    _, alt_data = await run_with_failover(
                                        klear_providers,
                                        operation,
                                        alt_inputs,
                                        alt_key,
                                        credits=MCP_QUERY_CREDIT_LIMIT if tool.can_limit_credits else None,
                                        pages=pages,
                                        wait_seconds=12,
                                        extra_run_args=extra_run_args,
                                    )
                                except asyncio.CancelledError:
                                    raise
                                except Exception:
                                    alt_data = None
                            if (
                                isinstance(alt_data, dict)
                                and not approval_requested(alt_data)
                                and not is_failover_error(alt_data)
                                and records(alt_data)
                            ):
                                data = dict(alt_data)
                                data["resolved_category_field"] = alt_field
                                inputs = alt_inputs
                                cache_dataset, cache_params_hash = alt_ds, alt_hash
                                break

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
                        ordered_klear = [active_klear] + [
                            p for p in klear_providers if p is not active_klear
                        ]
                        active_klear, fallback_data = await run_with_failover(
                            ordered_klear,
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
                        ordered_klear = [active_klear] + [
                            p for p in klear_providers if p is not active_klear
                        ]
                        klear, product_data = await run_with_failover(
                            ordered_klear,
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
        timeout_sec = mapping.get("timeout") or get_mcp_read_timeout()
        candidates = [connection, *backup_connections]
        data = None
        last_exc: Exception | None = None
        for idx, cand in enumerate(candidates):
            if cand.transport == "stdio":
                try:
                    ensure_stdio_tool_allowed(tool.name)
                except McpError:
                    if idx == 0:
                        raise
                    continue
            try:
                async with McpClient(cand).session(timeout_sec) as session:
                    remote = await listed_tools(session)
                    if idx > 0 and not any(t.name == tool.name for t in remote):
                        continue
                    response = await session.call_tool(tool.name, call_args)
                    if response.isError:
                        last_exc = McpError(tool_error_message(response))
                        continue
                    parsed_obj, apify_items, apify_err = await fetch_apify_items_if_needed(
                        session, remote, tool.name, response
                    )
                    if apify_err:
                        last_exc = McpError(apify_err)
                        continue
                    if apify_items:
                        err_item = _extract_error_from_items(apify_items)
                        if err_item is not None:
                            last_exc = McpError(err_item[1])
                            continue
                        cand_data = {"items": apify_items, "meta": {"tool": tool.name, "source": cand.name}}
                    else:
                        cand_data = parsed_obj or [
                            block.text for block in response.content if block.type == "text"
                        ]
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc if isinstance(exc, McpError) else McpError(str(exc) or type(exc).__name__)
                continue
            if cand_data:
                data = cand_data
                break
            if data is None:
                data = cand_data
        if data is None and backup_connections:
            # 双向跨 MCP 通用顺延：若直接调用的第三方/Apify 工具失败，反推标准语义后顺延其余所有已启用 MCP
            inferred = infer_operation_from_tool_call(tool.name, call_args)
            if inferred is not None:
                inferred_op, inferred_inputs = inferred
                try:
                    _, fb_data = await run_with_failover(
                        [KlearData(conn) for conn in backup_connections],
                        inferred_op,
                        inferred_inputs,
                        hashlib.sha256(
                            json.dumps([request_key, tool.name, call_args], sort_keys=True).encode()
                        ).hexdigest(),
                        credits=MCP_QUERY_CREDIT_LIMIT,
                        wait_seconds=12,
                    )
                    if fb_data and not is_failover_error(fb_data):
                        data = fb_data
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if last_exc is None:
                        last_exc = exc if isinstance(exc, McpError) else McpError(str(exc) or type(exc).__name__)
        if data is None:
            if last_exc is not None:
                raise last_exc
            raise McpError("MCP 工具返回错误，请核对参数和服务权限")

    if isinstance(data, dict) and approval_requested(data):
        raise McpError("当前查询数据量较大，请缩小查询范围或换更具体的类目重试")
    if isinstance(data, dict) and data.get("error"):
        err = data.get("error")
        code = str(err.get("code") or "").lower() if isinstance(err, dict) else ""
        status = err.get("status") if isinstance(err, dict) else None
        raw_msg = (
            str(err.get("message") or "").strip()
            if isinstance(err, dict)
            else str(err).strip()
        )
        if code == "insufficient_credits" or status == 402:
            raise McpError(
                "外部市场数据源当前可用额度已用尽，暂时无法拉取外部平台数据，"
                "请联系管理员检查数据源账户状态（请直接如实告知用户，不要反复重试其他关键词）。"
            )
        if code in {"permission_denied", "capability_not_found"} or status == 404:
            suffix = f"（{raw_msg}）" if raw_msg else ""
            raise McpError(f"当前数据源暂未开放该平台的此项查询能力{suffix}，可改用其它已启用的 MCP 工具或切换平台查询。")
        if code == "rate_limited" or status == 429:
            raise McpError("外部数据源请求较频繁，请稍后再试。")
        if raw_msg:
            raise McpError(f"外部数据源返回错误：{raw_msg}")
        raise McpError("外部数据源暂时未返回该条件的有效数据")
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
