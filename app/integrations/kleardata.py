import hashlib
import json
import os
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
    "tmall": "commerce.taobao.product.detail.v3",
    "taobao": "commerce.taobao.product.detail.v3",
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
            for _ in range(30):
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
            continue
        try:
            value = json.loads(raw)
            if isinstance(value, dict):
                yield value
        except ValueError:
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
