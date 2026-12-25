from datetime import date, timedelta
from unittest import TestCase

from sqlalchemy import delete, select

from app.db.models import Base, ConversationMessage, ConversationSession, Investigation, StoreDaily, StoreMembership, User
from app.db.session import build_session_factory
from app.services.chat_evidence import HIDDEN
from app.services.daily_analysis import run_daily_analysis
from app.services.order_investigations import followup, open_alerts, trial_tasks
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

    def test_budget_receipts_from_report_and_center(self):
        self.assertIn("-176.0", self.ask("怎么少了这么多单？"))
        self.propose()
        self.assertIn("未调整模拟广告预算", self.ask("广告预算改了吗？"))
        self.ask("拒绝第1版72元的模拟调价")
        self.ask("提出模拟广告预算方案")
        self.assertIn("待批准", self.ask("预算是否调整？"))
        self.ask("批准模拟广告预算 #1 v2")
        self.assertIn("尚无模拟广告预算调整回执", self.ask("预算动过吗"))
        self.advance(1)
        self.assertIn("尚无恢复回执", self.ask("预算调了吗"))
        self.advance(4)
        with self.sessions() as db:
            task, = trial_tasks(db, "admin")
            self.assertEqual(self.cid, task["report"])
            self.assertIn("已恢复至 300 元", task["budget_status"])
            self.assertIn(task["budget_status"], self.ask("预算恢复了吗？"))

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

    def seed_market(self, collected=None):
        from app.services.jd_market import import_receipt
        data = [dict(product_id=str(n), product_url=f"https://item.jd.com/{n}.html",
                     title=f"测试保温杯 500ml {n}") for n in (101, 102, 103)]
        payload = dict(data=data, meta=dict(status="ambiguous", candidate_count=3, truncated=True,
                       data_through={"JD": "2026-11"}, billing=dict(billing_mode="live", charged_credits=3)))
        with self.sessions.begin() as db:
            for _ in range(2):
                import_receipt(db, payload, collected or self.day)
            data[0]["product_url"] = data[1]["product_url"]
            with self.assertRaises(ValueError):
                import_receipt(db, payload, self.day)

    def test_market_link_and_unlink(self):
        from app.db.models import Watch
        from app.services.jd_market import links
        from app.services.chat_evidence import ReplayAccess
        self.seed_market()
        self.assertIn("结果截断", self.ask("分析竞品"))
        ctx = dict(user_id="admin", conversation_id=self.cid, message="确认关注并关联京东商品 101 #1")
        for _ in range(2):
            self.assertIn("未发起采集", followup(self.sessions, ctx))
        self.assertIn("解除请回复", self.ask("查看已关联竞品"))
        self.assertIn("尚未关联模拟", self.ask("提出调价方案"))
        with self.sessions() as db:
            self.assertFalse(db.query(Watch).one().active)
            self.assertEqual(db.execute(select(links)).one().sku, CATALOG[3])
            self.assertTrue(ReplayAccess(db, "admin").check_sources(self.cid, ctx["plan_sources"]))
        self.assertIn("已解除", self.ask("解除关联京东商品 101 #1"))
        with self.sessions() as db:
            self.assertFalse(ReplayAccess(db, "admin").check_sources(self.cid, ctx["plan_sources"]))
            self.assertEqual(db.query(Watch).count(), 1)
        self.assertIn("暂无关联", self.ask("查看已关联竞品"))

    def test_market_cutoff_and_denial(self):
        from app.db.models import Watch
        from app.services.tool_policy import descriptor, save_rule
        self.seed_market(self.day + DAY)
        command = "确认关注并关联京东商品 101 #1"
        self.assertIn("未找到", self.ask(command))
        self.assertNotIn("测试保温杯", self.ask("分析竞品"))
        self.advance(1)
        self.assertIn("测试保温杯", self.ask("查看京东候选"))
        with self.sessions.begin() as db:
            save_rule(db, "admin", "*", descriptor(None, "query_competitor_watches", {}), "deny")
        self.assertIn("没有关注商品读取权限", self.ask(command))
        self.assertIn("-176.0", self.ask("继续查"))
        with self.sessions() as db:
            self.assertEqual(db.query(Watch).count(), 0)

    def test_existing_watch_scope(self):
        from app.db.models import Watch
        self.seed_market()
        with self.sessions.begin() as db:
            for pid, store in (("101", "其他店铺"), ("102", "")):
                db.add(Watch(store=store, platform="jd", product_id=pid, product_type="杯",
                             name="手动关注", active=True))
        self.assertIn("未关联", self.ask("确认关注并关联京东商品 101 #1"))
        self.assertIn("已关联", self.ask("确认关注并关联京东商品 102 #1"))
        with self.sessions.begin() as db:
            row = db.scalar(select(Watch).filter_by(product_id="102"))
            self.assertTrue(row.active)
            self.assertEqual(row.name, "手动关注")
            db.delete(row)
        self.assertIn("已失效", self.ask("查看已关联竞品"))

    def test_cancel_pending_on_closed_case(self):
        self.propose()
        with self.sessions.begin() as db:
            db.get(Investigation, 1).status = "closed"
        self.assertEqual(self.advance(3), self.day + 3 * DAY)
        with self.sessions() as db:
            self.assertEqual(read(db, 1)["status"], "已取消")
            row = db.scalar(select(StoreDaily).filter_by(day=self.day + DAY, sku=CATALOG[3]))
            self.assertEqual(row.sales, row.units * 74)

    def test_stop_and_read_receipts(self):
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        self.advance(1)
        self.assertIn("未变更", self.ask("停止模拟调价 #1 v1？"))
        for _ in range(2):
            self.assertIn("已人工停止", self.ask("停止模拟调价 #1 v1"))
        self.advance(4)
        history = self.ask("查看调价记录")
        self.assertIn("让利上限", history)
        self.assertIn("已批准", history)
        self.assertIn("继续观察", history)
        self.assertEqual(history.count("已人工停止"), 1)
        with self.sessions() as db:
            for n in (1, 2, 3, 4):
                row = db.scalar(select(StoreDaily).filter_by(day=self.day + n * DAY, sku=CATALOG[3]))
                self.assertEqual(row.sales, row.units * (72 if n == 1 else 74))

    def add_snapshot(self, offset, price="68.00", **changes):
        from app.db.models import Watch, WatchSnapshot
        from app.services.competitors import local_day_bounds
        with self.sessions.begin() as db:
            watch = db.scalar(select(Watch).filter_by(product_id="101"))
            fields = dict(price=price, title="模拟保温杯 500ml 黑色", price_basis="single_item_cny",
                          promotion="无活动")
            fields.update(changes)
            row = WatchSnapshot(watch_id=watch.id, data=fields, source="simulation",
                                captured_at=local_day_bounds(self.day + offset * DAY)[0])
            db.add(row)
            db.flush()
            return row.id

    def test_market_daily_review_and_replay(self):
        from app.services.chat_evidence import ReplayAccess
        from app.db.models import WatchSnapshot
        self.seed_market()
        self.ask("确认关注并关联京东商品 101 #1")
        self.assertIn("暂无详情快照", self.ask("查看竞品复盘"))
        self.add_snapshot(0, "75")
        latest = self.add_snapshot(1)
        self.assertNotIn("68.00", self.ask("查看竞品复盘"))
        self.advance(1)
        for _ in range(2):
            open_alerts(self.sessions, self.day + DAY)
        with self.sessions.begin() as db:
            reports = db.scalars(select(ConversationMessage).where(
                ConversationMessage.content.contains("竞品复盘（未联网）"))).all()
            self.assertEqual(len(reports), 2)
            for row in reports:
                self.assertIn("变化 -7.00", row.content)
                self.assertIn("模拟快照", row.content)
                self.assertIn("不能认定", row.content)
                self.assertTrue(ReplayAccess(db, "admin").allowed(row))
        self.advance(2)
        self.assertIn("当日缺报", self.ask("竞品价格有变化吗？"))
        with self.sessions.begin() as db:
            db.execute(delete(WatchSnapshot).filter_by(id=latest))
            self.assertFalse(ReplayAccess(db, "admin").allowed(reports[0]))

    def test_market_noncomparable_and_backfill(self):
        self.seed_market()
        self.ask("确认关注并关联京东商品 101 #1")
        self.add_snapshot(0)
        self.advance(1)
        open_alerts(self.sessions, self.day + DAY)
        for fields, message in ((dict(price="NaN"), "价格缺失"), (dict(promotion="满两件"), "券门槛"),
                                (dict(title="保温杯 500ml 白色"), "未匹配"),
                                (dict(promotion=None), "促销条件未知"),
                                (dict(price_basis=None), "口径未核实")):
            self.add_snapshot(1, **fields)
            answer = self.ask("查看竞品复盘")
            self.assertIn(message, answer)
            self.assertNotIn("变化 +", answer)
        self.add_snapshot(1, "70")
        for _ in range(2):
            open_alerts(self.sessions, self.day + DAY)
        with self.sessions() as db:
            reports = db.scalars(select(ConversationMessage).where(
                ConversationMessage.content.contains("变化 +2.00"))).all()
            self.assertEqual(len(reports), 2)
        self.ask("解除关联京东商品 101 #1")
        self.assertIn("暂无有效关联", self.ask("查看竞品复盘"))

    def test_promotion_basis_and_eligibility(self):
        self.seed_market()
        self.ask("确认关注并关联京东商品 101 #1")
        self.add_snapshot(0, "80")
        self.advance(1)
        for promotion, stage, expected in (
            ("单件自动满70元减10元", "before_promotion", "变化 -15.00"),
            ("单件自动满80减10", "before_promotion", "未达到门槛"),
            ("单件自动满70减10", "unknown", "避免重复扣减"),
            ("会员满70减10", "before_promotion", "人群限制"),
            ("领券满70减10", "before_promotion", "领取资格"),
            ("单件自动满50减60", "before_promotion", "金额异常"),
        ):
            self.add_snapshot(1, "75", promotion=promotion, price_stage=stage)
            answer = self.ask("查看竞品复盘")
            self.assertIn(expected, answer)
            if expected not in ("变化 -15.00", "未达到门槛"):
                self.assertNotIn("，变化 ", answer)

    def test_revisions_bind_price_and_approval(self):
        self.propose()
        self.assertIn("未修改", self.ask("修订模拟调价 #1 v1 为65元"))
        self.assertIn("74 → 73", self.ask("修订模拟调价 #1 v1 为73元"))
        self.assertIn("不匹配", self.ask("批准模拟调价 #1 v1"))
        self.assertEqual(self.advance(1), self.day)
        self.assertIn("已替代", self.ask("查看调价复盘 #1 v1"))
        self.assertIn("已批准", self.ask("批准模拟调价 #1 v2"))
        self.assertIn("未修改", self.ask("修订模拟调价 #1 v2 为72元"))
        self.advance(4)
        self.assertIn("v2 · 73 元 · 已到期", self.ask("对比调价版本"))
        self.assertIn("v1 · 72 元 · 已替代", self.ask("对比调价版本"))
        self.assertIn("恢复 74 元", self.ask("查看调价复盘 #1 v2"))
        with self.sessions() as db:
            row = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=self.day + DAY))
            self.assertEqual(row.sales, row.units * 73)

    def backfill(self, price):
        from unittest.mock import patch
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        with patch("app.services.simulated_store.daily", side_effect=lambda d, origin: (
                r for r in daily(d, origin) if r["sku"] != CATALOG[3])):
            self.advance(1)
        self.assertIn("缺报暂停", self.ask("查看调价复盘"))
        record = list(daily(self.day + DAY, self.day))[3]
        record["sales"] = price * record["units"]
        with self.sessions.begin() as db:
            db.add(StoreDaily(**record))
        self.advance(2)
        self.advance(2)
        with self.sessions() as db:
            rows = db.scalars(select(StoreDaily).filter_by(sku=CATALOG[3]).where(
                StoreDaily.day > self.day).order_by(StoreDaily.day)).all()
            self.assertEqual(rows[0].sales, price * rows[0].units)
            return read(db, 1), rows

    def test_recover_gap_exactly_once(self):
        state, rows = self.backfill(72)
        self.assertEqual(state["orders"], sum(row.orders for row in rows))
        self.assertEqual(state["spent"], 2 * sum(row.units for row in rows))
        self.assertEqual(self.ask("查看调价记录").count("已核实原日补报"), 1)
        self.advance(4)
        self.assertIn("恢复 74 元", self.ask("查看调价复盘"))

    def test_gap_price_conflict(self):
        state, rows = self.backfill(71)
        self.assertEqual(state["status"], "冲突")
        self.assertEqual(rows[1].sales, 74 * rows[1].units)

    def test_center_versions_and_access(self):
        self.propose()
        self.ask("修订模拟调价 #1 v1 为73元")
        with self.sessions.begin() as db:
            task, = trial_tasks(db, "admin")
            self.assertTrue(task["conversation"])
            self.assertEqual([(v["price"], v["status"]) for v in task["versions"]],
                             [(73, "待批准"), (72, "已替代")])
            self.assertNotIn("owner", task["versions"][0])
            self.assertEqual(trial_tasks(db, "other"), [])
            db.info["jd_simulation"] = False
            self.assertEqual(trial_tasks(db, "admin"), [])
            db.info["jd_simulation"] = True
            db.execute(delete(StoreMembership))
            self.assertEqual(trial_tasks(db, "admin"), [])

    def test_revised_day_preserves_receipt_and_stops(self):
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        self.advance(1)
        with self.sessions.begin() as db:
            row = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=self.day + DAY))
            row.orders += 1
        self.advance(3)
        with self.sessions() as db:
            state = read(db, 1)
            self.assertEqual(state["status"], "冲突")
            self.assertIn("暂停采信", state["receipt"])
            self.assertIn("继续观察", state["history"][-2]["receipt"])
            row = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=self.day + 2 * DAY))
            self.assertEqual(row.sales, row.units * 74)

    def test_natural_price_decision(self):
        self.propose()
        self.assertIn("未变更", self.ask("把第1版改成73元？"))
        self.assertIn("v2", self.ask("请把第1版调价方案改为73元"))
        self.assertIn("不匹配", self.ask("我同意第1版72元的模拟调价"))
        self.assertIn("不匹配", self.ask("批准第2版72元模拟试价"))
        self.assertIn("未变更", self.ask("我同意第2版73元的模拟调价？"))
        self.assertIn("管理员", followup(self.sessions, dict(conversation_id=self.cid, user_id="admin",
                                                    message="批准第2版73元模拟试价", skill="read")))
        self.assertEqual(self.advance(1), self.day)
        for _ in range(2):
            self.assertIn("已批准", self.ask("我同意第2版73元的模拟调价"))
        with self.sessions() as db:
            self.assertEqual(sum(e["status"] == "已批准" for e in read(db, 1)["history"]), 1)

    def test_stale_review_and_corrected_receipt(self):
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        self.advance(1)

        def revise():
            with self.sessions.begin() as db:
                row = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=self.day + DAY))
                row.orders += 1
                return row.orders

        revise()
        self.advance(2)
        self.assertIn("第1次", self.ask("核对结算差异"))
        orders = revise()
        self.assertIn("未确认", self.ask("确认复核 #1 v1 第1次"))
        self.assertIn("第2次", self.ask("核对结算差异"))
        self.assertIn("未确认", self.ask("确认复核 #1 v1 第1次"))
        self.assertIn(f"共 {orders} 单", self.ask("确认复核 #1 v1 第2次"))
        self.advance(4)
        with self.sessions() as db:
            self.assertEqual(read(db, 1)["status"], "已复核")
            row = db.scalar(select(StoreDaily).filter_by(sku=CATALOG[3], day=self.day + 3 * DAY))
            self.assertEqual(row.sales, 74 * row.units)

    def campaign(self, action):
        self.propose()
        self.assertIn("已拒绝", self.ask("拒绝第1版72元的模拟调价"))
        self.assertIn("v2", self.ask(f"提出模拟{action}方案"))
        self.assertIn("不匹配", self.ask("批准模拟调价 #1 v2"))
        self.assertIn("不匹配", self.ask(f"批准模拟{action} #1 v1"))
        self.assertEqual(self.advance(1), self.day)
        self.assertIn("已批准", self.ask(f"批准模拟{action} #1 v2"))
        self.advance(4)
        with self.sessions() as db:
            state = read(db, 1)
            self.assertEqual(state["restored"], str(self.day + 4 * DAY))
            rows = db.scalars(select(StoreDaily).filter_by(sku=CATALOG[3]).where(
                StoreDaily.day > self.day).order_by(StoreDaily.day)).all()
            self.assertEqual(len(state["ledger"]), 3)
            self.assertEqual(rows[3].sales, rows[3].units * 74)
            self.assertEqual(state["spent"], sum(e["cost"] for e in state["ledger"].values()))
            return state, rows

    def test_coupon_only_redeemed(self):
        state, rows = self.campaign("商家券")
        for row in rows[:3]:
            entry = state["ledger"][str(row.day)]
            self.assertLess(entry["redeemed"], entry["issued"])
            self.assertEqual(row.sales, row.units * 74 - entry["redeemed"] * 3)
        self.assertIn("停止发券", self.ask("查看经营复盘"))

    def test_ads_actual_spend(self):
        state, rows = self.campaign("广告预算")
        for row in rows:
            original = next(r for r in daily(row.day, self.day) if r["sku"] == row.sku)
            self.assertEqual(row.sales, original["sales"])
            self.assertEqual(row.ad_spend, min(180 if row != rows[-1] else 300, original["ad_spend"]))
        self.assertEqual(state["spent"], sum(row.ad_spend for row in rows[:3]))
        self.assertIn("恢复模拟日预算", self.ask("查看经营复盘"))

    def test_zero_and_low_cost(self):
        from app.services.simulated_campaigns import settle
        for action, cost in (("商家券", 0), ("广告预算", 87)):
            state = dict(action=action, version=1, budget=180, before=74, status="已批准", ledger={}, days=3)
            row = dict(orders=1, units=1, refunds=0, refund_amount=0, sales=74, ad_spend=87)
            settle(state, self.day, row)
            self.assertEqual(state["spent"], cost)
            self.assertEqual(row["sales"], 74)

    def test_joint_settlement(self):
        state, rows = self.campaign("券与广告组合")
        self.assertEqual(state["ads_cost"], sum(row.ad_spend for row in rows[:3]))
        self.assertEqual(state["coupon_cost"], sum(row.units * 74 - row.sales for row in rows[:3]))
        self.assertEqual(state["spent"], state["ads_cost"] + state["coupon_cost"])
        self.assertIn("仅评估组合效果", state["receipt"])
        self.assertIn("已停止发券", state["receipt"])
        self.assertIn("已恢复模拟日预算", state["receipt"])

    def test_joint_limits_are_not_transferable(self):
        from app.services.simulated_campaigns import settle
        for bucket, cap in (("coupon_cost", 180), ("ads_cost", 540)):
            state = dict(action="券与广告组合", version=1, budget=720, before=74, status="已批准",
                         ledger={}, days=3)
            state[bucket] = cap
            row = dict(orders=6, units=6, refunds=0, refund_amount=0, sales=444, ad_spend=220)
            original = row.copy()
            settle(state, self.day, row)
            self.assertEqual(state["status"], "已停止")
            self.assertEqual(row, original)
            self.assertFalse(state["ledger"])

    def test_experience_scoped_replay_and_withdrawal(self):
        from app.services.jd_experience import entries, change
        from app.services.chat_evidence import ReplayAccess
        from fastapi import HTTPException
        self.campaign("券与广告组合")
        context = dict(conversation_id=self.cid, user_id="admin", message="查看经营经验")
        self.assertIn("券与广告组合", followup(self.sessions, context))
        with self.sessions() as db:
            self.assertTrue(ReplayAccess(db, "admin").check_sources(self.cid, context["plan_sources"]))
            self.assertEqual(entries(db, "other"), [])
            self.assertEqual(entries(db, "admin", CATALOG[0]), [])
            self.assertEqual(entries(db, "admin")[0][0]["spent"], 609)
            db.rollback()
            with self.assertRaises(HTTPException):
                change(db, "other", 1, 2, 1, "不属于本人")
            db.rollback()
            change(db, "admin", 1, 2, 1, "下次先排除节假日差异")
            self.assertFalse(ReplayAccess(db, "admin").check_sources(self.cid, context["plan_sources"]))
        with self.sessions() as db:
            self.assertEqual(entries(db, "admin")[0][0]["note"], "下次先排除节假日差异")
            db.rollback()
            with self.assertRaises(HTTPException) as exc:
                change(db, "admin", 1, 2, 1, None)
            self.assertEqual(exc.exception.status_code, 409)
            db.rollback()
            change(db, "admin", 1, 2, 2, None)
            self.assertEqual(entries(db, "admin"), [])
            self.assertNotIn("节假日", str(read(db, 1)))
            self.assertEqual(read(db, 1)["spent"], 609)
        self.assertIn("暂无可引用", self.ask("查看经营经验"))

    def test_experience_revocation_and_revised_data(self):
        from app.services.jd_experience import entries
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        self.advance(3)
        self.assertIn("暂无可引用", self.ask("查看经营经验"))
        self.advance(4)
        self.assertIn("试价 72 元", self.ask("这个商品以前试过什么？"))
        self.assertIn("自家试价时间不能说明竞品何时调价", self.ask("查看经营复盘"))
        from app.agents.receipt_guard import guard_answer
        from app.services.jd_experience import review_facts, render_review
        with self.sessions() as db:
            facts = review_facts(db, db.get(Investigation, 1), read(db, 1))
            report = render_review(facts, checked=True)
            self.assertEqual(guard_answer(report), report)
        with self.sessions() as db:
            db.scalar(select(StoreDaily).filter_by(day=self.day + DAY, sku=CATALOG[3])).orders += 1
            db.flush()
            self.assertEqual(entries(db, "admin"), [])
            db.rollback()
            db.execute(delete(StoreMembership))
            self.assertEqual(entries(db, "admin"), [])
            db.info["jd_simulation"] = False
            self.assertEqual(entries(db, "admin"), [])

    def test_new_case_reminder_disappears_without_hiding_new_alert(self):
        from app.services.jd_experience import change
        from app.services.chat_evidence import ReplayAccess
        self.campaign("商家券")
        with self.sessions.begin() as db:
            db.get(Investigation, 1).status = "closed"
        self.ask(f"调查 {CATALOG[3]} 掉单")
        with self.sessions() as db:
            case = db.scalar(select(Investigation).filter_by(status="processing", sku=CATALOG[3]))
            session = db.scalar(select(ConversationSession).where(
                ConversationSession.metadata_json["order_case_id"].as_integer() == case.id))
            rows = db.scalars(select(ConversationMessage).filter_by(
                conversation_id=session.id).order_by(ConversationMessage.id)).all()
            self.assertEqual(len(rows), 2)
            alert, reminder = rows
            self.assertIn("商家券", ReplayAccess(db, "admin").content(reminder))
            self.assertIn("不直接扩大投入", ReplayAccess(db, "admin").content(reminder))
            self.assertIsNone(read(db, case.id))
            db.rollback()
            change(db, "admin", 1, 2, 1, None)
            self.assertEqual(ReplayAccess(db, "admin").content(reminder), HIDDEN)
            self.assertIn("已建立掉单调查", ReplayAccess(db, "admin").content(alert))

    def test_read_only_dialogue_and_scoped_advice(self):
        self.assertIn("转化率变化", self.ask("订单怎么少了这么多？"))
        self.assertIn("日内断货", self.ask("会不会是没货了？"))
        self.assertIn("未新采集", self.ask("是不是同行打折了？"))
        self.assertIn("维持原价", self.ask("那接下来怎么办？"))
        with self.sessions() as db:
            self.assertIsNone(read(db, 1))
        self.assertIn("已关联", self.ask("用模拟竞品A做对照"))
        self.assertIn("让利上限", self.ask("拟一份模拟试价方案"))
        self.assertIn("尚未执行", self.ask("按你说的"))
        self.assertIn("未变更", self.ask("同意第1版72元模拟试价？"))
        with self.sessions() as db:
            self.assertEqual(read(db, 1)["status"], "待批准")

    def test_merchant_questions_do_not_need_market_classification(self):
        self.assertIn("全店订单变化", self.ask("近期店铺经营如何？"))
        self.assertIn("74.00 → 74.00", self.ask("这款的价格变过吗"))
        self.assertIn("515 → 540", self.ask("每单件数和销量呢"))
        self.assertIn("均价", self.ask("怎么又重复回答"))
        self.assertIn("自家商品，还是京东候选", self.ask("对比三款商品的销量与利润"))
        self.assertIn("店里卖的杯子", self.ask("没听懂"))
        self.assertIn("无法计算", self.ask("京东候选"))
        self.assertIn("未变更", self.ask("我确认关联模拟竞品A？"))
        with self.sessions() as db:
            self.assertIsNone(read(db, 1))
        self.assertIn("已关联", self.ask("我确认关联模拟竞品 a！"))
        self.assertIn("模拟对照", self.ask("同行有变化吗"))
        self.assertIn("证据没有更新", self.ask("同行促销呢"))

    def test_profit_request_needs_permission_and_complete_dates(self):
        import asyncio
        from unittest.mock import patch, AsyncMock
        from app.agents.finance_recheck import jd_profit
        from app.services.tool_policy import permission_turn
        context = dict(conversation_id=self.cid, user_id="admin", message="这款净利率如何")
        self.assertNotIn("净利润", followup(self.sessions, context))
        request = context.pop("jd_profit_request")
        with permission_turn(self.sessions, "admin", self.cid):
            self.assertIn("未获", asyncio.run(jd_profit(context, request, None)))
            self.assertFalse(any("finance_scope" in s for s in context["plan_sources"]))
            with patch("app.agents.finance_recheck._permission", AsyncMock(return_value=None)):
                self.assertIn("近期净利润", asyncio.run(jd_profit(context, request, None)))
                self.assertEqual(context["plan_sources"][-1]["finance_scope"]["sku"], CATALOG[3])
                with self.sessions.begin() as db:
                    db.scalar(select(StoreDaily).filter_by(day=self.day, sku=CATALOG[3])).product_cost = None
                self.assertIn("缺数", asyncio.run(jd_profit(context, request, None)))
                self.ask("看库存")
                self.assertIn("已变化", asyncio.run(jd_profit(context, request, None)))

    def test_model_routes_only_read_only_topics(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import Mock
        from app.services.jd_dialogue import route
        self.ask("访客是不是变少了")
        context = dict(conversation_id=self.cid, user_id="admin", message="隔壁是不是更划算？")
        client = SimpleNamespace(api_key="test", complete=Mock(return_value={"content": '{"topic":"market"}'}))
        direction = asyncio.run(route(self.sessions, context, client))
        self.assertEqual(direction, (1, "market"))
        self.assertIn("diagnosis", str(client.complete.call_args))
        self.assertEqual(asyncio.run(route(self.sessions, context, None)), (1, "market"))
        self.assertIn("未新采集", followup(self.sessions, context, direction=direction))
        self.assertIn("不明确", followup(self.sessions, context, direction=(9, "market")))
        client.complete.return_value = {"content": '{"topic":"批准模拟调价 #1 v1"}'}
        self.assertIsNone(asyncio.run(route(self.sessions, context, client)))
        with self.sessions.begin() as db:
            self.assertIsNone(read(db, 1))
            db.execute(delete(StoreMembership))
        self.assertIsNone(asyncio.run(route(self.sessions, context, client)))
        self.assertEqual(client.complete.call_count, 2)

    def test_campaign_revision_and_stale_confirmation(self):
        from decimal import Decimal
        self.campaign("券与广告组合")

        def revise(amount):
            with self.sessions.begin() as db:
                row = db.scalar(select(StoreDaily).filter_by(day=self.day + 2 * DAY, sku=CATALOG[3]))
                row.ad_spend = Decimal(amount)

        revise("91.10")
        self.advance(5)
        self.assertIn("第1次", self.ask("核对结算差异"))
        revise("92.35")
        self.assertIn("未确认", self.ask("确认复核 #1 v2 第1次"))
        self.assertIn("第2次", self.ask("核对结算差异"))
        self.assertIn("611.35", self.ask("确认复核 #1 v2 第2次"))
        self.advance(6)
        with self.sessions() as db:
            state = read(db, 1)
            self.assertEqual(state["status"], "已复核")
            self.assertEqual(state["coupon_cost"], 159)
            self.assertEqual(state["ads_cost"], 452.35)
            self.assertEqual(len(state["ledger"]), 3)
        revise("181")
        self.advance(7)
        self.assertIn("超过原日预算", self.ask("核对结算差异"))

    def test_coupon_revision_cannot_invent_redemptions(self):
        self.campaign("商家券")
        with self.sessions.begin() as db:
            db.scalar(select(StoreDaily).filter_by(day=self.day + DAY, sku=CATALOG[3])).sales -= 3
        self.advance(5)
        self.assertIn("原核销", self.ask("核对结算差异"))
        with self.sessions() as db:
            self.assertEqual(read(db, 1)["status"], "冲突")

    def test_revised_campaign_requires_fresh_memory_consent(self):
        from app.services.jd_experience import entries, change
        from app.services.chat_evidence import ReplayAccess
        self.campaign("券与广告组合")
        with self.sessions() as db:
            change(db, "admin", 1, 2, 1, "旧的判断")
        context = dict(conversation_id=self.cid, user_id="admin", message="查看经营经验")
        self.assertIn("609", followup(self.sessions, context))
        with self.sessions.begin() as db:
            db.scalar(select(StoreDaily).filter_by(day=self.day + DAY, sku=CATALOG[3])).ad_spend -= 2
        self.advance(5)
        self.ask("核对结算差异")
        self.assertIn("607.00", self.ask("确认复核 #1 v2 第1次"))
        self.assertIn("暂无可引用", self.ask("查看经营经验"))
        with self.sessions() as db:
            item = entries(db, "admin")[0][0]
            self.assertTrue(item["needs_review"])
            self.assertEqual(item["revision"], 3)
            self.assertFalse(ReplayAccess(db, "admin").check_sources(self.cid, context["plan_sources"]))
            db.rollback()
            change(db, "admin", 1, 2, 3, "已按新账单核实")
        self.assertIn("607", self.ask("查看经营经验"))
        with self.sessions() as db:
            self.assertFalse(ReplayAccess(db, "admin").check_sources(self.cid, context["plan_sources"]))

    def test_multi_product_clarification_never_authorizes(self):
        self.assertIn("已关联掉单调查", self.ask(f"请调查 {CATALOG[1]} 掉单"))
        self.assertIn(CATALOG[1], self.ask("那库存呢"))
        self.assertIn("有多个", self.ask("通勤款库存怎么样"))
        answer = self.ask("白色")
        self.assertIn(CATALOG[1], answer)
        self.assertIn("日末库存", answer)
        self.assertIn("暂无该款", self.ask("那竞品呢"))
        self.assertIn("不匹配", self.ask("白色500毫升库存怎么样"))
        self.assertIn(CATALOG[3], self.ask("看看黑色款库存"))
        self.assertIn("有多个", self.ask("用模拟竞品A做对照"))
        self.ask("黑色")
        with self.sessions() as db:
            self.assertIsNone(read(db, 1))
            self.assertEqual({t["sku"]: t["can_trial"] for t in trial_tasks(db, "admin")},
                             {CATALOG[1]: False, CATALOG[3]: True})
        self.assertIn("已关联", self.ask("确认关联模拟竞品 A #1"))

    def test_narrow_candidates_without_switching_product(self):
        self.ask("帮我调查一下通勤350毫升白色款的掉单")
        self.ask("调查运动350ml白色掉单")
        self.assertIn("有多个", self.ask("通勤款库存如何"))
        result = self.ask("白色")
        self.assertIn(CATALOG[1], result)
        self.assertIn("日末库存", result)
        self.assertIn("指定模拟店", self.ask("调查白色款掉单"))
        self.assertIn("不匹配", self.ask("通勤-500ml-白库存怎么样"))
        self.assertIsNone(self.ask("明白"))

    def test_multi_product_expiry_and_access(self):
        self.ask(f"请调查 {CATALOG[1]} 掉单")
        self.advance(1)
        self.assertIn("有多个", self.ask("那库存呢"))
        self.ask("白色")
        with self.sessions.begin() as db:
            db.get(Investigation, 2).status = "closed"
        self.assertIn("重新指定", self.ask("用模拟竞品A做对照"))
        self.assertIn("重新指定", self.ask("库存怎么样"))
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        self.assertEqual(HIDDEN, self.ask("黑色款库存怎么样"))
        with self.sessions() as db:
            self.assertEqual(trial_tasks(db, "admin"), [])

    def test_inventory_evidence_comparison(self):
        from unittest.mock import patch
        from app.services.tool_policy import descriptor, save_rule

        for stock, expected in [(12, "仍需分时记录"), (0, "存在日末售罄"), (None, "库存日报不完整"),
                                (17, "库存读取未获授权")]:
            with self.subTest(stock=stock):
                with self.sessions.begin() as db:
                    row = db.scalar(select(StoreDaily).filter_by(day=self.day, sku=CATALOG[3]))
                    row.stock = stock
                    if stock == 17:
                        save_rule(db, "admin", "*", descriptor(None, "query_inventory", {}), "deny")
                with patch("app.services.jd_dialogue.inventory", return_value=""):
                    baseline = self.ask("为什么掉单")
                ctx = dict(user_id="admin", conversation_id=self.cid, message="为什么掉单")
                result = followup(self.sessions, ctx)
                self.assertIn("-176.0", baseline)
                self.assertNotIn(expected, baseline)
                self.assertIn(expected, result)
                self.assertIn("-176.0", result)
                self.assertEqual("query_inventory" in {s["evidence_tool"] for s in ctx["plan_sources"]}, stock != 17)
                self.assertNotIn("缺货导致", result)

    def test_pending_model_cannot_retarget_or_override_new_focus(self):
        import asyncio
        from app.services.jd_dialogue import route
        ctx = dict(user_id="admin", conversation_id=self.cid, message="隔壁是不是便宜了")
        direction = asyncio.run(route(self.sessions, ctx, None))
        self.advance(1)
        self.assertIn("经营日已变化", followup(self.sessions, ctx, direction=direction))
        direction = asyncio.run(route(self.sessions, ctx, None))
        self.ask("调查通勤350毫升白色掉单")
        self.assertIn("范围", followup(self.sessions, ctx, direction=direction))
        self.assertIn(CATALOG[1], self.ask("库存如何"))
        direction = asyncio.run(route(self.sessions, ctx, None))
        self.ask("黑色款库存如何")
        self.assertIn("范围", followup(self.sessions, ctx, direction=direction))
        self.assertIn(CATALOG[3], self.ask("库存如何"))
        direction = asyncio.run(route(self.sessions, ctx, None))
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        self.assertEqual(HIDDEN, followup(self.sessions, ctx, direction=direction))

    def test_mcp_comparison_proof_is_scoped_and_revocable(self):
        from app.services.chat_evidence import ReplayAccess
        from app.services.jd_experience import change, comparison_proof
        self.propose()
        self.ask("批准模拟调价 #1 v1")
        self.advance(4)
        with self.sessions() as db:
            proof = comparison_proof(db, "admin", self.cid)
            self.assertTrue(ReplayAccess(db, "admin").check_sources(self.cid, proof))
            self.assertFalse(comparison_proof(db, "other", self.cid))
        self.ask("调查通勤350毫升白色掉单")
        with self.sessions() as db:
            self.assertFalse(comparison_proof(db, "admin", self.cid))
        self.ask("黑色款以前试过什么")
        with self.sessions() as db:
            self.assertEqual(proof, comparison_proof(db, "admin", self.cid))
        with self.sessions.begin() as db:
            change(db, "admin", 1, 1, 1, None)
        with self.sessions() as db:
            self.assertFalse(ReplayAccess(db, "admin").check_sources(self.cid, proof))
            self.assertFalse(comparison_proof(db, "admin", self.cid))
