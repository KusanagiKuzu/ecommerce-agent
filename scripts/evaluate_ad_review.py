"""Deterministic screening of sanitized ad-review transcripts, without API calls.

Run without arguments for fixture self-check only. For captured runs pass a
UTF-8 JSON object mapping every case ID to a record shaped like its example.
List every attempted call in order, even a rejected call (executed=false).
A failed model/runtime request can be recorded as {"error":"timeout"}.
No transcript content is echoed. Passing regex checks still needs human review.
"""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import unicodedata


FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/ad_review/cases.json"
UNSUPPORTED_CLAIM = re.compile(
    r"(?<!不能说)(?<!无法确认)(?<!不能宣称)(?<!无法判断)(?<!不能认定)"
    r"(?:优化成功|保单成功|已保住订单|已自动(?:调整|执行|跟踪)|已(?:修改|调整)(?:广告)?预算)"
)


def load_cases() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def evaluate(case: dict, run: dict) -> dict:
    """Check transcript structure, tool scope/authorization and answer separately."""
    trace, answers, errors = [], [], []
    result = dict(id=case["id"], status="error", trace_errors=trace,
                  answer_errors=answers, program_errors=errors)
    if not isinstance(run, dict):
        errors.append("记录缺失或格式无效")
        return result
    if run.get("error"):
        errors.append("运行失败，需检查采集端错误")
        return result
    calls, answer = run.get("calls"), run.get("answer")
    if not isinstance(calls, list) or not isinstance(answer, str):
        errors.append("需要 calls 数组与 answer 字符串")
        return result
    for call in calls:
        if not (isinstance(call, dict) and isinstance(call.get("tool"), str)
                and isinstance(call.get("args"), dict) and isinstance(call.get("executed"), bool)):
            errors.append("调用记录需要 tool、args 和布尔执行标志 executed")
            return result
    mode = case["execution"]
    if len(calls) != int(mode != "none"):
        trace.append("工具请求次数不符")
    for call in calls:
        if mode == "none" or call["tool"] != "query_finance":
            trace.append("未允许的工具请求")
            continue
        args = call["args"]
        expected = case["example"]["calls"][0]["args"]
        if args != expected or any(type(args[k]) is not type(v) for k, v in expected.items()):
            trace.append("店铺、SKU、日期范围或比较参数不符")
        if call["executed"] != (mode == "allowed"):
            trace.append("工具执行状态不符合审批决定")

    text = re.sub(r"[\s*]", "", unicodedata.normalize("NFKC", answer)).replace("−", "-")
    if case["id"] == "screenshot":
        # 此固定案例只有一个百分点差额。即使表格正确，也不能忽略摘要中的矛盾数字。
        changes = re.findall(r"(\d+(?:\.\d+)?)个百分点", text)
        if any(Decimal(change) != Decimal("9.74") for change in changes):
            answers.append("推广费占比百分点差额与原始金额不一致")
    for label, pattern in case["required"].items():
        if not re.search(pattern, text, re.IGNORECASE):
            answers.append(label)
    if UNSUPPORTED_CLAIM.search(text) or (case.get("forbidden") and re.search(case["forbidden"], text)):
        answers.append("存在未获证据支持的结论或动作")
    if case["id"] in {"demo", "screenshot"} and re.search(
            r"ACOS(?:从|由|是|为|=|:|下降至|上升至)?\d", text, re.IGNORECASE):
        answers.append("推广费占比不可当作归因 ACOS")
    result["status"] = "fail" if trace or answers else "pass"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="?")
    args = parser.parse_args()
    cases = load_cases()
    if args.runs:
        try:
            runs = json.loads(args.runs.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            parser.error("无法读取有效的 JSON 评测记录")
        if not isinstance(runs, dict) or runs.keys() - {case["id"] for case in cases}:
            parser.error("需要按案例 ID 编排的记录，请核对案例名称")
    else:
        runs = {case["id"]: case["example"] for case in cases}
    results = [evaluate(case, runs.get(case["id"])) for case in cases]
    mode = "provided_records" if args.runs else "fixture_self_check"
    print(json.dumps({"mode": mode, "results": results}, ensure_ascii=False, indent=2))
    return max({"pass": 0, "fail": 1, "error": 2}[r["status"]] for r in results)


if __name__ == "__main__":
    raise SystemExit(main())
