"""通用多 MCP 能力适配与数据归一化层。

让非 KlearData 的已启用 MCP（如 Apify Actor MCP、第三方标准 HTTP/SSE/stdio MCP）
能够与 KlearData 无缝共同参与全系统的按优先级自动顺延（Failover）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from app.integrations.mcp_client import (
    McpError,
    ensure_stdio_tool_allowed,
    tool_error_message,
    tool_object,
)

logger = logging.getLogger(__name__)

_PRODUCT_URL_TEMPLATES = {
    "jd": "https://item.jd.com/{}.html",
    "tmall": "https://detail.tmall.com/item.htm?id={}",
    "taobao": "https://item.taobao.com/item.htm?id={}",
    "douyin": "https://haohuo.jinritemai.com/views/product/item2?id={}",
    "1688": "https://detail.1688.com/offer/{}.html",
    "pdd": "https://mobile.yangkeduo.com/goods.html?goods_id={}",
}

_DESTRUCTIVE_TOOL_EXACT = frozenset(
    {
        "cancel",
        "export",
        "abort-actor-run",
        "abort_actor_run",
        "list_plans",
        "get_subscription",
        "get_pricing",
        "get_usage",
    }
)
_DESTRUCTIVE_TOOL_PREFIXES = (
    "delete_",
    "remove_",
    "drop_",
    "destroy_",
    "abort_",
    "cancel_",
    "kill_",
    "terminate_",
    "purge_",
    "wipe_",
)

_PLATFORM_KEYWORDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "taobao": ("淘宝", ("taobao",)),
    "tmall": ("天猫", ("tmall", "taobao")),
    "jd": ("京东", ("jd", "jingdong")),
    "douyin": ("抖音", ("douyin", "tiktok")),
    "xhs": ("小红书", ("rednote", "xhs", "xiaohongshu")),
    "pdd": ("拼多多", ("pdd", "pinduoduo")),
    "1688": ("1688", ("1688", "alibaba")),
    "amazon": ("亚马逊", ("amazon", "amzn")),
    "shopee": ("Shopee", ("shopee",)),
    "xianyu": ("闲鱼", ("xianyu", "goofish")),
}


def is_remote_tool_safe_for_chat(tool: Any) -> bool:
    """判断远程 HTTP/SSE MCP 工具是否可暴露给聊天 Agent。

    全平台通用原则：MCP 规范中非只读工具的 destructiveHint 默认即为 True（如所有 Apify Actor 爬虫），
    因此不能按 readOnlyHint 或默认 destructiveHint 一刀切丢弃数据采集工具，
    仅屏蔽明确的删除/终止/计费管理类操作。
    """
    name = getattr(tool, "name", "") or ""
    norm = _norm_name(name)
    if not norm:
        return False
    if name.lower() in _DESTRUCTIVE_TOOL_EXACT or norm in _DESTRUCTIVE_TOOL_EXACT:
        return False
    if any(norm.startswith(prefix) for prefix in _DESTRUCTIVE_TOOL_PREFIXES):
        return False
    return True


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")


def _tool_props(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "inputSchema", None)
    if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
        return schema["properties"]
    return {}


def _is_tool_callable(tool: Any, *, transport: str) -> bool:
    if transport != "stdio":
        return True
    annotations = getattr(tool, "annotations", None)
    read_only = getattr(annotations, "readOnlyHint", None) if annotations else None
    try:
        ensure_stdio_tool_allowed(getattr(tool, "name", ""), read_only_hint=read_only)
        return True
    except McpError:
        return False


def _filter_by_schema(args: dict[str, Any], props: dict[str, Any]) -> dict[str, Any]:
    if not props:
        return {k: v for k, v in args.items() if v is not None}
    return {k: v for k, v in args.items() if k in props and v is not None}


def infer_platforms_from_tools(tools: list[Any]) -> dict[str, str]:
    """从任意非 KlearData MCP 工具名称与 Schema 推断其可支持的平台（全平台通用）。"""
    found: dict[str, str] = {}
    label_by_code = {code: label for code, (label, _) in _PLATFORM_KEYWORDS.items()}
    for tool in tools or []:
        norm = _norm_name(getattr(tool, "name", ""))
        if not norm:
            continue
        tokens = set(norm.split("_"))
        for code, (label, aliases) in _PLATFORM_KEYWORDS.items():
            if any(
                (alias in tokens) if len(alias) <= 3 else (alias in norm)
                for alias in aliases
            ):
                found.setdefault(label, code)
        props = _tool_props(tool)
        for key in ("platform", "dataset", "marketplace", "site"):
            spec = props.get(key)
            if isinstance(spec, dict) and isinstance(spec.get("enum"), list):
                for val in spec["enum"]:
                    if isinstance(val, str) and val.strip():
                        low = val.strip().lower()
                        found.setdefault(label_by_code.get(low, val.strip()), low)
    return found


def infer_operation_from_tool_call(
    tool_name: str, arguments: dict[str, Any]
) -> tuple[str, dict[str, Any]] | None:
    """将直接调用的第三方/Apify 工具反推为标准业务 (operation, inputs)，支持双向跨 MCP 顺延。"""
    norm = _norm_name(tool_name)
    args = arguments if isinstance(arguments, dict) else {}

    def _first_str(*keys: str) -> str:
        for k in keys:
            v = args.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
            if isinstance(v, list) and v:
                first = v[0]
                if isinstance(first, str) and first.strip():
                    return first.strip()
        return ""

    def _extract_id(raw: str) -> str:
        if not raw:
            return ""
        m = re.search(r"[?&](?:id|product_id|goods_id)=(\d+)", raw)
        if m:
            return m.group(1)
        m = re.search(r"/(\d{5,})(?:\.html)?", raw)
        if m:
            return m.group(1)
        return raw

    if ("taobao" in norm or "tmall" in norm) and "detail" in norm:
        item_id = _extract_id(_first_str("items", "urls", "startUrls", "url", "item_id", "product_id"))
        if item_id:
            if args.get("fetchReviews"):
                return "commerce.taobao.product.reviews", {"product_id": item_id}
            return "commerce.taobao.product.detail.v2", {"item_id": item_id}

    if ("taobao" in norm or "tmall" in norm) and "search" in norm:
        kw = _first_str("keyword", "keywords", "query", "q")
        if kw:
            if args.get("tmallOnly"):
                return "search_products", {"dataset": "tmall", "query": kw, "limit": 10}
            return "commerce.taobao.product.search", {"keyword": kw, "tmall": False}

    if re.search(r"(^|_)jd(_|$)", norm) and ("product" in norm or "detail" in norm or "search" in norm):
        pid = _extract_id(_first_str("productIds", "startUrls", "url", "sku_id", "item_id"))
        if pid and not args.get("keywords"):
            return "commerce.jd.product.detail", {"item_id": pid}
        kw = _first_str("keywords", "keyword", "query", "q")
        if kw:
            return "search_products", {"dataset": "jd", "query": kw, "limit": 10}

    if ("rednote" in norm or re.search(r"(^|_)xhs(_|$)", norm) or "xiaohongshu" in norm) and "search" in norm:
        kw = _first_str("keywords", "keyword", "query", "q")
        if kw:
            return "social.xhs.note.search", {"query": kw}

    if "douyin" in norm and "search" in norm:
        kw = _first_str("keywords", "keyword", "query", "q")
        if kw:
            return "search_social_content", {"platform": "douyin", "query": kw, "pages": 1}

    if norm in {"product_detail", "get_product_detail", "item_detail"}:
        plat = _first_str("platform", "marketplace").lower() or "taobao"
        item_id = _extract_id(_first_str("item_id", "product_id", "sku_id", "url"))
        if item_id:
            return f"commerce.{plat}.product.detail", {"item_id": item_id}

    if norm in {"search_products", "product_search"}:
        plat = _first_str("dataset", "platform", "marketplace").lower() or "taobao"
        kw = _first_str("query", "keyword", "keywords", "q")
        if kw:
            if plat == "taobao":
                return "commerce.taobao.product.search", {"keyword": kw, "tmall": False}
            return "search_products", {"dataset": plat, "query": kw, "limit": 10}

    return None


def supports_any_detail_tool(
    tools: list[Any],
    *,
    transport: str = "streamable_http",
    capabilities: dict[str, Any] | None = None,
) -> bool:
    """判断该 MCP 是否具备任意平台的商品详情采集工具（不限于 KlearData）。"""
    for platform in ("taobao", "tmall", "jd", "douyin"):
        op = {
            "taobao": "commerce.taobao.product.detail.v2",
            "tmall": "commerce.taobao.product.detail.v2",
            "jd": "commerce.jd.product.detail",
            "douyin": "commerce.douyin.product.detail",
        }[platform]
        if (
            match_adapted_tool(
                tools,
                op,
                {"item_id": "1"},
                transport=transport,
                capabilities=capabilities,
            )
            is not None
        ):
            return True
    return False


def _product_url(platform: str, item_id: str) -> str:
    tpl = _PRODUCT_URL_TEMPLATES.get(platform)
    if tpl and item_id and not str(item_id).startswith(("http://", "https://")):
        return tpl.format(item_id)
    return str(item_id)


def _find_tool(tools: list[Any], predicate, *, transport: str):
    for tool in tools or []:
        if not _is_tool_callable(tool, transport=transport):
            continue
        if predicate(tool, _norm_name(getattr(tool, "name", "")), _tool_props(tool)):
            return tool
    return None


def match_adapted_tool(
    tools: list[Any],
    operation: str,
    inputs: dict[str, Any],
    *,
    transport: str = "streamable_http",
    capabilities: dict[str, Any] | None = None,
    extra_run_args: dict[str, Any] | None = None,
) -> tuple[Any, dict[str, Any], str] | None:
    """将标准业务 operation 映射到非 KlearData MCP 工具。

    返回 `(tool_obj, arguments, semantic_kind)`；若该 MCP 不支持该 operation，返回 `None`。
    semantic_kind 取值：'detail' | 'reviews' | 'search_products' | 'social' | 'generic'
    """
    op = (operation or "").strip().lower()
    inputs = inputs if isinstance(inputs, dict) else {}
    extra = extra_run_args if isinstance(extra_run_args, dict) else {}
    cap_map = capabilities if isinstance(capabilities, dict) else {}

    # 0) 优先尊重用户在 MCP 连接中显式配置的 capabilities 映射
    tool_by_name = {getattr(t, "name", ""): t for t in (tools or [])}
    for cap_key in (op, _semantic_capability_key(op)):
        cfg = cap_map.get(cap_key)
        if isinstance(cfg, dict) and cfg.get("tool") in tool_by_name:
            t = tool_by_name[cfg["tool"]]
            if _is_tool_callable(t, transport=transport):
                arg_map = cfg.get("argument_map") or {}
                mapped = {arg_map.get(k, k): v for k, v in inputs.items() if v is not None}
                return t, _filter_by_schema(mapped, _tool_props(t)), _semantic_capability_key(op)

    # 1) 淘宝/天猫单品详情
    if op.startswith("commerce.taobao.product.detail"):
        item_id = str(inputs.get("item_id") or inputs.get("product_id") or "").strip()
        if not item_id:
            return None
        url = _product_url("taobao", item_id)
        # Apify zen-studio--taobao-detail-scraper 或同类工具
        tool = _find_tool(
            tools,
            lambda t, n, p: ("taobao" in n or "tmall" in n) and "detail" in n,
            transport=transport,
        )
        if tool is not None:
            props = _tool_props(tool)
            args = _filter_by_schema(
                {
                    "items": [url],
                    "urls": [url],
                    "startUrls": [url],
                    "url": url,
                    "item_id": item_id,
                    "product_id": item_id,
                    "fetchReviews": False,
                    "waitSecs": 45,
                },
                props,
            )
            return tool, args, "detail"
        # 通用标准 product_detail 工具
        tool = _find_tool(
            tools,
            lambda t, n, p: n in {"product_detail", "get_product_detail", "item_detail"},
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": "taobao",
                    "item_id": item_id,
                    "product_id": item_id,
                    "url": url,
                },
                _tool_props(tool),
            )
            return tool, args, "detail"
        return None

    # 2) 京东单品详情
    if op == "commerce.jd.product.detail":
        item_id = str(inputs.get("item_id") or inputs.get("sku_id") or inputs.get("product_id") or "").strip()
        if not item_id:
            return None
        url = _product_url("jd", item_id)
        # Apify silentflow--jd-products-scraper 或同类工具
        tool = _find_tool(
            tools,
            lambda t, n, p: bool(re.search(r"(^|_)jd(_|$)", n))
            and ("product" in n or "detail" in n)
            and any(k in p for k in ("productIds", "startUrls", "url", "item_id", "sku_id")),
            transport=transport,
        )
        if tool is not None:
            props = _tool_props(tool)
            candidate_args: dict[str, Any] = {
                "includeDetails": True,
                "maxItems": 1,
                "waitSecs": 45,
            }
            if "productIds" in props:
                candidate_args["productIds"] = [item_id]
            elif "startUrls" in props:
                candidate_args["startUrls"] = [url]
            elif "url" in props:
                candidate_args["url"] = url
            elif "sku_id" in props:
                candidate_args["sku_id"] = item_id
            elif "item_id" in props:
                candidate_args["item_id"] = item_id
            return tool, _filter_by_schema(candidate_args, props), "detail"
        tool = _find_tool(
            tools,
            lambda t, n, p: n in {"product_detail", "get_product_detail", "item_detail"},
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": "jd",
                    "item_id": item_id,
                    "sku_id": item_id,
                    "product_id": item_id,
                    "url": url,
                },
                _tool_props(tool),
            )
            return tool, args, "detail"
        return None

    # 3) 抖音单品详情
    if op == "commerce.douyin.product.detail":
        item_id = str(inputs.get("item_id") or inputs.get("product_id") or "").strip()
        if not item_id:
            return None
        url = _product_url("douyin", item_id)
        tool = _find_tool(
            tools,
            lambda t, n, p: ("douyin" in n and "detail" in n)
            or n in {"product_detail", "get_product_detail", "item_detail"},
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": "douyin",
                    "item_id": item_id,
                    "product_id": item_id,
                    "url": url,
                    "waitSecs": 45,
                },
                _tool_props(tool),
            )
            return tool, args, "detail"
        return None

    # 4) 商品评论（淘宝/天猫/京东）
    if op in {"commerce.taobao.product.reviews", "commerce.jd.product.reviews"}:
        platform = "jd" if "jd" in op else "taobao"
        item_id = str(
            inputs.get("product_id") or inputs.get("sku_id") or inputs.get("item_id") or ""
        ).strip()
        if not item_id:
            return None
        url = _product_url(platform, item_id)
        if platform == "taobao":
            tool = _find_tool(
                tools,
                lambda t, n, p: ("taobao" in n or "tmall" in n)
                and ("review" in n or ("detail" in n and "fetchReviews" in p)),
                transport=transport,
            )
            if tool is not None:
                args = _filter_by_schema(
                    {
                        "items": [url],
                        "url": url,
                        "product_id": item_id,
                        "fetchReviews": True,
                        "maxReviewsPerItem": 25,
                        "waitSecs": 45,
                    },
                    _tool_props(tool),
                )
                return tool, args, "reviews"
        tool = _find_tool(
            tools,
            lambda t, n, p: n in {"product_reviews", "get_product_reviews"}
            or (platform in n and "review" in n),
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": platform,
                    "product_id": item_id,
                    "sku_id": item_id,
                    "item_id": item_id,
                    "url": url,
                    "waitSecs": 45,
                },
                _tool_props(tool),
            )
            return tool, args, "reviews"
        return None

    # 5) 商品搜索（淘宝/天猫/京东）
    if op in {"commerce.taobao.product.search", "search_products"}:
        keyword = str(inputs.get("keyword") or inputs.get("query") or "").strip()
        if not keyword:
            return None
        dataset = str(inputs.get("dataset") or ("taobao" if "taobao" in op else "")).strip().lower()
        limit = int(inputs.get("limit") or 10)
        if dataset in {"taobao", "tmall", "taobao-tmall"} or "taobao" in op:
            tool = _find_tool(
                tools,
                lambda t, n, p: ("taobao" in n or "tmall" in n) and "search" in n,
                transport=transport,
            )
            if tool is not None:
                args = _filter_by_schema(
                    {
                        "keyword": keyword,
                        "query": keyword,
                        "maxItems": max(10, min(limit, 30)),
                        "tmallOnly": bool(dataset == "tmall" or inputs.get("tmall") is True),
                        "waitSecs": 45,
                    },
                    _tool_props(tool),
                )
                return tool, args, "search_products"
        if dataset == "jd":
            tool = _find_tool(
                tools,
                lambda t, n, p: bool(re.search(r"(^|_)jd(_|$)", n))
                and ("product" in n or "search" in n)
                and any(k in p for k in ("keywords", "keyword", "query")),
                transport=transport,
            )
            if tool is not None:
                args = _filter_by_schema(
                    {
                        "keywords": [keyword],
                        "keyword": keyword,
                        "query": keyword,
                        "maxItems": max(5, min(limit, 30)),
                        "waitSecs": 45,
                    },
                    _tool_props(tool),
                )
                return tool, args, "search_products"
        # 通用 search_products 工具
        tool = _find_tool(
            tools,
            lambda t, n, p: n in {"search_products", "product_search"},
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": dataset or "taobao",
                    "dataset": dataset or "taobao",
                    "keyword": keyword,
                    "query": keyword,
                    "limit": limit,
                },
                _tool_props(tool),
            )
            return tool, args, "search_products"
        return None

    # 6) 社媒内容检索（小红书 / 抖音）
    if op in {"social.xhs.note.search", "search_social_content"}:
        keyword = str(inputs.get("query") or inputs.get("keyword") or "").strip()
        if not keyword:
            return None
        platform = "xhs" if "xhs" in op else str(inputs.get("platform") or "").strip().lower()
        include_details = bool(inputs.get("include_details") or extra.get("include_details"))
        if platform in {"xhs", "rednote", "xiaohongshu"}:
            tool = _find_tool(
                tools,
                lambda t, n, p: ("rednote" in n or re.search(r"(^|_)xhs(_|$)", n) or "xiaohongshu" in n)
                and "search" in n,
                transport=transport,
            )
            if tool is not None:
                args = _filter_by_schema(
                    {
                        "keywords": [keyword],
                        "keyword": keyword,
                        "query": keyword,
                        "maxResults": 15,
                        "includeFullBody": include_details,
                        "waitSecs": 45,
                    },
                    _tool_props(tool),
                )
                return tool, args, "social"
        if platform == "douyin":
            tool = _find_tool(
                tools,
                lambda t, n, p: "douyin" in n and "search" in n,
                transport=transport,
            )
            if tool is not None:
                args = _filter_by_schema(
                    {
                        "keywords": [keyword],
                        "keyword": keyword,
                        "query": keyword,
                        "maxResultsPerQuery": 15,
                        "maxResults": 15,
                        "waitSecs": 45,
                    },
                    _tool_props(tool),
                )
                return tool, args, "social"
        tool = _find_tool(
            tools,
            lambda t, n, p: n in {"search_social_content", "social_search"},
            transport=transport,
        )
        if tool is not None:
            args = _filter_by_schema(
                {
                    "platform": platform or "xhs",
                    "query": keyword,
                    "keyword": keyword,
                    "include_details": include_details,
                },
                _tool_props(tool),
            )
            return tool, args, "social"
        return None

    # 7) 直接同名标准工具匹配（如其它 MCP 提供 query_metrics / search_values 等）
    direct = tool_by_name.get(operation)
    if direct is not None and _is_tool_callable(direct, transport=transport):
        return direct, _filter_by_schema(inputs, _tool_props(direct)), "generic"

    # 8) 全平台通用 Schema 驱动兜底匹配：针对任意未知平台（如 1688、pdd、amazon、shopee、自定义平台等）
    return _generic_schema_match(tools, op, inputs, transport=transport)


def _extract_operation_platform(op: str, inputs: dict[str, Any]) -> str:
    m = re.match(r"^(?:commerce|social)\.([a-z0-9_-]+)\.", op)
    if m:
        return m.group(1)
    for key in ("platform", "dataset", "marketplace"):
        val = inputs.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    return ""


def _generic_schema_match(
    tools: list[Any],
    op: str,
    inputs: dict[str, Any],
    *,
    transport: str,
) -> tuple[Any, dict[str, Any], str] | None:
    """不硬编码任何单一平台，按平台关键字 + 语义动作 + Schema 字段自动适配任意第三方 MCP 工具。"""
    plat = _extract_operation_platform(op, inputs)
    semantic = _semantic_capability_key(op)
    if semantic == "generic":
        return None
    aliases = _PLATFORM_KEYWORDS.get(plat, (plat, (plat,)))[1] if plat else ()

    def _matches_platform(norm: str) -> bool:
        if not aliases:
            return False
        tokens = set(norm.split("_"))
        return any((a in tokens) if len(a) <= 3 else (a in norm) for a in aliases if a)

    action_words = {
        "detail": ("detail", "product", "item", "goods"),
        "reviews": ("review", "comment", "rating"),
        "search_products": ("search", "product", "item", "goods", "scraper"),
        "social": ("search", "note", "post", "video", "social"),
    }.get(semantic, ())

    candidate = _find_tool(
        tools,
        lambda t, n, p: is_remote_tool_safe_for_chat(t)
        and _matches_platform(n)
        and any(w in n for w in action_words),
        transport=transport,
    )
    if candidate is None:
        generic_names = {
            "detail": {"product_detail", "get_product_detail", "item_detail"},
            "reviews": {"product_reviews", "get_product_reviews"},
            "search_products": {"search_products", "product_search"},
            "social": {"search_social_content", "social_search"},
        }.get(semantic, set())
        candidate = _find_tool(
            tools,
            lambda t, n, p: n in generic_names,
            transport=transport,
        )
    if candidate is None:
        return None

    props = _tool_props(candidate)
    kw = str(inputs.get("keyword") or inputs.get("query") or "").strip()
    item_id = str(inputs.get("item_id") or inputs.get("product_id") or inputs.get("sku_id") or "").strip()
    url = _product_url(plat, item_id) if item_id else ""
    limit = int(inputs.get("limit") or 10)
    raw_args: dict[str, Any] = {
        "platform": plat or None,
        "dataset": plat or None,
        "marketplace": plat or None,
        "keyword": kw or None,
        "query": kw or None,
        "q": kw or None,
        "keywords": [kw] if kw else None,
        "item_id": item_id or None,
        "product_id": item_id or None,
        "sku_id": item_id or None,
        "productIds": [item_id] if item_id else None,
        "items": [url or item_id] if (url or item_id) else None,
        "urls": [url] if url else None,
        "startUrls": [url] if url else None,
        "url": url or None,
        "limit": limit,
        "maxItems": max(1, min(limit, 30)),
        "maxResults": max(1, min(limit, 30)),
        "waitSecs": 45,
    }
    filtered = _filter_by_schema(raw_args, props)
    if not filtered:
        return None
    return candidate, filtered, semantic


def _semantic_capability_key(op: str) -> str:
    if "detail" in op:
        return "detail"
    if "review" in op:
        return "reviews"
    if "search_products" in op or "product.search" in op:
        return "search_products"
    if "social" in op:
        return "social"
    return "generic"


def _extract_json_payloads(res: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """从 MCP CallToolResult 中尽量提取结构化对象和条目列表。"""
    obj = tool_object(res)
    items: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        for key in ("items", "results", "data", "records", "products", "notes"):
            val = obj.get(key)
            if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                items = list(val)
                break
    elif isinstance(obj, list):
        items = [x for x in obj if isinstance(x, dict)]
        obj = None

    if not items:
        for block in getattr(res, "content", None) or []:
            if getattr(block, "type", "") != "text":
                continue
            text = (getattr(block, "text", "") or "").strip()
            if not text:
                continue
            try:
                parsed = json.loads(text)
            except ValueError:
                continue
            if isinstance(parsed, list):
                dict_rows = [x for x in parsed if isinstance(x, dict)]
                if dict_rows:
                    items = dict_rows
                    break
            elif isinstance(parsed, dict):
                if obj is None:
                    obj = parsed
                for key in ("items", "results", "data", "records", "products", "notes"):
                    val = parsed.get(key)
                    if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                        items = list(val)
                        break
                if items:
                    break
    return obj, items


def _extract_apify_refs(res: Any, parsed_obj: dict[str, Any] | None) -> tuple[str | None, str | None, str | None, int | None]:
    """提取 Apify Actor 执行返回的 (run_id, status, dataset_id, item_count)。"""
    run_id = None
    status = None
    dataset_id = None
    item_count = None

    if isinstance(parsed_obj, dict):
        data_node = parsed_obj.get("data") if isinstance(parsed_obj.get("data"), dict) else parsed_obj
        run_id = data_node.get("runId") or data_node.get("id") if data_node.get("status") else data_node.get("runId")
        status = data_node.get("status") or parsed_obj.get("status")
        storages = data_node.get("storages") or parsed_obj.get("storages")
        if isinstance(storages, dict):
            ds = ((storages.get("datasets") or {}).get("default")) if isinstance(storages.get("datasets"), dict) else None
            if isinstance(ds, dict):
                dataset_id = ds.get("id")
                item_count = ds.get("itemCount")
        if not dataset_id:
            dataset_id = (
                data_node.get("defaultDatasetId")
                or data_node.get("datasetId")
                or parsed_obj.get("defaultDatasetId")
                or parsed_obj.get("datasetId")
            )

    if not dataset_id or not run_id:
        for block in getattr(res, "content", None) or []:
            text = (getattr(block, "text", "") or "").strip()
            if not text:
                continue
            if not dataset_id:
                m = re.search(r'"?(?:defaultDatasetId|datasetId|dataset_id)"?\s*[:=]\s*"?([A-Za-z0-9_~-]{6,64})"?', text)
                if m:
                    dataset_id = m.group(1)
            if not run_id:
                m = re.search(r'"?(?:runId|run_id)"?\s*[:=]\s*"?([A-Za-z0-9_~-]{6,64})"?', text)
                if m:
                    run_id = m.group(1)
            if not status:
                m = re.search(r'"?status"?\s*[:=]\s*"?(READY|RUNNING|SUCCEEDED|FAILED|ABORTED|TIMED-OUT)"?', text)
                if m:
                    status = m.group(1)

    return (
        str(run_id) if run_id else None,
        str(status).upper() if status else None,
        str(dataset_id) if dataset_id else None,
        int(item_count) if isinstance(item_count, int) else None,
    )


async def fetch_apify_items_if_needed(
    session: Any,
    tools: list[Any],
    tool_name: str,
    res: Any,
    *,
    poll_attempts: int = 2,
    dataset_limit: int = 50,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str | None]:
    """针对 Apify Actor 返回的 runId/datasetId 自动等待完成并拉取真实数据条目。

    返回 `(parsed_obj, dataset_items, failure_reason)`。
    """
    parsed_obj, items = _extract_json_payloads(res)
    if items:
        return parsed_obj, items, None

    tool_names = {getattr(t, "name", "") for t in (tools or [])}
    run_id, status, dataset_id, item_count = _extract_apify_refs(res, parsed_obj)

    if status in {"READY", "RUNNING"} and run_id and "get-actor-run" in tool_names:
        for _ in range(poll_attempts):
            try:
                poll_res = await session.call_tool(
                    "get-actor-run", {"runId": run_id, "waitSecs": 20}
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return parsed_obj, [], f"查询 Apify 任务进度失败：{exc}"
            if poll_res.isError:
                return parsed_obj, [], tool_error_message(poll_res)
            poll_obj, poll_items = _extract_json_payloads(poll_res)
            if poll_obj:
                parsed_obj = poll_obj
            if poll_items:
                return parsed_obj, poll_items, None
            run_id2, status2, ds2, cnt2 = _extract_apify_refs(poll_res, poll_obj)
            run_id = run_id2 or run_id
            status = status2 or status
            dataset_id = ds2 or dataset_id
            item_count = cnt2 if cnt2 is not None else item_count
            if status not in {"READY", "RUNNING"}:
                break

    if status in {"FAILED", "ABORTED", "TIMED-OUT", "TIMING-OUT"}:
        return parsed_obj, [], f"Apify 采集任务未成功完成（状态：{status}）"

    if (
        dataset_id
        and (item_count is None or item_count > 0)
        and tool_name != "get-dataset-items"
        and "get-dataset-items" in tool_names
    ):
        try:
            ds_res = await session.call_tool(
                "get-dataset-items", {"datasetId": dataset_id, "limit": dataset_limit}
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return parsed_obj, [], f"读取 Apify 数据集失败：{exc}"
        if ds_res.isError:
            return parsed_obj, [], tool_error_message(ds_res)
        _, ds_items = _extract_json_payloads(ds_res)
        if ds_items:
            return parsed_obj, ds_items, None

    return parsed_obj, items, None


def _pick(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        val = row.get(key)
        if val not in (None, "", [], {}):
            return val
    return None


def _normalize_detail_item(raw: dict[str, Any], platform: str, item_id: str) -> dict[str, Any]:
    """将 Apify / 第三方商品详情字段归一化为系统标准字段（同时保留原始键避免丢失信息）。"""
    out = dict(raw)
    title = _pick(raw, "title", "name", "productTitle", "product_title", "itemName", "skuName")
    if title and not out.get("title"):
        out["title"] = title

    price = _pick(raw, "price", "currentPrice", "salePrice", "sale_price", "minPrice", "min_price", "jdPrice")
    if isinstance(price, dict):
        price = _pick(price, "amount", "value", "price", "current", "min")
    if price is not None and out.get("price") is None:
        out["price"] = price

    orig_price = _pick(raw, "originalPrice", "original_price", "originPrice", "origin_price", "marketPrice", "listPrice")
    if isinstance(orig_price, dict):
        orig_price = _pick(orig_price, "amount", "value", "price")
    if orig_price is not None and not out.get("original_price"):
        out["original_price"] = orig_price

    main_img = _pick(raw, "main_image", "mainImage", "pic_url", "picUrl", "image", "imageUrl", "cover")
    images = _pick(raw, "images", "main_imgs", "mainImages", "gallery", "imageUrls", "image_urls")
    if not main_img and isinstance(images, list) and images:
        first_img = images[0]
        main_img = first_img.get("url") if isinstance(first_img, dict) else first_img
    if main_img and not out.get("main_image"):
        out["main_image"] = main_img

    shop = _pick(raw, "shop_name", "shopName", "sellerName", "seller_name", "storeName", "shopTitle", "nick")
    if not shop and isinstance(raw.get("shop"), dict):
        shop = _pick(raw["shop"], "name", "shopName", "shop_name", "title")
    if not shop and isinstance(raw.get("seller"), dict):
        shop = _pick(raw["seller"], "name", "shopName", "nick", "title")
    if shop and not out.get("shop_name"):
        out["shop_name"] = shop

    sales = _pick(raw, "sales", "monthlySales", "monthly_sales", "salesCount", "totalSales", "soldCount", "sellCount", "commentCount")
    if sales is not None and not out.get("sales"):
        out["sales"] = sales

    stock = _pick(raw, "stock", "inventory", "totalStock", "quantity")
    if stock is not None and out.get("stock") is None:
        out["stock"] = stock

    good_ratio = _pick(raw, "good_ratio", "goodRatio", "goodRate", "positiveRate", "goodCommentsRatio")
    if good_ratio is not None and not out.get("good_ratio"):
        out["good_ratio"] = good_ratio

    delivery = _pick(raw, "delivery_from", "deliveryFrom", "location", "shipFrom", "origin")
    if delivery and not out.get("delivery_from"):
        out["delivery_from"] = delivery

    brand = _pick(raw, "brand", "brandName", "brand_name")
    if brand and not out.get("brand"):
        out["brand"] = brand

    # 规格属性字典 -> 标准 props=[{"name": k, "value": v}]
    if not out.get("props"):
        attrs = _pick(raw, "attributes", "specs", "specifications", "parameters", "params")
        if isinstance(attrs, dict):
            out["props"] = [
                {"name": str(k).strip(), "value": str(v).strip()}
                for k, v in attrs.items()
                if str(k).strip() and v not in (None, "")
            ]
        elif isinstance(attrs, list):
            props_list = []
            for entry in attrs:
                if isinstance(entry, dict):
                    k = _pick(entry, "name", "key", "label", "title")
                    v = _pick(entry, "value", "val", "text")
                    if k and v not in (None, ""):
                        props_list.append({"name": str(k).strip(), "value": str(v).strip()})
            if props_list:
                out["props"] = props_list

    # SKU / variants -> 标准 skus 列表
    if not out.get("skus"):
        variants = _pick(raw, "variants", "skuList", "sku_list", "options")
        if isinstance(variants, list) and variants:
            out["skus"] = variants

    if not out.get("product_id"):
        out["product_id"] = str(_pick(raw, "productId", "itemId", "skuId", "id") or item_id)
    if not out.get("detail_url"):
        out["detail_url"] = _pick(raw, "url", "itemUrl", "productUrl", "detailUrl") or _product_url(platform, item_id)
    out.setdefault("platform", platform)
    return out


def _extract_error_from_items(items: list[dict[str, Any]]) -> tuple[str, str] | None:
    """通用错误条目识别：若任意 MCP 返回的列表全部是错误对象（无业务字段），提取 (code, message)。"""
    if not items:
        return None
    business_keys = ("title", "name", "price", "content", "text", "product_id", "item_id", "sku_id", "url")
    for row in items:
        if not isinstance(row, dict) or not row.get("error"):
            return None
        if any(row.get(k) not in (None, "", [], {}) for k in business_keys):
            return None
    first = items[0]
    raw_err = first.get("error")
    if isinstance(raw_err, dict):
        code = str(raw_err.get("code") or "mcp_tool_error").strip()
        msg = str(raw_err.get("message") or first.get("message") or code).strip()
    else:
        code = str(raw_err or "mcp_tool_error").strip()
        msg = str(first.get("message") or code).strip()
    return code, msg


def _normalize_search_item(raw: dict[str, Any], platform: str) -> dict[str, Any]:
    out = dict(raw)
    pid = _pick(raw, "product_id", "item_id", "sku_id", "productId", "itemId", "skuId", "id")
    if pid is not None:
        out.setdefault("product_id", str(pid))
        if platform == "jd":
            out.setdefault("sku_id", str(pid))
    title = _pick(raw, "title", "name", "productTitle", "itemName")
    if title and not out.get("title"):
        out["title"] = title
    price = _pick(raw, "price", "currentPrice", "salePrice", "jdPrice")
    if isinstance(price, dict):
        price = _pick(price, "amount", "value", "price")
    if price is not None and out.get("price") is None:
        out["price"] = price
    orig_price = _pick(raw, "originalPrice", "original_price", "priceFromSearch", "marketPrice")
    if orig_price is not None and out.get("original_price") is None:
        out["original_price"] = orig_price
    sales = _pick(raw, "sales", "totalSold", "monthlySales", "salesCount", "soldCount")
    if sales is not None and out.get("sales") is None:
        out["sales"] = sales
    sales_signal = _pick(raw, "salesSignal", "sales_signal", "dealCnt", "realSales")
    if sales_signal is not None and not out.get("sales_signal"):
        out["sales_signal"] = sales_signal
    brand = _pick(raw, "brand", "brandName", "brand_name")
    if brand and not out.get("brand"):
        out["brand"] = brand
    shop = _pick(raw, "shop_name", "shopName", "sellerName", "shop", "storeName")
    if isinstance(shop, dict):
        shop = _pick(shop, "name", "shopName", "title")
    if shop and not out.get("shop_name"):
        out["shop_name"] = shop
    url = _pick(raw, "product_url", "item_url", "url", "itemUrl", "productUrl", "detailUrl")
    if url and not out.get("product_url"):
        out["product_url"] = url
    return out


def _normalize_social_item(raw: dict[str, Any], platform: str) -> dict[str, Any]:
    out = dict(raw)
    out.setdefault("platform", platform)
    title = _pick(raw, "title", "noteTitle", "desc", "description")
    if title and not out.get("title"):
        out["title"] = title
    text = _pick(raw, "body", "content", "text", "desc", "description", "noteDesc")
    if text and not out.get("text"):
        out["text"] = text
    author = _pick(raw, "author", "nickname", "authorName", "userName", "user")
    if isinstance(author, dict):
        author = _pick(author, "nickname", "name", "userName", "uniqueId")
    if author and not out.get("author"):
        out["author"] = author
    likes = _pick(raw, "likes", "like_count", "liked_count", "likeCount", "likedCount", "diggCount", "digg_count")
    if likes is not None and out.get("like_count") is None:
        out["like_count"] = likes
    comments = _pick(raw, "comment_count", "comments_count", "commentCount", "commentsCount")
    if comments is not None and out.get("comment_count") is None:
        out["comment_count"] = comments
    saves = _pick(raw, "collect_count", "collected_count", "collectCount", "collectedCount", "saves", "favorites")
    if saves is not None and out.get("collect_count") is None:
        out["collect_count"] = saves
    shares = _pick(raw, "share_count", "shareCount", "shares", "forwards")
    if shares is not None and out.get("share_count") is None:
        out["share_count"] = shares
    published = _pick(
        raw,
        "published_at",
        "publishTime",
        "publishedAt",
        "createTime",
        "create_time",
        "time",
        "date",
        "createdAt",
    )
    if published is not None and not out.get("published_at"):
        out["published_at"] = published
    url = _pick(raw, "url", "noteUrl", "videoUrl", "shareUrl", "share_url", "webUrl")
    if url and not out.get("url"):
        out["url"] = url
    post_id = _pick(raw, "id", "note_id", "noteId", "aweme_id", "awemeId", "video_id", "videoId")
    if post_id is not None and not out.get("id"):
        out["id"] = str(post_id)
    return out


def _normalize_review_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = []
    for row in items:
        nested = row.get("reviews") or row.get("comments")
        if isinstance(nested, list) and nested:
            for r in nested:
                if isinstance(r, dict):
                    reviews.append(
                        {
                            **r,
                            "content": _pick(r, "content", "text", "comment", "body", "review") or "",
                            "author": _pick(r, "author", "userName", "nickname", "user") or "",
                            "created_at": _pick(r, "created_at", "createdAt", "date", "time", "commentTime"),
                            "rating": _pick(r, "rating", "score", "stars"),
                        }
                    )
        else:
            reviews.append(
                {
                    **row,
                    "content": _pick(row, "content", "text", "comment", "body", "review") or "",
                    "author": _pick(row, "author", "userName", "nickname", "user") or "",
                    "created_at": _pick(row, "created_at", "createdAt", "date", "time", "commentTime"),
                    "rating": _pick(row, "rating", "score", "stars"),
                }
            )
    return reviews


async def execute_adapted_operation(
    session: Any,
    tools: list[Any],
    operation: str,
    inputs: dict[str, Any],
    *,
    transport: str = "streamable_http",
    capabilities: dict[str, Any] | None = None,
    extra_run_args: dict[str, Any] | None = None,
    source_name: str = "",
) -> dict[str, Any] | None:
    """在非 KlearData MCP 会话中匹配并执行等价工具，返回标准 KlearData 兼容结构。

    若当前 MCP 没有适配该 operation 的工具，返回 None（由调用方顺延下一连接）。
    """
    matched = match_adapted_tool(
        tools,
        operation,
        inputs,
        transport=transport,
        capabilities=capabilities,
        extra_run_args=extra_run_args,
    )
    if matched is None:
        return None

    tool_obj_def, call_args, semantic_kind = matched
    tool_name = getattr(tool_obj_def, "name", "")
    logger.info(
        "非 KlearData MCP (%s) 适配 %s -> 调用工具 %s",
        source_name or "unknown",
        operation,
        tool_name,
    )
    res = await session.call_tool(tool_name, call_args)
    if res.isError:
        detail = tool_error_message(res, default=f"MCP 工具 {tool_name} 调用失败")
        return {
            "state": "finished",
            "completion": {"kind": "failed", "reason": detail},
            "error": {"code": "mcp_tool_error", "message": detail},
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    parsed_obj, items, failure = await fetch_apify_items_if_needed(
        session, tools, tool_name, res
    )
    if failure:
        return {
            "state": "finished",
            "completion": {"kind": "failed", "reason": failure},
            "error": {"code": "mcp_tool_error", "message": failure},
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    if not items and isinstance(parsed_obj, dict):
        # 某些通用单品详情工具直接返回单个商品 dict 而非列表
        if semantic_kind == "detail" and any(
            k in parsed_obj for k in ("title", "name", "price", "currentPrice", "shopName", "shop_name")
        ):
            items = [parsed_obj]

    if not items:
        return {
            "state": "finished",
            "completion": {"kind": "empty", "reason": "未返回有效条目"},
            "results": [],
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    err_item = _extract_error_from_items(items)
    if err_item is not None:
        err_code, err_msg = err_item
        return {
            "state": "finished",
            "completion": {"kind": "failed", "reason": err_msg},
            "error": {"code": err_code, "message": err_msg},
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    op_lower = (operation or "").lower()
    if semantic_kind == "detail":
        platform = "jd" if "jd" in op_lower else "douyin" if "douyin" in op_lower else "taobao"
        item_id = str(inputs.get("item_id") or inputs.get("product_id") or inputs.get("sku_id") or "")
        normalized = [_normalize_detail_item(row, platform, item_id) for row in items]
        return {
            "state": "finished",
            "completion": {"kind": "complete", "reason": None},
            "results": [{"data": row, **row} for row in normalized],
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    if semantic_kind == "reviews":
        normalized_reviews = _normalize_review_items(items)
        return {
            "state": "finished",
            "completion": {"kind": "complete", "reason": None},
            "results": normalized_reviews,
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    if semantic_kind == "search_products":
        dataset = str(inputs.get("dataset") or ("taobao" if "taobao" in op_lower else "jd")).lower()
        normalized_products = [_normalize_search_item(row, dataset) for row in items]
        return {
            "state": "finished",
            "completion": {"kind": "complete", "reason": None},
            "results": normalized_products,
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    if semantic_kind == "social":
        platform = "xhs" if "xhs" in op_lower else str(inputs.get("platform") or "xhs").lower()
        normalized_posts = [_normalize_social_item(row, platform) for row in items]
        return {
            "state": "finished",
            "completion": {"kind": "complete", "reason": None},
            "results": normalized_posts,
            "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
        }

    return {
        "state": "finished",
        "completion": {"kind": "complete", "reason": None},
        "results": items,
        "meta": {"adapter": "mcp_generic", "tool": tool_name, "source": source_name},
    }
