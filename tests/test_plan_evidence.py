"""隔离库回放参考视频的保单反例与回补修订。"""
import json
import unittest
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import AdFact, AdImport, Investigation, StoreDaily
from app.services.plan_evidence import run_tool


class PlanEvidenceTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        for model in (StoreDaily, AdImport, AdFact):
            model.__table__.create(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.case = Investigation(date=date(2026, 12, 8), store="A", platform="amazon", sku="JKT01")
        self.today = date(2026, 12, 21)
        self.prior = {}

    def tool(self, tool):
        result = run_tool(self.db, self.case, tool, self.prior, self.today, 1)
        return json.loads(json.dumps(result))

    def fact(self, offset, revision=1, campaign="c", cutoff=20):
        day = self.case.date + timedelta(days=offset)
        self.db.add(AdFact(
            key=f"{day}{campaign}", revision=revision, batch_id=f"batch{revision}{campaign}",
            line=day.day, store="A", platform="amazon", account="acc", site="CN",
            timezone="Asia/Shanghai", day=day, campaign=campaign, ad_type="SP",
            window_days=7, currency="CNY", level="product", object_id="JKT01",
            as_of=datetime(2026, 12, cutoff), spend="20.08" if offset else "10.34",
            attributed_sales=100, clicks=106 if offset else 55, orders=8 if offset else 3,
        ))

    def test_orders_guard_and_revisions(self):
        for offset in (-1, 0):
            self.db.add(StoreDaily(store="A", platform="amazon", sku="JKT01",
                                   day=self.case.date + timedelta(days=offset),
                                   sales=200, ad_spend=20 if offset else 10, orders=12 if offset else 6))
            self.fact(offset, cutoff=9)
        self.prior = {name: self.tool(name) for name in ("orders", "attribution")}
        initial = self.tool("assess")
        self.assertIn("归因窗口未满", initial["summary"])
        self.assertIn("未保住订单", initial["summary"])
        self.assertFalse(initial["complete"])
        self.assertEqual(self.prior["orders"]["current"]["spend_share"], "0.050000")
        for offset in (-1, 0):
            self.fact(offset, revision=2)
            self.fact(offset, campaign="other")
        self.assertIn("多个广告范围", self.tool("attribution")["reason"])
        review = self.tool("review")
        self.assertTrue(review["complete"])
        self.assertIn("20.08% → 10.34%", review["summary"])
        self.assertIn("样本偏少", review["summary"])
        self.assertIn("归因订单下降", review["summary"])
        source = review["attribution"]["current"]["sources"][0]
        self.assertEqual(source["batch_id"], "batch2c")
        self.assertEqual(source["spend"], "10.34")
        self.assertEqual(self.prior["attribution"]["current"]["sources"][0]["revision"], 1)

    def test_missing_data_never_imputed(self):
        self.db.add(StoreDaily(store="B", platform="amazon", sku="JKT01", day=self.case.date,
                               sales=200, orders=90, ad_spend=20))
        self.prior = {name: self.tool(name) for name in ("orders", "attribution")}
        self.assertEqual(self.prior["orders"]["missing_days"], ["2026-12-07", "2026-12-08"])
        self.assertIn("缺少匹配", self.tool("assess")["summary"])
        self.fact(0)
        review = self.tool("review")
        self.assertFalse(review["complete"])
        self.assertIn("归因日报缺日", review["summary"])
        with self.assertRaises(ValueError):
            self.tool("write")
