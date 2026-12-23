import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app.agents.chat_graph import ChatGraph
from app.agents.orchestrator_graph import OrchestratorGraph
from app.agents.mcp_tools import MAX_TOOL_RESULT, _serialize_tool_payload
from app.db.models import Base, DailyReport
from app.db.session import build_session_factory, ensure_database_schema


class _StubLLM:
    api_key = "test-key"

    def __init__(self, replies: list[dict]):
        self._replies = list(replies)

    async def complete(self, messages, **kwargs):
        return self._replies.pop(0)

    def generate(self, prompt, payload):
        return "stub"


class TestAgentUniversalMcp(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_agent_universal_mcp.db"
        self.database_url = f"sqlite:///{self.db_path.as_posix()}"
        self.sessions = build_session_factory(self.database_url)
        engine = self.sessions.kw["bind"]
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            ensure_database_schema(conn)

    def tearDown(self) -> None:
        self.sessions.kw["bind"].dispose()
        self._tmpdir.cleanup()

    def test_recent_business_review_routes_to_local_tools(self):
        model = _StubLLM([])
        orch = OrchestratorGraph(chat_graph=ChatGraph(self.sessions, model), sessions=self.sessions, llm=model)
        for question in ("帮我分析一下近三天的营业状态", "最近三天生意怎么样？", "过去 3 天经营情况如何"):
            with self.subTest(question=question):
                state = orch._new_state({"message": question})
                self.assertTrue(state["local_only"] and state["use_local_tools"])
        for question in ("最近三天竞品生意怎么样", "近三天的市场经营情况", "近三天的营业状态是什么意思"):
            with self.subTest(question=question):
                self.assertFalse(orch._new_state({"message": question})["local_only"])

    def test_generic_compaction_preserves_all_ten_heavy_items(self):
        """多条超长记录（每条自带几千字 skus/attributes）先通用瘦身，10 条商品全部完整保留，不再被砍成 1 条。"""
        heavy_items = [
            {
                "product_id": str(10000 + i),
                "title": f"品牌{i} 香氛洗衣液 3kg 家庭装",
                "price": f"{29 + i}.90",
                "sales": 10000 * (i + 1),
                "sales_signal": "10万+",
                "shop_name": f"品牌{i}官方旗舰店",
                "skus": [{"skuId": f"s{i}_{j}", "props": "超长规格描述" * 25} for j in range(15)],
                "attributes": [{"name": f"属性{j}", "value": "超长属性值" * 20} for j in range(15)],
            }
            for i in range(10)
        ]
        raw_payload = {"state": "finished", "results": heavy_items}
        self.assertGreater(len(json.dumps(raw_payload, ensure_ascii=False)), MAX_TOOL_RESULT * 4)

        serialized = _serialize_tool_payload(raw_payload, MAX_TOOL_RESULT)
        self.assertLessEqual(len(serialized), MAX_TOOL_RESULT)
        parsed = json.loads(serialized)
        self.assertEqual(len(parsed["results"]), 10)
        self.assertEqual(parsed["results"][9]["title"], "品牌9 香氛洗衣液 3kg 家庭装")
        self.assertEqual(parsed["results"][9]["sales_signal"], "10万+")

    def test_external_market_question_does_not_inject_unrelated_local_daily_report(self):
        """问「各个平台哪种手机卖的好」时应标记为 external，不把无关的本地加湿器/风扇日报塞进 sources 误导模型。"""
        with self.sessions.begin() as db:
            db.add(
                DailyReport(
                    day=date(2026, 12, 7),
                    data={
                        "summary": {"units": 293, "sales": 36307.0},
                        "alerts": [{"sku": "无雾静音加湿器", "reason": "库存不足"}],
                        "metrics": [{"sku": "无雾静音加湿器", "units": 85}],
                    },
                )
            )

        graph = ChatGraph(self.sessions, _StubLLM([]))
        orch = OrchestratorGraph(chat_graph=graph, sessions=self.sessions, llm=_StubLLM([]))

        ext_state = orch._new_state({"message": "你帮我看一下各个平台哪种手机卖的好"})
        self.assertEqual(ext_state["data_source"], "external")
        self.assertFalse(ext_state["local_only"])
        gathered_ext = graph.gather(ext_state)
        self.assertEqual(gathered_ext["sources"], [])

        # 而真正问本店经营情况时，仍正常加载本地运营日报
        local_state = orch._new_state({"message": "帮我看一下本店最近的经营日报和库存预警"})
        self.assertTrue(local_state["use_local_tools"])
        gathered_local = graph.gather(local_state)
        self.assertTrue(any("日报" in str(s.get("ref", "")) for s in gathered_local["sources"]))
