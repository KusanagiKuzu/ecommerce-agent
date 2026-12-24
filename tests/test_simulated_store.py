from datetime import date, timedelta
from unittest import TestCase

from sqlalchemy import delete, func, select, update

from app.agents.tools import ChatTools
from app.db.models import StoreDaily
from app.db.session import build_session_factory
from app.services.simulated_store import CATALOG, advance, clock, metadata


class ShopTests(TestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        StoreDaily.__table__.create(engine)
        metadata.create_all(engine)
        self.sessions.configure(info={"jd_simulation": True})
        self.day = date(2026, 12, 22)

    def test_increment_and_report_gaps(self):
        for _ in range(2):
            advance(self.sessions, self.day)
        with self.sessions() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(StoreDaily)), 6480)
        tools = ChatTools(self.sessions)
        result = tools.query_traffic(days=3)["comparison"]
        self.assertEqual(result["current"]["complete_sku_days"], 108)
        self.assertEqual(result["previous"]["end"], self.day - timedelta(days=3))
        main = result["largest_changes"][0]
        self.assertEqual((main["previous"]["orders"], main["current"]["orders"]), (500, 314))
        self.assertEqual((main["previous"]["visitors"], main["current"]["visitors"]), (10000, 9800))
        self.assertNotIn("sales", main["current"])
        sales = tools.query_sales(days=3, sku=main["sku"])["comparison"]
        self.assertNotIn("orders", sales["current"])
        self.assertGreater(sales["current"]["units"], sales["previous"]["units"])
        with self.sessions.begin() as db:
            db.execute(delete(StoreDaily).where(StoreDaily.day == self.day))
        advance(self.sessions, self.day)
        result = tools.query_sales(days=3)
        self.assertIsNone(result["total_sales"])
        current = result["comparison"]["current"]
        self.assertEqual(current["missing_or_incomplete_by_date"], {str(self.day): len(CATALOG)})
        self.assertEqual(current["end"], self.day)
        advance(self.sessions, self.day + timedelta(days=1))
        with self.sessions() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(StoreDaily)), 6480)

    def test_accelerated_stops_at_decision_and_survives_restart(self):
        pause = self.day + timedelta(days=2)
        target = self.day + timedelta(days=5)
        args = dict(mode="accelerated", origin=self.day)
        self.assertEqual(advance(self.sessions, target, **args,
                                 decision_at=lambda db, d: "调价待决" if d == pause else None), pause)
        self.assertEqual(advance(self.sessions, target, **args), pause)
        with self.sessions.begin() as db:
            self.assertEqual(db.scalar(select(func.max(StoreDaily.day))), pause)
            db.execute(update(clock).values(decision=None))
        self.assertEqual(advance(self.sessions, target, **args), target)
        with self.assertRaises(ValueError):
            advance(self.sessions, target)

    def test_order_signal_and_access(self):
        from app.db.models import (Base, ConversationSession, ConversationMessage, Investigation,
                                   StoreMembership, User)
        from app.services.daily_analysis import run_daily_analysis
        from app.services.order_investigations import open_alerts, followup
        from app.services.chat_evidence import HIDDEN, ReplayAccess
        Base.metadata.create_all(self.sessions.kw["bind"])
        advance(self.sessions, self.day)
        with self.sessions.begin() as db:
            db.add(User(username="admin", hashed_password="unused"))
            db.flush()
            db.add(StoreMembership(user_id=1, store="京东保温杯（模拟）", platform="jd"))
            run_daily_analysis(db, self.day)
        for _ in range(2):
            open_alerts(self.sessions, self.day)
        with self.sessions() as db:
            self.assertEqual(db.query(Investigation).count(), 1)
            self.assertEqual(db.query(ConversationMessage).count(), 2)
            cid = db.scalar(select(ConversationSession.id).filter_by(title="模拟店经营汇报"))
        ctx = dict(conversation_id=cid, user_id="admin", message="原因不明，继续查")
        review = dict(ctx, message="最近三天生意怎么样？")
        self.assertIn("108/108", followup(self.sessions, review))
        answer = followup(self.sessions, ctx)
        for value in ("500", "314", "-10.0", "-176.0", "无法认定"):
            self.assertIn(value, answer)
        tomorrow = self.day + timedelta(days=1)
        open_alerts(self.sessions, tomorrow)
        self.assertNotIn("跟进（模拟）", followup(self.sessions, ctx))
        advance(self.sessions, tomorrow)
        for _ in range(2):
            open_alerts(self.sessions, tomorrow)
        with self.sessions() as db:
            self.assertEqual(db.query(ConversationMessage).count(), 4)
            self.assertEqual(db.query(Investigation).count(), 1)
            last = db.scalar(select(ConversationMessage).order_by(ConversationMessage.id.desc()))
            self.assertIn(str(tomorrow), ReplayAccess(db, "admin").content(last))
        self.assertIn("跟进（模拟）", followup(self.sessions, ctx))
        self.assertIn("-176.0", followup(self.sessions, ctx))
        with self.sessions.begin() as db:
            db.execute(delete(StoreDaily).where(StoreDaily.day == tomorrow))
        self.assertIn("缺失", followup(self.sessions, dict(ctx, message="有新进展吗")))
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
            self.assertEqual(ReplayAccess(db, "admin").content(db.scalar(select(ConversationMessage))), HIDDEN)
        self.assertEqual(followup(self.sessions, ctx), HIDDEN)
        self.assertEqual(followup(self.sessions, review), HIDDEN)

    def test_low_volume_and_historical_noise(self):
        from app.metrics.calculator import order_comparison
        from app.rules.engine import detect_alerts
        for history, current, expected in [
            ([2] * 14, [1, 0, 0], False), ([100, 0] * 7, [10, 10, 10], False),
            ([50] * 14, [35, 30, 25], True), ([50] * 14, [30, None, 20], False),
        ]:
            rows = {self.day - timedelta(days=i): StoreDaily(orders=n)
                    for i, n in enumerate(reversed(history + current))}
            item = dict(store="S", sku="X", order_comparison=order_comparison(self.day, rows))
            self.assertEqual(bool(detect_alerts([item])), expected)
