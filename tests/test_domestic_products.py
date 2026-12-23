import json
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.agents.mcp_tools import PRODUCT_SEARCH_SCHEMA, execute_chat_tool
from app.db.models import McpConnection
from app.integrations.mcp_client import McpError
from scripts.check_jd_sample import EXPECTED, evidence, validate
from tests.test_mcp_query_cache import _make_tool, _setup_memory_db


class DomesticProductTests(IsolatedAsyncioTestCase):
    async def test_exhaustion_stops_before_backup_or_upgrade(self):
        from app.integrations.kleardata import run_detail_with_escalation, run_with_failover

        for result in ({"error": {"status": 402}}, {"read_error": {"code": "quota_exceeded"}}):
            primary, backup = AsyncMock(), AsyncMock()
            primary.run.return_value = result
            sources = [primary, backup]
            self.assertEqual(await run_with_failover(sources, "search_products", {}, "k"),
                             (primary, result))
            self.assertEqual((await run_detail_with_escalation(sources, "tmall", "1", "k"))[:2],
                             (primary, result))
            self.assertEqual(primary.run.await_count, 2)
            backup.run.assert_not_called()

    async def test_product_preview_only(self):
        sessions, engine, conn_id = _setup_memory_db()
        self.addCleanup(engine.dispose)
        tool = replace(_make_tool(conn_id, "search_products"), schema=PRODUCT_SEARCH_SCHEMA)
        args = {"dataset": "jd", "query": "保温杯", "limit": 3}
        with patch("app.agents.mcp_tools.run_with_failover", new_callable=AsyncMock) as run:
            with self.assertRaises(McpError):
                await execute_chat_tool(sessions, tool, args, "unknown", quote_only=True)
            run.assert_not_called()
            with sessions.begin() as db:
                db.get(McpConnection, conn_id).endpoint = "https://api.kleardata.ai/mcp"
            run.return_value = (None, {"data": [], "meta": {"upper_bound_credits": 3}})
            body, has_data = await execute_chat_tool(sessions, tool, args, "quote", quote_only=True)
            run.assert_awaited_once()
            self.assertIsNone(run.await_args.kwargs["credits"])
            self.assertEqual(run.await_args.args[2], dict(args, dry_run=True))
            self.assertFalse(has_data)
            self.assertEqual(json.loads(body), {"dry_run": True, "upper_bound_credits": 3})
            run.return_value = (None, {"meta": {}})
            with self.assertRaises(McpError):
                await execute_chat_tool(sessions, tool, args, "missing", inferred_scope=True)
            self.assertEqual(run.await_count, 2)

    def test_jd_snapshot_boundaries(self):
        sample = {"meta": {"data_through": {"JD": "2026-11"}, "truncated": True},
                  "data": [{"product_id": str(i), "title": "保温杯", "shop": "PRIVATE"} for i in range(3)]}
        self.assertNotIn("PRIVATE", str(evidence(sample)))
        validate(EXPECTED)
        for key in ("能否判断销量冠军", "能否判断实时最低价", "能否推断本店利润", "结果完整"):
            with self.assertRaises(ValueError):
                validate({**EXPECTED, key: True})
        sample["data"][0]["price"] = 0
        with self.assertRaises(ValueError):
            evidence(sample)
