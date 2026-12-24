from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.integrations.kleardata import run_detail_with_escalation, run_with_failover
from app.integrations.mcp_adapter import (
    _extract_error_from_items, infer_platforms_from_tools, normalize_search_item,
)
from app.integrations.mcp_client import McpError
from app.services.tool_policy import PermissionDenied


class DomesticMarketTests(IsolatedAsyncioTestCase):
    async def test_no_second_provider_on_denial_or_timeout(self):
        for reason in (PermissionDenied("已拒绝"), TimeoutError(), McpError("timeout", error_code="mcp_read_timeout")):
            for detail in (True, False):
                first = SimpleNamespace(run=AsyncMock(side_effect=reason))
                backup = SimpleNamespace(run=AsyncMock())
                with self.assertRaises(type(reason)):
                    if detail:
                        await run_detail_with_escalation([first, backup], "taobao", "123", "key")
                    else:
                        await run_with_failover([first, backup], "search_products", {}, "key")
                first.run.assert_awaited_once()
                backup.run.assert_not_awaited()

    async def test_chat_detail_caps_one_attempt(self):
        first = SimpleNamespace(run=AsyncMock(return_value={"results": []}))
        backup = SimpleNamespace(run=AsyncMock())
        with patch("app.integrations.kleardata.MCP_QUERY_CREDIT_LIMIT", 20):
            await run_detail_with_escalation([first, backup], "taobao", "123", "key", single_query=True)
        first.run.assert_awaited_once()
        self.assertEqual(first.run.await_args.kwargs["credits"], 20)
        backup.run.assert_not_awaited()

    def test_distinct_domestic_platforms(self):
        for name, expected in [
            ("taobao-products", {"淘宝": "taobao"}),
            ("tmall_search", {"天猫": "tmall"}),
            ("jd-detail", {"京东": "jd"}),
            ("pinduoduo-search", {"拼多多": "pdd"}),
            ("1688-search", {"1688": "1688"}),
            ("tiktok-search", {}),
        ]:
            self.assertEqual(infer_platforms_from_tools([SimpleNamespace(name=name)]), expected)

    def test_domestic_product_fields_and_error_detection(self):
        item = normalize_search_item(
            {"skuId": 123, "itemName": "外套", "price": {"amount": 99}, "dealCnt": "已售100+"}, "jd"
        )
        self.assertEqual((item["sku_id"], item["title"], item["price"]), ("123", "外套", 99))
        self.assertNotIn("sales", item)
        self.assertEqual(item["sales_signal"], "已售100+")
        errors = [{"error": {"code": "NO_CREDIT"}}]
        self.assertEqual(_extract_error_from_items(errors)[0], "NO_CREDIT")
        self.assertIsNone(_extract_error_from_items([*errors, item]))

    async def test_stale_quote_stops_detail_without_confirmation_or_backup(self):
        from app.integrations.kleardata import approval_digest, stale_quote

        for control in ("approval_required", "approval_stale"):
            result = {"state": "awaiting_approval",
                      "control": {"kind": control, "plan_digest": "d", "max_credits": 3}}
            primary = SimpleNamespace(run=AsyncMock(return_value=result))
            backup = SimpleNamespace(run=AsyncMock())
            returned = await run_detail_with_escalation([primary, backup], "tmall", "123", "key")
            self.assertEqual(returned[1], result)
            primary.run.assert_awaited_once()
            backup.run.assert_not_awaited()
            self.assertEqual(stale_quote(result), control == "approval_stale")
            self.assertEqual(approval_digest(result), None if stale_quote(result) else "d")
