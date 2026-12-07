"""E1-S2 离线单元测试：以品定类（Product-to-Category）反推兜底与 CategoryAlias 同义词映射。"""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, text

from app.agents.chat_graph import CHAT_PROMPT, ChatGraph
from app.agents.mcp_tools import VALUE_SEARCH_SCHEMA, ChatTool, execute_chat_tool
from app.agents.tools import LOCAL_TOOLS, ChatTools
from app.db.models import Base, CategoryAlias, McpConnection
from app.db.session import build_session_factory, ensure_sqlite_dev_schema


def _seed_connection(sessions) -> tuple[ChatTool, McpConnection]:
    with sessions() as db:
        conn = McpConnection(
            name="kleardata",
            endpoint="https://mock.local/mcp",
            transport="streamable_http",
            headers={},
            api_key="",
            enabled=True,
            revision="rev-1",
            priority=1,
            capabilities={},
        )
        db.add(conn)
        db.commit()
        db.refresh(conn)
        tool = ChatTool(
            connection_id=conn.id,
            revision=conn.revision,
            source=conn.name,
            name="run",
            description="search values",
            schema=VALUE_SEARCH_SCHEMA,
            market_query=True,
            operation="search_values",
            directory=False,
            mapping=None,
            can_limit_credits=True,
        )
        return tool, conn


class TestCategoryAliasFallback(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        Base.metadata.create_all(engine)
        ensure_sqlite_dev_schema(engine)

    async def test_product_to_category_fallback_extracts_frequent_categories(self) -> None:
        tool, _conn = _seed_connection(self.sessions)
        mock_run = AsyncMock(
            side_effect=[
                # 1. 初次 search_values 未命中
                {"values": []},
                # 2. additional_searches 拆词回退仍未命中
                {"values": [], "additional_results": []},
                # 3. 自动触发 search_products 返回嵌套商品列表
                {
                    "data": {
                        "products": [
                            {
                                "item": {
                                    "title": "索尼 PS5 Slim 光驱版主机",
                                    "category_l3": "游戏机",
                                }
                            },
                            {
                                "product": {
                                    "product_title": "微软 Xbox Series X 国行主机",
                                    "category_l3": "游戏机",
                                }
                            },
                            {
                                "title": "任天堂 Switch OLED 掌机",
                                "category_l3": "掌上游戏机",
                            },
                            {
                                "source_data": {
                                    "title": "复古街机摇杆家用游戏主机",
                                    "category_l2": "电玩/配件/游戏/攻略",
                                }
                            },
                        ]
                    }
                },
            ]
        )

        with patch("app.agents.mcp_tools.KlearData.run", mock_run):
            result_text, has_evidence = await execute_chat_tool(
                self.sessions,
                tool,
                {"dataset": "tmall", "field": "category_l3", "kw": "家用游戏机"},
                request_key="req-p2c-direct",
            )

        self.assertEqual(mock_run.await_count, 3)
        self.assertEqual(mock_run.await_args_list[2].args[0], "search_products")
        self.assertEqual(
            mock_run.await_args_list[2].args[1],
            {"dataset": "tmall", "query": "家用游戏机", "limit": 10},
        )
        self.assertTrue(has_evidence)

        parsed = json.loads(result_text)
        self.assertTrue(parsed["product_inferred"])
        self.assertTrue(parsed["confirmation_required"])
        self.assertIn("confirm_category_alias", parsed["confirmation_prompt"])
        values = parsed["values"]
        self.assertEqual(len(values), 3)
        # 按频次降序排列：游戏机(2) > 掌上游戏机(1, l3) > 电玩/配件/游戏/攻略(1, l2)
        self.assertEqual(values[0]["field"], "category_l3")
        self.assertEqual(values[0]["value"], "游戏机")
        self.assertEqual(values[0]["count"], 2)
        self.assertEqual(values[0]["matched_by"], "product_to_category")
        self.assertEqual(
            values[0]["sample_titles"],
            ["索尼 PS5 Slim 光驱版主机", "微软 Xbox Series X 国行主机"],
        )
        self.assertEqual(values[1]["value"], "掌上游戏机")
        self.assertEqual(values[2]["field"], "category_l2")
        self.assertEqual(values[2]["value"], "电玩/配件/游戏/攻略")

    async def test_product_to_category_refreshes_finished_task_ref(self) -> None:
        tool, _conn = _seed_connection(self.sessions)
        mock_run = AsyncMock(
            side_effect=[
                {"values": []},
                {"values": []},
                {"task_ref": "task-prod-001", "state": "finished"},
            ]
        )
        mock_refresh = AsyncMock(
            return_value={
                "task_ref": "task-prod-001",
                "state": "finished",
                "result_pages": [
                    {
                        "items": [
                            {
                                "source_data": {
                                    "rows": [
                                        {
                                            "product_name": "桌面迷你冷风扇USB静音",
                                            "category_l3": "空调扇",
                                        },
                                        {
                                            "product_name": "宿舍便携水冷小风扇",
                                            "category_l3": "空调扇",
                                        },
                                    ]
                                }
                            }
                        ]
                    }
                ],
            }
        )

        with (
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
            patch("app.agents.mcp_tools.KlearData.refresh", mock_refresh),
        ):
            result_text, has_evidence = await execute_chat_tool(
                self.sessions,
                tool,
                {"dataset": "jd", "field": "category_l3", "kw": "小冷风"},
                request_key="req-p2c-refresh",
            )

        self.assertEqual(mock_run.await_count, 3)
        self.assertEqual(mock_refresh.await_count, 1)
        self.assertTrue(has_evidence)

        parsed = json.loads(result_text)
        self.assertTrue(parsed["product_inferred"])
        self.assertEqual(len(parsed["values"]), 1)
        self.assertEqual(parsed["values"][0]["field"], "category_l3")
        self.assertEqual(parsed["values"][0]["value"], "空调扇")
        self.assertEqual(parsed["values"][0]["count"], 2)
        self.assertEqual(parsed["values"][0]["matched_by"], "product_to_category")

    def test_confirm_category_alias_create_and_upsert_update(self) -> None:
        chat_tools = ChatTools(self.sessions)

        created = chat_tools.confirm_category_alias(
            platform="TMALL",
            user_term=" PS5主机 ",
            field="category_l3",
            canonical_value="游戏机",
        )
        self.assertEqual(created["status"], "confirmed")
        self.assertEqual(created["action"], "created")
        self.assertEqual(created["alias"]["platform"], "tmall")
        self.assertEqual(created["alias"]["user_term"], "ps5主机")
        self.assertEqual(created["alias"]["field"], "category_l3")
        self.assertEqual(created["alias"]["canonical_value"], "游戏机")
        self.assertTrue(created["alias"]["confirmed"])

        updated = chat_tools.confirm_category_alias(
            platform="tmall",
            user_term="ps5主机",
            field="category_l2",
            canonical_value="电玩/配件/游戏/攻略",
        )
        self.assertEqual(updated["status"], "confirmed")
        self.assertEqual(updated["action"], "updated")
        self.assertEqual(updated["alias"]["id"], created["alias"]["id"])
        self.assertEqual(updated["alias"]["field"], "category_l2")
        self.assertEqual(updated["alias"]["canonical_value"], "电玩/配件/游戏/攻略")

        with self.sessions() as db:
            rows = db.scalars(select(CategoryAlias)).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].canonical_value, "电玩/配件/游戏/攻略")

    async def test_second_query_hits_category_alias_with_zero_credits(self) -> None:
        tool, _conn = _seed_connection(self.sessions)
        ChatTools(self.sessions).confirm_category_alias(
            platform="tmall",
            user_term="家用游戏机",
            field="category_l3",
            canonical_value="游戏机",
        )
        mock_run = AsyncMock(side_effect=AssertionError("不应触发外部 MCP 调用"))

        with patch("app.agents.mcp_tools.KlearData.run", mock_run):
            result_text, has_evidence = await execute_chat_tool(
                self.sessions,
                tool,
                {"dataset": "tmall", "field": "category_l3", "kw": " 家用游戏机 "},
                request_key="req-alias-hit",
            )

        self.assertEqual(mock_run.await_count, 0)
        self.assertTrue(has_evidence)
        parsed = json.loads(result_text)
        self.assertTrue(parsed["alias_hit"])
        self.assertEqual(parsed["credits_used"], 0)
        self.assertEqual(parsed["field"], "category_l3")
        self.assertEqual(len(parsed["values"]), 1)
        self.assertEqual(parsed["values"][0]["value"], "游戏机")
        self.assertEqual(parsed["values"][0]["matched_by"], "category_alias")

    def test_ensure_sqlite_dev_schema_creates_missing_category_aliases_table(self) -> None:
        legacy_sessions = build_session_factory("sqlite:///:memory:")
        engine = legacy_sessions.kw["bind"]
        # 模拟旧库仅存在基础表而缺失 category_aliases
        with engine.begin() as conn:
            conn.execute(
                text("CREATE TABLE legacy_dummy (id INTEGER PRIMARY KEY, name VARCHAR(32))")
            )
        self.assertNotIn("category_aliases", sa_inspect(engine).get_table_names())

        ensure_sqlite_dev_schema(engine)

        inspector = sa_inspect(engine)
        self.assertIn("category_aliases", inspector.get_table_names())
        cols = {col["name"] for col in inspector.get_columns("category_aliases")}
        self.assertTrue(
            {
                "id",
                "platform",
                "user_term",
                "field",
                "canonical_value",
                "confirmed",
                "created_at",
                "updated_at",
            }.issubset(cols)
        )

        # 验证建表后可直接写入并读取
        saved = ChatTools(legacy_sessions).confirm_category_alias(
            platform="douyin",
            user_term="冲牙器",
            field="category_l3",
            canonical_value="电动冲牙器",
        )
        self.assertEqual(saved["action"], "created")

    async def test_chat_graph_registers_confirm_category_alias_when_use_local_tools_false(
        self,
    ) -> None:
        tool, _conn = _seed_connection(self.sessions)
        fake_llm = SimpleNamespace(complete=lambda *_a, **_kw: {"content": "ok"})
        graph = ChatGraph(self.sessions, fake_llm)

        mock_load = AsyncMock(return_value=({"mcp_1_search_values": tool}, []))
        with patch("app.agents.chat_graph.load_chat_tools", mock_load):
            prepared = await graph.prepare(
                {
                    "message": "帮我查天猫家用游戏机近1个月销量",
                    "history": [],
                    "sources": [],
                    "preferences": [],
                    "local_only": False,
                    "use_local_tools": False,
                    "data_source": "external",
                }
            )

        bindings = prepared["tool_bindings"]
        self.assertIn("mcp_1_search_values", bindings)
        self.assertIn("confirm_category_alias", bindings)
        for local_name in LOCAL_TOOLS:
            self.assertNotIn(local_name, bindings)
        self.assertIn("confirm_category_alias", CHAT_PROMPT)
        self.assertIn("product_to_category", CHAT_PROMPT)


if __name__ == "__main__":
    unittest.main()
