from datetime import date, timedelta
from decimal import Decimal
import unittest

from app.agents.mcp_tools import tool_arguments
from app.agents.tools import ChatTools, create_chat_tools, tool_schema
from app.db.models import Base, StoreDaily
from app.db.session import build_session_factory
import json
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

    def test_explicit_bounds_exclude_newer_data_and_never_fall_back(self):
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with sessions() as db:
            db.add_all(self.rows)
            db.add(StoreDaily(store="A", platform="tmall", sku="A1", day=date(2026, 12, 4),
                              orders=900, sales=Decimal("9999"), ad_spend=Decimal("999")))
            db.commit()
        args = dict(store="A", sku="A1", start_date="2026-11-26", end_date="2026-11-29",
                    compare_ads=True)
        tools = ChatTools(sessions)
        report = tools.query_finance(**args)
        wrapper = next(t for t in create_chat_tools(tools) if t.name == "query_finance")
        self.assertEqual(json.loads(wrapper.invoke(args))["scope"]["end"], "2026-11-29")
        self.assertEqual(report["scope"]["sample_days"], 4)
        self.assertEqual(report["scope"]["latest_data_date"], date(2026, 11, 29))
        self.assertEqual(report["ad_comparison"]["current"]["orders"], 3)
        self.assertEqual(report["summary"]["sales"], Decimal("2000"))
        self.assertEqual(report["summary"]["spend_share"], report["summary"]["acos"])
        partial = tools.query_finance(**{**args, "end_date": "2026-12-01"})
        self.assertEqual(partial["scope"]["missing_days"], ["2026-11-30", "2026-12-01"])
        self.assertEqual(partial["ad_comparison"]["status"], "insufficient_data")
        empty = tools.query_finance(start_date="2026-10-01", end_date="2026-10-14", compare_ads=True)
        self.assertEqual(empty["scope"]["sample_days"], 0)
        self.assertIsNone(empty["scope"]["latest_data_date"])
        self.assertEqual(empty["scope"]["days"], 14)
        self.assertEqual(tools.query_finance(days=1)["scope"]["end"], date(2026, 12, 4))

    def test_bad_windows_rejected_before_opening_a_session(self):
        tools = ChatTools(lambda: self.fail("unexpected database access"))
        for start, end, days in [
            ("2026-01-01", None, None), (None, "2026-01-02", None),
            ("2026-01-01", "2026-01-02", 2), ("2026-02-29", "2026-03-02", None),
            ("20260201", "2026-02-02", None), ("2026-03-03", "2026-03-02", None),
            ("2024-01-01", "2024-12-31", None), ("2026-02-01", "2026-02-03", None),
        ]:
            with self.subTest(start=start, end=end, days=days), self.assertRaises(ValueError):
                tools.query_finance(start_date=start, end_date=end, days=days, compare_ads=True)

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
