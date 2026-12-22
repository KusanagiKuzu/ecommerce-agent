"""Exercise automatic history reload using isolated FastAPI responses and a fresh Chrome profile."""
import json
import os

os.environ.update(DATABASE_URL="sqlite:///:memory:", REDIS_URL=" ", RAG_EMBEDDING_MODEL=" ",
                  HF_HUB_OFFLINE="1", DEEPSEEK_API_KEY=" ", SCHEDULER_ENABLED="false")
from qa_skills_browser import run_browser
from tests.test_plan_chat import PlanChatTest, StoreDaily, select


def capture():
    case = PlanChatTest()
    try:
        case.setUp()
        case.finance_fixture()
        cid = None
        turns = []
        for prompt in ("重查 A店 JKT01 2026-12-08 的推广费", "回看上次经营数据", "再查一下"):
            if len(turns) == 1:
                with case.app.state.sessions.begin() as db:
                    db.scalar(select(StoreDaily).filter_by(sku="JKT01")).ad_spend = 20
            response = case.client.post("/chat", headers={"Accept": "text/event-stream"},
                                        json={"message": prompt, "conversation_id": cid}).raise_for_status()
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            cid = next(e["conversation_id"] for e in events if e["type"] == "result")
            rows = case.client.get("/chat/history", params={"conversation_id": cid}).raise_for_status().json()
            turns.append(dict(prompt=prompt, stream=response.text, cid=cid, rows=rows))
        case.model.complete.assert_not_called()
        return turns
    finally:
        case.doCleanups()


def extension(case):
    from tests.test_plan_chat import run_once

    case.completed_chat()
    turns = [
        dict(prompt="查看广告调查 #1", expected=["复查已完成"]),
        dict(prompt="帮我再看七天", expected=["至7天", "至8天", "尚未提交"]),
        dict(prompt="新增七天", expected=["第 2 轮", "观察 8 天", "尚未批准执行"]),
        dict(prompt="新增七天", expected=["未重复提交"]),
    ]
    pending = iter(turns)

    def chat(path, body):
        if body is None:
            return case.client.get(path)
        prompt = next(pending)["prompt"]
        case.assertEqual(body["message"], prompt)
        return case.client.post(path, json={"message": prompt, "conversation_id": body.get("conversation_id")},
                                headers={"Accept": "text/event-stream"})

    run_browser("extension_browser.js", turns, chat=chat)
    plan = case.client.get("/api/investigations/1/plan").raise_for_status().json()
    case.assertEqual((plan["status"], plan["round"], plan["days"]), ("waiting_approval", 2, 8))
    case.assertFalse(run_once(case.app.state.sessions))
    case.model.complete.assert_called_once()
    print("PASS Chrome: clarify, extend once, no execution before approval")


if __name__ == "__main__":
    run_browser("replay_browser.js", capture())
    print("PASS Chrome: automatic history reload 5%, 5%, 10%, only middle marked replay")
    case = PlanChatTest()
    try:
        case.setUp()
        extension(case)
    finally:
        case.doCleanups()
