from datetime import date, timedelta
from unittest import TestCase

from sqlalchemy import delete, select

from app.db.models import Base, ConversationMessage, ConversationSession, Investigation, StoreDaily, StoreMembership, User
from app.db.session import build_session_factory
from app.services.chat_evidence import HIDDEN
from app.services.daily_analysis import run_daily_analysis
from app.services.order_investigations import followup, open_alerts
from app.services.simulated_prices import apply_trial, read
from app.services.simulated_store import advance, CATALOG, daily, metadata, STORE

DAY = timedelta(days=1)


class TrialTests(TestCase):
    day = date(2026, 12, 22)

    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        metadata.create_all(engine)
        self.sessions.configure(info={"jd_simulation": True})
        self.advance(0)
        with self.sessions.begin() as db:
            db.add(User(username="admin", hashed_password="unused"))
            db.flush()
            db.add(StoreMembership(user_id=1, store=STORE, platform="jd"))
            run_daily_analysis(db, self.day)
        open_alerts(self.sessions, self.day)
        with self.sessions() as db:
            self.cid = db.scalar(select(ConversationSession.id).filter_by(title="模拟店经营汇报"))

    def advance(self, days):
        return advance(self.sessions, self.day + days * DAY, mode="accelerated", origin=self.day)

    def ask(self, message):
        return followup(self.sessions, dict(conversation_id=self.cid, user_id="admin", message=message))

    def propose(self):
        self.assertIn("不可比", self.ask("分析竞品"))
        self.assertIn("尚未关联", self.ask("提出调价方案"))
        self.assertIn("已关联", self.ask("确认关联模拟竞品 A #1"))
        self.assertIn("74 → 72", self.ask("提出调价方案"))
        self.assertEqual(self.advance(2), self.day)

    def test_request_without_alert(self):
        with self.sessions.begin() as db:
            self.cid = "manual"
            db.add(ConversationSession(id=self.cid, user_id="admin", title="test"))
        for _ in range(2):
            self.assertIn("#2", self.ask(f"请调查 {CATALOG[1]} 掉单"))
        self.assertIn("指定商品", self.ask(f"调查 {CATALOG[3]} 掉单"))
        self.assertIn("不匹配", self.ask(f"继续查 {CATALOG[3]}"))
        with self.sessions() as db:
            self.assertEqual(db.query(Investigation).count(), 2)

    def test_effective_later_and_expiry(self):
        self.advance(1)
        self.propose_day_two()
        for _ in range(2):
            self.assertIn("尚未执行", self.ask("批准模拟调价 #1 v1"))
        for day in (2, 3, 4, 5):
            self.advance(day)
            open_alerts(self.sessions, self.day + day * DAY)
            with self.sessions() as db:
                row = db.scalar(select(StoreDaily).filter_by(day=self.day + day * DAY, sku=CATALOG[3]))
                self.assertEqual(row.sales, (72 if day < 5 else 74) * row.units)
                self.assertEqual(row.product_cost, 37 * (row.units - row.refunds))
        self.assertIn("到期", self.ask("查看调价复盘"))
        with self.sessions() as db:
            state = read(db, 1)
            self.assertEqual(state["restored"], "2026-12-27")
            self.assertEqual(state["effective"], "2026-12-24")
            self.assertTrue(db.scalar(select(ConversationMessage.id).filter_by(conversation_id=self.cid)
                                      .where(ConversationMessage.content.contains("观察到期"))))

    def propose_day_two(self):
        self.ask("确认关联模拟竞品 A #1")
        self.assertIn("74 → 72", self.ask("提出调价方案"))

    def test_reject_version_and_revocation(self):
        self.propose()
        self.assertIn("未变更", self.ask("批准模拟调价 #1 v1？"))
        self.assertEqual(self.advance(1), self.day)
        self.assertNotIn("已批准", self.ask("批准模拟调价 #9 v1"))
        self.assertIn("不匹配", self.ask("批准模拟调价 #1 v2"))
        self.assertIn("拒绝", self.ask("拒绝模拟调价 #1 v1"))
        self.assertIn("拒绝", self.ask("批准模拟调价 #1 v1"))
        self.assertEqual(self.advance(2), self.day + 2 * DAY)
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        self.assertEqual(self.ask("查看调价复盘"), HIDDEN)

    def test_revoked_before_execution(self):
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        self.advance(1)
        with self.sessions() as db:
            self.assertEqual(read(db, 1)["status"], "已停止")

    def test_limits_conflict_and_gaps(self):
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        with self.sessions() as db:
            state = read(db, 1)
        day = self.day + DAY
        row = list(daily(day, self.day))[3]
        for key, reason in (("budget", "让利"), ("loss_limit", "毛利损失")):
            trial = dict(state, **{key: 1})
            apply_trial(trial, day, row)
            self.assertIn(reason, trial["receipt"])
            self.assertEqual(row["sales"], row["units"] * 74)
        trial = dict(state)
        apply_trial(trial, day, dict(row, sales=1))
        self.assertEqual(trial["status"], "冲突")
        apply_trial(state, day, None)
        self.assertIn("暂停", state["receipt"])
        apply_trial(state, day + DAY, None)
        self.assertEqual(state["status"], "已停止")
