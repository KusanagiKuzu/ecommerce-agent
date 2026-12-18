from datetime import date, timedelta
from decimal import Decimal
import unittest

from app.agents.mcp_tools import tool_arguments
from app.agents.tools import tool_schema
from app.db.models import StoreDaily
from app.integrations.mcp_client import McpError
from app.metrics.ad_review import compare_ad_periods


class AdReviewTests(unittest.TestCase):
    def setUp(self):
        self.start = date(2026, 11, 26)
        self.rows = [
            StoreDaily(store="A", platform="tmall", sku="A1", day=self.start + timedelta(days=i),
                       orders=n, sales=Decimal(sales), ad_spend=Decimal(spend))
            for i, (n, sales, spend) in enumerate([
                (6, "800", "160"), (2, "200", "40.80"),
                (1, "100", "50"), (2, "900", "53.40"),
            ])
        ]

    def review(self):
        return compare_ad_periods(self.rows, self.start, 4)

    def test_weighted_share_and_order_tradeoff(self):
        result = self.review()
        self.assertEqual(result["status"], "compared")
        self.assertTrue(result["lower_share_fewer_orders"])
        self.assertEqual(result["spend_share_change_pp"], Decimal("-9.74"))
        self.assertEqual(result["orders_growth"], Decimal("-0.625"))
        self.assertEqual(result["current"]["daily_orders"], Decimal("1.5"))
        self.assertIsNone(result["attributed_acos"])
        self.rows[2].orders = 8
        self.assertFalse(self.review()["lower_share_fewer_orders"])

    def test_invalid_or_incomplete_periods(self):
        for rows, days in [([], 4), (self.rows, 3), (self.rows[1:], 4), (self.rows * 2, 4)]:
            result = compare_ad_periods(rows, self.start, days)
            self.assertEqual(result["status"], "insufficient_data")
            self.assertNotIn("orders_growth", result)

    def test_missing_field_or_mixed_scope(self):
        for field in ("orders", "ad_spend", "sales", "store", "sku", "platform"):
            row = self.rows[0]
            old = getattr(row, field)
            setattr(row, field, None)
            with self.subTest(field=field):
                self.assertEqual(self.review()["status"], "insufficient_data")
            setattr(row, field, old)

    def test_zero_denominators(self):
        for row in self.rows[:2]:
            row.orders = 0
        self.assertIsNone(self.review()["orders_growth"])
        for row in self.rows[:2]:
            row.sales = Decimal("0")
        self.assertEqual(self.review()["status"], "insufficient_data")

    def test_comparison_is_opt_in_for_finance_only(self):
        for tool, value in [("query_profit", True), ("query_finance", "false")]:
            with self.assertRaises(McpError):
                tool_arguments(tool_schema(tool), {"compare_ads": value})
