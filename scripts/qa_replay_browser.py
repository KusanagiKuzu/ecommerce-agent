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


if __name__ == "__main__":
    run_browser("replay_browser.js", capture())
    print("PASS Chrome: automatic history reload 5%, 5%, 10%, only middle marked replay")
