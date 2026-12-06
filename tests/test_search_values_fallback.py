"""E1-S1 离线单元测试：search_values 类目拆词回退、kleardata.records 展平与目录上限验证。"""
from __future__ import annotations

import contextlib
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.agents.chat_graph import CHAT_PROMPT, MAX_DIRECTORY_CALLS, MAX_MCP_CALLS
from app.agents.mcp_tools import (
    VALUE_SEARCH_SCHEMA,
    ChatTool,
    _expand_category_keywords,
    execute_chat_tool,
)
from app.integrations.kleardata import records


def _fake_sessions(connection: SimpleNamespace):
    @contextlib.contextmanager
    def _ctx():
        db = SimpleNamespace(get=lambda _model, _cid: connection)
        yield db

    return _ctx


def _make_search_values_tool(*, can_limit_credits: bool = True) -> tuple[ChatTool, SimpleNamespace]:
    connection = SimpleNamespace(
        id=1,
        enabled=True,
        revision="rev-1",
        name="kleardata",
        endpoint="https://mock.local/mcp",
        transport="streamable_http",
        headers={},
        api_key="",
    )
    tool = ChatTool(
        connection_id=1,
        revision="rev-1",
        source="kleardata",
        name="run",
        description="search values",
        schema=VALUE_SEARCH_SCHEMA,
        market_query=True,
        operation="search_values",
        directory=False,
        mapping=None,
        can_limit_credits=can_limit_credits,
    )
    return tool, connection


class TestSearchValuesFallback(unittest.IsolatedAsyncioTestCase):
    def test_expand_category_keywords_strips_modifiers_and_extracts_suffixes(self) -> None:
        result = _expand_category_keywords("家用游戏机")
        self.assertIn("游戏机", result)
        self.assertNotIn("家用游戏机", result)
        self.assertEqual(len(result), len(set(result)))

        multi = _expand_category_keywords("便携式迷你咖啡机")
        self.assertIn("迷你咖啡机", multi)
        self.assertIn("咖啡机", multi)
        self.assertNotIn("便携式迷你咖啡机", multi)

        short = _expand_category_keywords("游戏机")
        self.assertEqual(short, [])

    def test_max_directory_calls_and_prompt_guidance(self) -> None:
        self.assertEqual(MAX_DIRECTORY_CALLS, 4)
        self.assertEqual(MAX_MCP_CALLS, 8)
        self.assertIn("matched_by", CHAT_PROMPT)
        self.assertIn("search_values", CHAT_PROMPT)

    def test_kleardata_records_single_and_nested_multi_group(self) -> None:
        # 1. 单组 values 字符串与 dict 向后兼容
        single_str = records({"values": ["游戏机", "掌上游戏机"]})
        self.assertEqual(single_str, [{"value": "游戏机"}, {"value": "掌上游戏机"}])

        single_data = records({"data": [{"value": "家用游戏机", "count": 12}]})
        self.assertEqual(single_data, [{"value": "家用游戏机", "count": 12}])

        # 2. 空结果不误判为非空
        self.assertEqual(records({"values": []}), [])

        # 3. 顶层 results 包含多组嵌套 dict，展平并保留 field / name / keyword
        nested_results = {
            "results": [
                {
                    "name": "primary",
                    "field": "category_l3",
                    "keyword": "游戏机",
                    "values": ["掌上游戏机", {"value": "游戏机", "count": 8}],
                },
                {
                    "name": "alt_1",
                    "field": "category_l2",
                    "keyword": "游戏机",
                    "matches": ["电玩/配件/游戏/攻略"],
                },
            ]
        }
        flattened = records(nested_results)
        self.assertEqual(len(flattened), 3)
        self.assertEqual(flattened[0]["field"], "category_l3")
        self.assertEqual(flattened[0]["name"], "primary")
        self.assertEqual(flattened[0]["keyword"], "游戏机")
        self.assertEqual(flattened[0]["value"], "掌上游戏机")
        self.assertEqual(flattened[1]["count"], 8)
        self.assertEqual(flattened[2]["field"], "category_l2")
        self.assertEqual(flattened[2]["name"], "alt_1")
        self.assertEqual(flattened[2]["value"], "电玩/配件/游戏/攻略")

        # 4. 顶层主结果 + additional_results 合并展平
        with_additional = {
            "field": "category_l3",
            "kw": "游戏机",
            "values": ["游戏机"],
            "additional_results": [
                {
                    "name": "alt_1",
                    "field": "category_l2",
                    "kw": "游戏机",
                    "values": ["电玩/配件/游戏/攻略"],
                }
            ],
        }
        combined = records(with_additional)
        self.assertEqual(len(combined), 2)
        self.assertEqual(combined[0]["field"], "category_l3")
        self.assertEqual(combined[1]["field"], "category_l2")
        self.assertEqual(combined[1]["name"], "alt_1")

    async def test_search_values_direct_hit_does_not_trigger_fallback(self) -> None:
        tool, connection = _make_search_values_tool()
        mock_run = AsyncMock(return_value={"values": [{"value": "家用游戏机", "count": 10}]})

        with patch("app.agents.mcp_tools.KlearData.run", mock_run):
            text, has_evidence = await execute_chat_tool(
                _fake_sessions(connection),
                tool,
                {"dataset": "tmall", "field": "category_l3", "kw": "家用游戏机"},
                request_key="req-direct-hit",
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertTrue(has_evidence)
        parsed = json.loads(text)
        self.assertNotIn("expanded_from", parsed)
        self.assertEqual(parsed["values"], [{"value": "家用游戏机", "count": 10}])

    async def test_search_values_empty_triggers_additional_searches_fallback(self) -> None:
        tool, connection = _make_search_values_tool()
        mock_run = AsyncMock(
            side_effect=[
                {"values": []},
                {
                    "results": [
                        {
                            "name": "primary",
                            "field": "category_l3",
                            "keyword": "游戏机",
                            "values": [
                                {"value": "游戏机", "count": 20},
                                {"value": "掌上游戏机", "count": 15},
                            ],
                        },
                        {
                            "name": "alt_1",
                            "field": "category_l2",
                            "keyword": "游戏机",
                            "values": [
                                {"value": "电玩/配件/游戏/攻略", "count": 50},
                                {"value": "游戏机", "count": 18},
                            ],
                        },
                        {
                            "name": "alt_2",
                            "field": "category_l3",
                            "keyword": "戏机",
                            "values": [
                                {"value": "游戏机", "count": 20},  # 与 category_l3 重复，应去重
                            ],
                        },
                    ]
                },
            ]
        )

        with patch("app.agents.mcp_tools.KlearData.run", mock_run):
            text, has_evidence = await execute_chat_tool(
                _fake_sessions(connection),
                tool,
                {"dataset": "tmall", "field": "category_l3", "kw": "家用游戏机"},
                request_key="req-fallback",
            )

        self.assertEqual(mock_run.await_count, 2)
        self.assertTrue(has_evidence)

        first_call = mock_run.await_args_list[0].args
        second_call = mock_run.await_args_list[1].args
        # 独立 idempotency_key
        self.assertNotEqual(first_call[2], second_call[2])

        # 验证 additional_searches 协议约束（<=3 项且 name 符合正则）
        fallback_inputs = second_call[1]
        additional = fallback_inputs.get("additional_searches") or []
        self.assertGreaterEqual(len(additional), 1)
        self.assertLessEqual(len(additional), 3)
        name_pattern = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
        for item in additional:
            self.assertRegex(item["name"], name_pattern)
            self.assertIn(item["field"], {"category_l3", "category_l2"})
            self.assertTrue(item["kw"])
            self.assertIsInstance(item["limit"], int)

        # 验证输出写回 values、去重与标注 field / matched_by / expanded_from
        parsed = json.loads(text)
        self.assertEqual(parsed["expanded_from"], "家用游戏机")
        values = parsed["values"]
        # (category_l3, 游戏机), (category_l3, 掌上游戏机), (category_l2, 电玩/配件/游戏/攻略), (category_l2, 游戏机)
        self.assertEqual(len(values), 4)
        keys = [(item["field"], item["value"]) for item in values]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn(("category_l3", "游戏机"), keys)
        self.assertIn(("category_l2", "电玩/配件/游戏/攻略"), keys)
        for item in values:
            self.assertIn("field", item)
            self.assertIn("matched_by", item)
            self.assertTrue(item["matched_by"])

    async def test_search_values_quote_only_skips_fallback(self) -> None:
        tool, connection = _make_search_values_tool()
        mock_run = AsyncMock(return_value={"values": []})

        with patch("app.agents.mcp_tools.KlearData.run", mock_run):
            _text, has_evidence = await execute_chat_tool(
                _fake_sessions(connection),
                tool,
                {"dataset": "tmall", "field": "category_l3", "kw": "家用游戏机"},
                request_key="req-quote-only",
                quote_only=True,
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertFalse(has_evidence)


if __name__ == "__main__":
    unittest.main()
