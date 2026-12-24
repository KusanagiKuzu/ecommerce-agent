"""单件京东详情报价校验。仅构造参数，不联网，不替用户审批。"""
from datetime import datetime
from app.integrations.kleardata import (
    DETAIL_OPERATIONS, MCP_QUERY_CREDIT_LIMIT, TASK_QUERY, approval_digest,
    approval_upper_bound, credit_limit_for,
)


def detail_request(original, quote, *, item_id, approved_digest, approved_limit, now: datetime):
    """仅接受与人工批准摘要、单一商品、费用上限和有效期均吻合的报价。"""
    key = original.get("idempotency_key")
    control = quote.get("control") or {}
    plan = quote.get("plan") or {}
    scope = plan.get("resolved_scope") or {}
    amount = approval_upper_bound(quote)
    if (not key or key != control.get("idempotency_key")
            or quote.get("state") != "awaiting_approval"
            or not approved_digest or approval_digest(quote) != approved_digest
            or plan.get("plan_digest") != approved_digest
            or control.get("plan_digest") != approved_digest
            or quote.get("plan_version") != plan.get("plan_version")
            or scope.get("platform") != "jd" or scope.get("pages") != 1
            or scope.get("max_items") != 1 or scope.get("detail_item_limit") != 1
            or not scope.get("include_details") or scope.get("include_replies")
            or type(approved_limit) is not int or type(amount) is not int
            or not 0 < amount <= min(approved_limit, MCP_QUERY_CREDIT_LIMIT, credit_limit_for("detail"))
            or amount != control.get("max_credits") or amount != plan.get("upper_bound_credits")
            or not isinstance(item_id, str) or not item_id.isdecimal()
            or original != dict(operation=DETAIL_OPERATIONS["jd"], input={"item_id": item_id},
                                idempotency_key=key, max_credits=0, wait_seconds=12, task_query=TASK_QUERY)):
        raise ValueError("报价范围、费用或审批凭据不符")
    if now >= datetime.fromisoformat(plan["expires_at"]):
        raise ValueError("报价过期，需要重新核对")
    billing = quote.get("billing") or {}
    if any(billing.get(k) != 0 for k in ("authorized_credits", "reserved_credits", "settled_credits")):
        raise ValueError("报价已有计费活动，先查原任务")
    return dict(original, max_credits=amount, approved_plan_digest=approved_digest)

def stale_receipt(quote, result):
    """只输出可核实的版本与执行事实。不转发任务标识、原始商品或供应商指令。"""
    from app.integrations.kleardata import stale_quote

    old = quote.get("plan") or {}
    new = result.get("plan") or {}
    progress = result.get("progress") or {}
    billing = result.get("billing") or {}
    if (not stale_quote(result) or result.get("state") != "awaiting_approval"
            or not quote.get("task_ref") or quote["task_ref"] != result.get("task_ref")
            or not old.get("plan_digest") or not new.get("plan_digest")
            or new["plan_digest"] == old["plan_digest"]
            or not old.get("resolved_scope") or old["resolved_scope"] != new.get("resolved_scope")
            or old["resolved_scope"].get("platform") != "jd"
            or old["resolved_scope"].get("max_items") != 1
            or quote.get("plan_version") != old.get("plan_version")
            or result.get("plan_version") != new.get("plan_version")
            or type(quote.get("plan_version")) is not int or type(result.get("plan_version")) is not int
            or quote["plan_version"] >= result["plan_version"]
            or progress.get("total_steps") != 1 or progress.get("not_started") != 1
            or any(progress.get(k) for k in ("succeeded", "result_items", "running"))
            or any(result.get(k) for k in ("results", "result_pages", "data"))
            or any(type(billing.get(k)) is not int or billing[k] != 0
                   for k in ("authorized_credits", "reserved_credits", "settled_credits"))):
        raise ValueError("原始任务与失效回执不符，不能断言未执行")
    return {"来源": "京东单件详情查询回执", "原版本": quote["plan_version"],
            "新版本": result["plan_version"], "状态": "报价版本变更，原授权已失效",
            "已执行步骤": 0, "已扣": 0, "预留": 0, "商品详情": "未取得",
            "价格与促销": "未知", "可证明降价": False}
