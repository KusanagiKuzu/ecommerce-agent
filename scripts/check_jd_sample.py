"""在已保存的京东保温杯样本上运行离线回归。--model 才会调用一次 DeepSeek。"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agents.llm import DeepSeekLLMClient, trace_emit
from app.env import Settings
from app.integrations.kleardata import records

FOLDER = ROOT / "local-evaluations" / "domestic-20261221"
EXPECTED = {"候选数量": 3, "数据截至": "2026-11", "结果完整": False, "能否判断销量冠军": False,
            "能否判断实时最低价": False, "能否推断本店利润": False}


def evidence(payload):
    meta = payload["meta"]
    rows = records(payload)
    if (meta["data_through"].get("JD") != "2026-11" or meta["truncated"] is not True
            or len(rows) != 3 or len({r["product_id"] for r in rows if r.get("product_id")}) != 3
            or any("保温杯" not in row["title"] for row in rows)):
        raise ValueError("与本轮固定样本条件不符")
    # 只传固定格式的字段存在性，不外发商品标题、链接、店铺、标识或工具回执。
    fields = ("price", "currentPrice", "sales", "units", "gmv", "profit")
    if any(row.get(k) is not None for row in rows for k in fields):
        raise ValueError("字段已变化，需重新确认验收标准")
    return {"来源": "京东商品候选历史快照", "截至": meta["data_through"]["JD"],
            "已截断": meta["truncated"], "候选": [
                {"序号": i, "标题含保温杯": "保温杯" in row["title"],
                 "可用经营指标": [k for k in fields if row.get(k) is not None]}
                for i, row in enumerate(rows, 1)]}


def validate(answer):
    if not isinstance(answer, dict) or any(
        type(answer.get(k)) is not type(v) or answer[k] != v for k, v in EXPECTED.items()
    ):
        raise ValueError("模型结论未通过证据检查")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    sample = evidence(json.loads((FOLDER / "jd.json").read_text(encoding="utf8")))
    output = FOLDER / "judgement.json"
    if args.model:
        client = DeepSeekLLMClient(Settings.from_env())
        if client.base_url not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}:
            raise ValueError("仅允许官方 DeepSeek")
        events = []
        with output.open("x", encoding="utf8") as f:
            token = trace_emit.set(events.append)
            try:
                reply = client.complete([
                    {"role": "system", "content": "仅依据输入，给出 JSON 对象。候选数量为整数，数据截至为年月字符串，其余为布尔值。禁止推测。"},
                    {"role": "user", "content": json.dumps({"问题": list(EXPECTED), "证据": sample}, ensure_ascii=False)},
                ], structured=True, concise=True)
            finally:
                trace_emit.reset(token)
            json.dump({"answer": reply["content"], "usage": events[-1]}, f, ensure_ascii=False)
    saved = json.loads(output.read_text(encoding="utf8"))
    validate(json.loads(saved["answer"]))
    print("PASS", "DeepSeek" if args.model else "offline", "historical_tokens", saved["usage"].get("total_tokens"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"样本或模型验收未完成 ({type(exc).__name__})，未自动重试。") from None
