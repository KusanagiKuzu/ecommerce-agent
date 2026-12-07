from collections.abc import Mapping
from datetime import date
import hashlib
import json
import os
import re
from typing import Any
from app.db.models import McpConnection
from app.integrations.mcp_client import McpClient, McpError, listed_tools, market_connection, tool_object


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


async def _call(session, tool, arguments):
    raw = await session.call_tool(tool, arguments)
    payload = tool_object(raw)
    if payload is not None and (not raw.isError or "error" in payload or approval_requested(payload)):
        return payload
    if raw.isError:
        raise ProviderError(f"市场数据 MCP 拒绝了 {tool} 调用，请检查服务权限和参数")
    raise ProviderError("市场数据 MCP 返回了无法识别的数据")


class KlearData:
    def __init__(self, connection):
        self.client = McpClient(connection)
        self.client.headers.setdefault("Accept-Language", "zh-CN")
        self.reference = {"id": connection.id, "revision": connection.revision}

    async def supports_detail_requests(self):
        async with self.client.session(25) as session:
            return supports_market_tools(await listed_tools(session))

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
        async with self.client.session() as session:
            return await _call(session, "run", payload)

    async def task_status(self, task_ref):
        async with self.client.session() as session:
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
        args = {"task_ref": ref, "task_query": TASK_QUERY}
        async with self.client.session() as session:
            state = await _call(session, "task", {**args, "view": "status"})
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
            for _ in range(80):
                query = {**args, "view": "results"}
                if cursor:
                    query["result_ref"] = cursor
                page = await _call(session, "task", query)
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


def approval_requested(payload: dict) -> bool:
    error = _object_at(payload, "error")
    control = _object_at(payload, "control") or _object_at(error, "control")
    return payload.get("state") == "awaiting_approval" or any(
        node.get("code") == "max_credits_required" or "approval" in str(node.get("code", ""))
        or node.get("kind") in {"approval_required", "approval_stale"}
        or node.get("approval_required") for node in (payload, error, control)
    )


def approval_digest(payload: dict | None) -> str | None:
    if not payload or not approval_requested(payload):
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
        if not digest or hashlib.sha256(raw.encode()).hexdigest() != digest:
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
