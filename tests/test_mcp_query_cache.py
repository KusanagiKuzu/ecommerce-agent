"""E3-S1 离线单元测试：KlearData 月度大盘本地快照缓存层（省积分）。"""
from __future__ import annotations

import asyncio
from datetime import date
import json
import unittest
from unittest.mock import AsyncMock, patch

from sqlalchemy import inspect, select, text

from app.agents.mcp_tools import (
    MONTHLY_SALES_SCHEMA,
    VALUE_SEARCH_SCHEMA,
    ChatTool,
    execute_chat_tool,
)
from app.db.models import Base, CategoryAlias, McpConnection, McpQueryCache
from app.db.session import build_session_factory, ensure_sqlite_dev_schema
from app.integrations.kleardata import (
    extract_data_through,
    is_closed_calendar_month,
    normalize_cache_params,
)


def _setup_memory_db():
    sessions = build_session_factory("sqlite:///:memory:")
    engine = sessions.kw["bind"]
    Base.metadata.create_all(engine)
    ensure_sqlite_dev_schema(engine)
    with sessions() as db:
        conn = McpConnection(
            name="kleardata",
            transport="streamable_http",
            endpoint="https://mock.local/mcp",
            enabled=True,
            revision="rev-1",
            headers={},
            api_key="",
        )
        db.add(conn)
        db.commit()
        db.refresh(conn)
        conn_id = conn.id
    return sessions, engine, conn_id


def _make_tool(conn_id: int, operation: str) -> ChatTool:
    schema = MONTHLY_SALES_SCHEMA if operation == "query_metrics" else VALUE_SEARCH_SCHEMA
    return ChatTool(
        connection_id=conn_id,
        revision="rev-1",
        source="kleardata",
        name="run",
        description=operation,
        schema=schema,
        market_query=True,
        operation=operation,
        directory=False,
        mapping=None,
        can_limit_credits=True,
    )


class TestMcpQueryCache(unittest.TestCase):
    def test_ensure_sqlite_dev_schema_creates_mcp_query_cache_table(self) -> None:
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]

        # 模拟旧库未建表时，ensure_sqlite_dev_schema 自动创建 mcp_query_cache
        ensure_sqlite_dev_schema(engine)
        inspector = inspect(engine)
        self.assertIn("mcp_query_cache", inspector.get_table_names())
        columns = {col["name"] for col in inspector.get_columns("mcp_query_cache")}
        self.assertTrue(
            {
                "id",
                "dataset",
                "operation",
                "normalized_params_hash",
                "data_through",
                "payload",
                "created_at",
                "updated_at",
            }.issubset(columns)
        )

        # 模拟旧表缺少部分列时幂等补齐
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE mcp_query_cache"))
            conn.execute(
                text(
                    "CREATE TABLE mcp_query_cache ("
                    "id INTEGER PRIMARY KEY, "
                    "dataset VARCHAR(64) NOT NULL, "
                    "normalized_params_hash VARCHAR(64) NOT NULL"
                    ")"
                )
            )
        ensure_sqlite_dev_schema(engine)
        migrated_cols = {
            col["name"] for col in inspect(engine).get_columns("mcp_query_cache")
        }
        self.assertTrue(
            {"operation", "data_through", "payload", "created_at", "updated_at"}.issubset(
                migrated_cols
            )
        )

    def test_normalize_cache_params_and_closed_month_helpers(self) -> None:
        ds1, hash1 = normalize_cache_params(
            "query_metrics",
            {
                "dataset": "TMALL",
                "metrics": ["gmv", "units"],
                "group_by": ["product_id", "title"],
                "filters": [
                    {"field": "category_l3", "op": "eq", "value": "咖啡机"},
                    {"field": "brand", "op": "in", "values": ["B", "A"]},
                ],
                "time": {"start": "2026-01", "end": "2026-03"},
                "dry_run": False,
                "max_credits": 100,
                "request_key": "req-1",
            },
        )
        ds2, hash2 = normalize_cache_params(
            "query_metrics",
            {
                "dataset": "tmall",
                "metrics": ["units", "gmv"],
                "group_by": ["title", "product_id"],
                "filters": [
                    {"field": "brand", "op": "in", "values": ["A", "B"]},
                    {"field": "category_l3", "op": "eq", "value": "咖啡机"},
                ],
                "time": {"end": "2026-03", "start": "2026-01"},
                "request_key": "req-2",
            },
        )
        self.assertEqual(ds1, "tmall")
        self.assertEqual(ds2, "tmall")
        self.assertEqual(hash1, hash2)

        self.assertEqual(
            extract_data_through({"data_through": "2026-03-31"}),
            "2026-03",
        )
        self.assertEqual(
            extract_data_through({"meta": {"data_through": "2026-02"}}),
            "2026-02",
        )
        self.assertEqual(
            extract_data_through(
                {"rows": [{"month": "2026-01"}, {"month": "2026-03"}]}
            ),
            "2026-03",
        )
        self.assertEqual(
            extract_data_through(None, {"time": {"start": "2026-01", "end": "2026-03"}}),
            "2026-03",
        )

        ref = date(2026, 4, 5)
        self.assertTrue(is_closed_calendar_month("2026-03", today=ref))
        self.assertTrue(is_closed_calendar_month("2026-03-31", today=ref))
        self.assertFalse(is_closed_calendar_month("2026-04", today=ref))
        self.assertFalse(is_closed_calendar_month("2026-05", today=ref))
        self.assertFalse(is_closed_calendar_month("2026-02-30", today=ref))
        self.assertFalse(is_closed_calendar_month(None, today=ref))

    def test_query_metrics_closed_month_hits_cache_with_equivalent_params(self) -> None:
        sessions, _, conn_id = _setup_memory_db()
        tool = _make_tool(conn_id, "query_metrics")
        mock_run = AsyncMock(
            return_value={
                "data_through": "2026-03",
                "credits_used": 12,
                "rows": [
                    {"month": "2026-02", "gmv": 100000, "units": 500},
                    {"month": "2026-03", "gmv": 120000, "units": 600},
                ],
            }
        )

        args_first = {
            "dataset": "tmall",
            "metrics": ["gmv", "units"],
            "time": {"start": "2026-02", "end": "2026-03"},
            "group_by": ["month"],
            "filters": [
                {"field": "category_l3", "op": "eq", "value": "咖啡机"},
                {"field": "brand", "op": "in", "values": ["品牌B", "品牌A"]},
            ],
        }
        args_second = {
            "dataset": "tmall",
            "metrics": ["units", "gmv"],
            "time": {"end": "2026-03", "start": "2026-02"},
            "group_by": ["month"],
            "filters": [
                {"field": "brand", "op": "in", "values": ["品牌A", "品牌B"]},
                {"field": "category_l3", "op": "eq", "value": "咖啡机"},
            ],
        }

        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text1, evidence1 = asyncio.run(
                execute_chat_tool(
                    sessions, tool, args_first, request_key="req-metrics-1"
                )
            )
            text2, evidence2 = asyncio.run(
                execute_chat_tool(
                    sessions, tool, args_second, request_key="req-metrics-2"
                )
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertTrue(evidence1)
        self.assertTrue(evidence2)

        parsed1 = json.loads(text1)
        parsed2 = json.loads(text2)
        self.assertNotIn("cache_hit", parsed1)
        self.assertTrue(parsed2["cache_hit"])
        self.assertEqual(parsed2["credits_used"], 0)
        self.assertEqual(parsed2["rows"], parsed1["rows"])

        with sessions() as db:
            rows = db.scalars(select(McpQueryCache)).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].dataset, "tmall")
            self.assertEqual(rows[0].operation, "query_metrics")
            self.assertEqual(rows[0].data_through, "2026-03")

    def test_search_values_caches_and_category_alias_keeps_priority(self) -> None:
        sessions, _, conn_id = _setup_memory_db()
        tool = _make_tool(conn_id, "search_values")
        mock_run = AsyncMock(
            return_value={
                "data_through": "2026-03",
                "credits_used": 2,
                "values": [{"value": "全自动咖啡机", "count": 42}],
            }
        )

        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text1, evidence1 = asyncio.run(
                execute_chat_tool(
                    sessions,
                    tool,
                    {"dataset": "tmall", "field": "category_l3", "kw": "咖啡机"},
                    request_key="req-sv-1",
                )
            )
            text2, evidence2 = asyncio.run(
                execute_chat_tool(
                    sessions,
                    tool,
                    {"dataset": "tmall", "field": "category_l3", "kw": "咖啡机"},
                    request_key="req-sv-2",
                )
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertTrue(evidence1)
        self.assertTrue(evidence2)
        parsed2 = json.loads(text2)
        self.assertTrue(parsed2["cache_hit"])
        self.assertEqual(parsed2["credits_used"], 0)
        self.assertEqual(parsed2["values"], [{"value": "全自动咖啡机", "count": 42}])

        # 写入已确认 CategoryAlias 后，应优先返回 alias_hit=True 而非 cache_hit
        with sessions() as db:
            db.add(
                CategoryAlias(
                    platform="tmall",
                    user_term="咖啡机",
                    field="category_l3",
                    canonical_value="意式半自动咖啡机",
                    confirmed=True,
                )
            )
            db.commit()

        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text3, evidence3 = asyncio.run(
                execute_chat_tool(
                    sessions,
                    tool,
                    {"dataset": "tmall", "field": "category_l3", "kw": "咖啡机"},
                    request_key="req-sv-3",
                )
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertTrue(evidence3)
        parsed3 = json.loads(text3)
        self.assertTrue(parsed3["alias_hit"])
        self.assertNotIn("cache_hit", parsed3)
        self.assertEqual(parsed3["credits_used"], 0)
        self.assertEqual(parsed3["values"][0]["value"], "意式半自动咖啡机")

    def test_open_month_not_cached_and_not_hit(self) -> None:
        sessions, _, conn_id = _setup_memory_db()
        tool = _make_tool(conn_id, "query_metrics")
        mock_run = AsyncMock(
            return_value={
                "data_through": "2026-04",
                "credits_used": 8,
                "rows": [{"month": "2026-04", "gmv": 50000}],
            }
        )
        args = {
            "dataset": "tmall",
            "metrics": ["gmv"],
            "time": {"start": "2026-04", "end": "2026-04"},
            "group_by": ["month"],
            "filters": [{"field": "category_l3", "op": "eq", "value": "咖啡机"}],
        }

        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text1, _ = asyncio.run(
                execute_chat_tool(sessions, tool, args, request_key="req-open-1")
            )
            text2, _ = asyncio.run(
                execute_chat_tool(sessions, tool, args, request_key="req-open-2")
            )

        self.assertEqual(mock_run.await_count, 2)
        self.assertNotIn("cache_hit", json.loads(text1))
        self.assertNotIn("cache_hit", json.loads(text2))
        with sessions() as db:
            self.assertEqual(len(db.scalars(select(McpQueryCache)).all()), 0)

    def test_data_through_change_invalidates_cache_and_writes_new_snapshot(self) -> None:
        sessions, _, conn_id = _setup_memory_db()
        sv_tool = _make_tool(conn_id, "search_values")
        mock_run = AsyncMock(
            side_effect=[
                {"values": [{"value": "老版本类目", "count": 10}]},
                {"values": [{"value": "新版本类目", "count": 25}]},
            ]
        )

        # 2026-04-15 时最新已结束自然月为 2026-03（无 data_through 返回体按 2026-03 版本落库）
        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text1, _ = asyncio.run(
                execute_chat_tool(
                    sessions,
                    sv_tool,
                    {"dataset": "jd", "field": "brand", "kw": "格力"},
                    request_key="req-dt-1",
                )
            )
            text1_hit, _ = asyncio.run(
                execute_chat_tool(
                    sessions,
                    sv_tool,
                    {"dataset": "jd", "field": "brand", "kw": "格力"},
                    request_key="req-dt-2",
                )
            )

        self.assertEqual(mock_run.await_count, 1)
        self.assertEqual(json.loads(text1)["values"][0]["value"], "老版本类目")
        self.assertTrue(json.loads(text1_hit)["cache_hit"])

        # 跨月到 2026-05-05，最新已结束自然月变为 2026-04 -> 缓存不命中，重新拉取并写入新快照
        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 5, 5),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_run),
        ):
            text2, _ = asyncio.run(
                execute_chat_tool(
                    sessions,
                    sv_tool,
                    {"dataset": "jd", "field": "brand", "kw": "格力"},
                    request_key="req-dt-3",
                )
            )
            text2_hit, _ = asyncio.run(
                execute_chat_tool(
                    sessions,
                    sv_tool,
                    {"dataset": "jd", "field": "brand", "kw": "格力"},
                    request_key="req-dt-4",
                )
            )

        self.assertEqual(mock_run.await_count, 2)
        self.assertNotIn("cache_hit", json.loads(text2))
        self.assertEqual(json.loads(text2)["values"][0]["value"], "新版本类目")
        self.assertTrue(json.loads(text2_hit)["cache_hit"])
        self.assertEqual(json.loads(text2_hit)["values"][0]["value"], "新版本类目")

        with sessions() as db:
            versions = sorted(
                row.data_through for row in db.scalars(select(McpQueryCache)).all()
            )
            self.assertEqual(versions, ["2026-03", "2026-04"])

    def test_quote_only_and_empty_results_skip_cache(self) -> None:
        sessions, _, conn_id = _setup_memory_db()
        metrics_tool = _make_tool(conn_id, "query_metrics")
        args = {
            "dataset": "douyin",
            "metrics": ["gmv"],
            "time": {"start": "2026-01", "end": "2026-03"},
            "group_by": ["month"],
            "filters": [{"field": "category_l3", "op": "eq", "value": "咖啡机"}],
        }

        # 1. quote_only=True 跳过缓存读写
        mock_quote = AsyncMock(
            return_value={"data_through": "2026-03", "rows": [{"month": "2026-03", "gmv": 1}]}
        )
        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_quote),
        ):
            _, evidence = asyncio.run(
                execute_chat_tool(
                    sessions,
                    metrics_tool,
                    args,
                    request_key="req-quote-1",
                    quote_only=True,
                )
            )
        self.assertFalse(evidence)
        self.assertEqual(mock_quote.await_count, 1)
        with sessions() as db:
            self.assertEqual(len(db.scalars(select(McpQueryCache)).all()), 0)

        # 2. 空结果不落库
        mock_empty = AsyncMock(return_value={"data_through": "2026-03", "rows": []})
        with (
            patch(
                "app.agents.mcp_tools._current_cache_date",
                return_value=date(2026, 4, 15),
            ),
            patch("app.agents.mcp_tools.KlearData.run", mock_empty),
        ):
            asyncio.run(
                execute_chat_tool(
                    sessions,
                    metrics_tool,
                    args,
                    request_key="req-empty-1",
                )
            )
        self.assertEqual(mock_empty.await_count, 1)
        with sessions() as db:
            self.assertEqual(len(db.scalars(select(McpQueryCache)).all()), 0)


if __name__ == "__main__":
    unittest.main()
