"""Exercise the guide's CSV files through the import route and local skill tools."""
import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.tools import ChatTools
from app.auth.dependencies import get_current_user
from app.db.models import Base
from app.db.session import build_session_factory
from app.deps import get_db
from app.routes.operations import router
from app.services.daily_analysis import run_daily_analysis


FIXTURES = Path(__file__).parent / "fixtures" / "skills"


class SkillImportTests(unittest.TestCase):
    def setUp(self):
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)

        def local_db():
            with sessions() as db:
                yield db

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = local_db
        app.dependency_overrides[get_current_user] = lambda: object()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.sessions = sessions
        self.tools = ChatTools(sessions)

    def upload(self, name, rows, days):
        response = self.client.post(
            "/imports/operations", files={"file": (name, (FIXTURES / name).read_bytes(), "text/csv")}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["rows"], rows)
        self.assertEqual(len(response.json()["days"]), days)

    def test_overview_and_local_tools(self):
        self.upload("demo_main.csv", 90, 30)
        self.upload("demo_main.csv", 90, 30)
        self.upload("demo_edge.csv", 3, 1)
        response = self.client.get("/operations/finance/overview", params={"days": 30, "platform": "tmall"})
        self.assertEqual(response.status_code, 200, response.text)
        overview = json.loads(response.text, parse_float=Decimal)
        self.assertEqual(len(overview["daily"]), 30)
        for key, value in {"sales": 288800, "gross_profit": 119710, "net_profit": 57840,
                           "ad_spend": 38600, "refund_amount": 16050}.items():
            self.assertEqual(Decimal(str(overview["summary"][key])), value, key)

        traffic = self.tools.query_traffic("JKT01", days=7)
        two_weeks = self.tools.query_traffic("JKT01", days=14)
        self.assertEqual((traffic["visitors"], traffic["orders"]), (3500, 70))
        self.assertEqual((two_weeks["visitors"], two_weeks["orders"]), (7000, 210))
        jacket = self.tools.query_finance(sku="JKT01", days=7)["summary"]
        for key, value in {"sales": 21000, "gross_profit": 5250, "net_profit": -7000,
                           "ad_roi": 2, "breakeven_roi": 4, "acos": Decimal("0.5"),
                           "refund_rate": Decimal("0.15")}.items():
            self.assertEqual(jacket[key], value, key)
        self.assertTrue(jacket["loss_making_ad_warning"])
        self.assertEqual(self.tools.query_returns("JKT01")["refund_rate"], Decimal("0.2"))
        bag = self.tools.query_returns("BAG02")
        self.assertEqual(bag["refund_rate"], Decimal("0.05"))
        self.assertEqual(len(bag["reviews"]), 7)
        self.assertEqual(self.tools.query_returns("UM03")["reviews"], [])
        umbrella = self.tools.query_finance(sku="UM03", days=7)["summary"]
        self.assertIsNone(umbrella["ad_roi"])
        self.assertEqual(umbrella["acos"], 0)
        inventory = self.tools.query_inventory(store="测试通勤店")["items"]
        days = {row["sku"]: row["stock_days"] for row in inventory}
        self.assertEqual(days["BAG02"], Decimal("0.5"))
        self.assertEqual(days["UM03"], 75)
        self.assertEqual(days["JKT01"], 24)

    def test_attached_daily_report(self):
        self.upload("demo_main.csv", 90, 30)
        with self.sessions() as db:
            summary = run_daily_analysis(db, date(2026, 12, 6))["summary"]
        self.assertEqual(Decimal(str(summary["sales"])), 5800)
        self.assertEqual((summary["visitors"], summary["orders"]), (910, 26))

    def test_missing_values_and_zero_denominators(self):
        self.upload("demo_edge.csv", 3, 1)
        report = self.tools.query_finance(sku="MISS01")
        missing = report["summary"]
        self.assertEqual(missing["gross_profit"], 600)
        self.assertIsNone(missing["net_profit"])
        self.assertIn("logistics_fee", report["missing_fields"])
        self.assertIsNone(self.tools.query_traffic("NOFLOW")["conversion"])
        self.assertIsNone(self.tools.query_returns("ZERO00")["refund_rate"])
        self.assertIsNone(self.tools.query_finance(sku="ZERO00")["summary"]["refund_rate"])
