"""本机只读诊断。不连接 MCP，不显示任务标识、凭据或原商品数据。"""
import json
from datetime import datetime

from jsonschema import validate

from jd_site import HOME
from app.integrations.kleardata import DETAIL_OPERATIONS, approval_digest, records, terminal_detail_error
from app.services.competitors import product_identity
from app.services.jd_detail import detail_request, stale_receipt


def load(name):
    return json.loads((HOME / name).read_text(encoding="utf8"))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    contract = load("jd-contract-only.json")
    check(contract["operation_id"] == DETAIL_OPERATIONS["jd"], "契约不匹配")
    products = records(load("cups500.json"))
    for name, color in (("white500-request.json", "白色"), ("navy500.sent", "藏蓝色")):
        args = load(name)
        check(args["operation"] == contract["operation_id"], "请求操作与契约不一致")
        validate(instance=args["input"], schema=contract["input_schema"])
        pid = args["input"]["item_id"]
        matches = [p for p in products if p["product_id"] == pid and color in p["title"]]
        check(len(matches) == 1 and product_identity(matches[0]["product_url"]) == ("jd", pid),
              "候选或商品链接不匹配")
        print(color, "PASS 输入契约、商品 ID 和链接一致")
    quote = load("white500-quote.json")
    result = load("white500-result.json")
    # 仅复核报价产生时的参数，不表示报价现在有效。
    detail_request(load("white500-request.json"), quote,
                   item_id=load("white500-request.json")["input"]["item_id"],
                   approved_digest=approval_digest(quote), approved_limit=96,
                   now=datetime.fromisoformat(quote["created_at"]))
    stale_receipt(quote, result)
    check(quote["control"]["idempotency_key"] == result["control"]["idempotency_key"],
          "幂等键不同")
    changes = {k for k in quote["plan"].keys() | result["plan"].keys()
               if quote["plan"].get(k) != result["plan"].get(k)}
    check(changes == {"plan_version", "plan_digest", "expires_at"}, "报价变化需复核")
    print("白款报价更新，未启动。范围、费用和幂等键一致。")
    result = load("navy500-result.json")
    check(terminal_detail_error(result) and result["completion"]["kind"] == "failed"
          and result["progress"].get("result_items") == 0 and len(result["steps"]) == 1
          and result["steps"][0].get("reason_code") == "collection_failed"
          and result["billing"]["reserved_credits"] == result["billing"]["settled_credits"] == 0,
          "藏蓝款回执需复核")
    print("藏蓝款执行失败，collection_failed，零结果、零预留、零结算。未确认上游根因。")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"本机回执或契约校验失败（{type(exc).__name__}），停止且不联网。") from None
