"""平台识别、商品快照标准化与错误分类。这里不发起远程调用。"""
from __future__ import annotations

import re
from typing import Any


_PLATFORM_KEYWORDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "taobao": ("淘宝", ("taobao",)),
    "tmall": ("天猫", ("tmall",)),
    "jd": ("京东", ("jd", "jingdong")),
    "douyin": ("抖音", ("douyin",)),
    "xhs": ("小红书", ("rednote", "xhs", "xiaohongshu")),
    "pdd": ("拼多多", ("pdd", "pinduoduo")),
    "1688": ("1688", ("1688",)),
    "amazon": ("亚马逊", ("amazon", "amzn")),
    "shopee": ("Shopee", ("shopee",)),
    "xianyu": ("闲鱼", ("xianyu", "goofish")),
}


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")


def _tool_props(tool: Any) -> dict[str, Any]:
    schema = getattr(tool, "inputSchema", None)
    if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
        return schema["properties"]
    return {}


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
            if any(alias in tokens for alias in aliases):
                found.setdefault(label, code)
        props = _tool_props(tool)
        for key in ("platform", "marketplace", "site"):
            spec = props.get(key)
            if isinstance(spec, dict) and isinstance(spec.get("enum"), list):
                for val in spec["enum"]:
                    if isinstance(val, str) and val.strip():
                        low = val.strip().lower()
                        if low in label_by_code:
                            found.setdefault(label_by_code[low], low)
    return found


def _pick(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        val = row.get(key)
        if val not in (None, "", [], {}):
            return val
    return None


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


def normalize_search_item(raw: dict[str, Any], platform: str) -> dict[str, Any]:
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
    if price is not None:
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
