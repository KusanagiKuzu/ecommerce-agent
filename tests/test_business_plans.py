"""跨进程恢复验收。子进程直接退出，不执行 Python 的正常清理。"""
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.db.models import (
    AdFact, AdImport, Base, EvidenceSnapshot, Investigation, StoreDaily, StoreMembership, User,
)
from app.db.session import build_session_factory
from app.services import business_plans as plans
from app.services.tool_policy import descriptor, save_rule

NOW = datetime(2026, 12, 19, 8)


def seed(db):
    user = db.scalar(select(User).filter_by(username="admin"))
    if not user:
        user = User(username="admin", hashed_password="unused")
        db.add(user)
        db.flush()
    scope = dict(store="A", platform="tmall")
    db.add(StoreMembership(**scope, user_id=user.id))
    case = Investigation(**scope, date=NOW.date(), sku="JKT01", alert_type="refund",
                         owner="admin", status="processing", version=1, created_at=NOW, updated_at=NOW)
    db.add(case)
    db.add(AdImport(**scope, id="batch", actor="admin", digest="mock", rows=[], confirmed_at=NOW))
    db.flush()
    db.add(EvidenceSnapshot(store="A", investigation_id=case.id, source="alert_tasks", source_id=1,
                            captured_at=NOW, severity="warning", reason="退款增多", rule_context={}))
    for i in range(2):
        day = case.date - timedelta(days=i)
        db.add(StoreDaily(**scope, day=day, sku="JKT01", sales=200, orders=12 if i else 6,
                          ad_spend=20 if i else 10))
        db.add(AdFact(**scope, key=str(i), revision=1, batch_id="batch", line=i+1,
                      account="acc", site="CN", timezone="Asia/Shanghai", day=day, campaign="c",
                      ad_type="SP", window_days=1, currency="CNY", level="product", object_id="JKT01",
                      as_of=NOW + timedelta(days=1), spend="20.08" if i else "10.34",
                      attributed_sales=100, clicks=106 if i else 55, orders=8 if i else 3))


class DurableTests(unittest.TestCase):
    def database_url(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        return "sqlite:///" + (Path(folder) / "plans.db").as_posix()

    def setUp(self):
        self.url = self.database_url()
        self.sessions = build_session_factory(self.url)
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with self.sessions.begin() as db:
            seed(db)
        with self.sessions() as db, patch.object(plans, "utc_now", return_value=NOW):
            plans.propose(db, "admin", 1, "保订单", 1, plans.DEFAULT_STEPS)
        self.now = NOW

    def clock(self):
        return self.now

    def view(self):
        with self.sessions() as db:
            return plans.read(db, "admin", 1)

    def act(self, action, version=None):
        with self.sessions() as db:
            return plans.change(db, "admin", 1, version or self.view()["version"], action, self.now)

    def child(self, operation):
        code = f"""
import os, sys
from datetime import datetime
from app.db.session import build_session_factory
from app.services.business_plans import run_once, claim_step
sessions = build_session_factory(os.environ["PLAN_TEST_URL"])
clock = lambda: datetime.fromisoformat(sys.argv[1])
{operation}
os._exit(0)
"""
        url = self.url if isinstance(self.url, str) else self.url.render_as_string(hide_password=False)
        subprocess.run([sys.executable, "-c", code, self.now.isoformat()], check=True, timeout=30,
                       env={**os.environ, "PLAN_TEST_URL": url})

    def test_attribution_evidence_and_sample_boundaries(self):
        from app.services.plan_evidence import run_tool, _assess

        today = NOW.date() + timedelta(days=2)
        with self.sessions.begin() as db:
            case = db.get(Investigation, 1)

            def review():
                db.flush()
                return run_tool(db, case, "review", {"attribution": {}}, today, 1)

            snap = review()
            self.assertTrue(snap["complete"])
            self.assertTrue(snap["small_sample"])
            self.assertEqual(snap["budget_change"], "unverified")
            self.assertEqual([(g["source"], g["required"]) for g in snap["gaps"]],
                             [("budget_change", False)])
            self.assertEqual(snap["cost_per_attributed_order"],
                             {"values": ["2.51", "3.45"], "change_pct": "37.3"})
            for text in ("10.00%", "5.00%", "20.08% → 10.34%", "-9.74 个百分点", "经营总订单 12 → 6",
                         "归因订单 8 → 3", "无法确认是否调过预算", "AURA 样本提示规则 v1"):
                self.assertIn(text, snap["summary"])
            for key, value in (("source", "store_daily"), ("sku", "other"), ("end", "2026-01-01")):
                changed = _assess(snap["orders"], {**snap["attribution"], key: value}, today)
                self.assertFalse(changed["complete"])
                self.assertIsNone(changed["cost_per_attributed_order"])
            rows = db.scalars(select(AdFact).order_by(AdFact.day)).all()
            for row in rows:
                row.orders, row.clicks = 10, 100
            self.assertFalse(review()["small_sample"])
            rows[0].clicks = 99
            self.assertTrue(review()["small_sample"])
            rows[0].clicks, rows[1].orders = 100, 9
            self.assertTrue(review()["small_sample"])
            rows[1].orders, rows[1].attributed_sales = 0, 0
            zero = review()
            self.assertIn("ACOS 不可比", zero["summary"])
            self.assertIsNone(zero["cost_per_attributed_order"]["change_pct"])
            self.assertIsNone(zero["cost_per_attributed_order"]["values"][1])
            rows[1].as_of = NOW
            pending = review()
            self.assertFalse(pending["complete"])
            self.assertEqual(pending["gaps"][0]["fields"], ["as_of"])
            self.assertIsNone(pending["small_sample"])
            self.assertIsNone(pending["cost_per_attributed_order"])
            db.delete(rows[1])
            missing = review()
            self.assertIn("归因日报缺日", missing["summary"])
            gap = missing["gaps"][0]
            self.assertEqual((gap["source"], gap["days"]), ("ad_facts", [NOW.date().isoformat()]))
            self.assertIn("attributed_sales", gap["fields"])
            self.assertIn("补导", gap["remedy"])

    def test_restart_review_once(self):
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.act("approve")
        self.child("assert run_once(sessions, clock)")
        self.assertEqual(self.view()["steps"][0]["status"], "completed")
        self.child("while run_once(sessions, clock): pass")
        self.assertEqual(self.view()["status"], "waiting_review")
        self.now += timedelta(days=1)
        self.child("while run_once(sessions, clock): pass")
        plan = self.view()
        self.assertEqual(plan["status"], "completed")
        self.assertEqual([s["attempts"] for s in plan["steps"]], [1]*4)
        self.assertIn("未保住订单", plan["steps"][-1]["result"]["summary"])
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.assertEqual(len(plan["events"]), 10)

    def test_lease_fence(self):
        self.act("approve")
        self.child("assert claim_step(sessions, clock)")
        old = plans.Claim(1, self.view()["version"], "orders")
        self.now += plans.LEASE
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda _: plans.claim_step(self.sessions, self.clock), range(2)))
        self.assertEqual(claims.count(None), 1)
        self.assertFalse(plans.finish_step(self.sessions, old, {}, self.clock))
        self.act("cancel")
        self.assertFalse(plans.finish_step(self.sessions, next(filter(bool, claims)), {}, self.clock))

    def test_deny_and_invalid_graph(self):
        self.act("deny")
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        with self.assertRaises(HTTPException):
            self.act("approve", 1)
        for bad in [[], plans.DEFAULT_STEPS[::-1], plans.DEFAULT_STEPS + [{"tool": "write"}]]:
            with self.assertRaises(HTTPException):
                plans._steps(bad)

    def test_revocation(self):
        self.act("approve")
        claim = plans.claim_step(self.sessions, self.clock)
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        self.assertFalse(plans.finish_step(self.sessions, claim, {}, self.clock))
        with self.assertRaises(HTTPException):
            self.view()

    def test_scope_and_expired_request(self):
        self.now += timedelta(days=2)
        self.assertEqual(self.act("approve")["status"], "waiting_approval")
        self.act("approve")
        claim = plans.claim_step(self.sessions, self.clock)
        with self.sessions.begin() as db:
            db.get(Investigation, 1).sku = "OTHER"
        self.assertFalse(plans.finish_step(self.sessions, claim, {}, self.clock))
        self.assertEqual(self.view()["status"], "blocked")

    def test_revision_invalidates_previous_grant(self):
        approved = self.act("approve")
        with self.sessions() as db, patch.object(plans, "utc_now", return_value=NOW):
            revised = plans.revise(db, "admin", 1, approved["version"], "观察两天", 2)
        self.assertEqual(revised["events"][0]["detail"]["scope"]["days"], 1)
        self.assertEqual(revised["days"], 2)
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        with self.assertRaises(HTTPException):
            self.act("approve", approved["version"])
        self.act("approve")
        self.assertTrue(plans.run_once(self.sessions, self.clock))
        with self.sessions() as db, self.assertRaises(HTTPException):
            plans.revise(db, "admin", 1, self.view()["version"], "不能修改已执行步骤", 5)

    def test_missing_day_waits_for_backfill(self):
        with self.sessions.begin() as db:
            db.execute(delete(StoreDaily).where(StoreDaily.day == NOW.date()))
        self.act("approve")
        self.now += timedelta(days=1)
        while plans.run_once(self.sessions, self.clock):
            pass
        waiting = self.view()
        self.assertEqual(waiting["status"], "waiting_review")
        gap = waiting["events"][-1]["detail"]["snapshot"]["gaps"][0]
        self.assertTrue(gap["required"])
        self.assertEqual((gap["source"], gap["days"]), ("store_daily", ["2026-12-19"]))
        self.assertIn("ad_spend", gap["fields"])
        with self.sessions.begin() as db:
            db.add(StoreDaily(store="A", platform="tmall", day=NOW.date(), sku="JKT01",
                              sales=200, orders=6, ad_spend=10))
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.now += timedelta(days=1)
        self.child("assert run_once(sessions, clock)")
        plan = self.view()
        self.assertEqual(plan["status"], "completed")
        self.assertEqual(plan["events"][-3]["detail"]["snapshot"]["gaps"][0], gap)
        self.assertFalse(any(g["required"] for g in plan["steps"][-1]["result"]["gaps"]))
        self.assertEqual(plan["steps"][0]["result"]["missing_days"], ["2026-12-19"])
        self.assertEqual(plan["steps"][-1]["result"]["orders"]["current"]["orders"], 6)

    def add_campaign(self, account, campaign, first_line, offsets=(-1, 0)):
        with self.sessions.begin() as db:
            for line, offset in enumerate(offsets, first_line):
                db.add(AdFact(
                    store="A", platform="tmall", key=f"{account}:{campaign}:{offset}",
                    revision=1, batch_id="batch", line=line, account=account, site="CN",
                    timezone="Asia/Shanghai", day=NOW.date() + timedelta(days=offset),
                    campaign=campaign, ad_type="SP", window_days=1, currency="CNY",
                    level="product", object_id="JKT01", as_of=NOW + timedelta(days=2),
                    spend="7.00", attributed_sales=100, clicks=120, orders=15,
                ))

    def drain(self):
        for _ in range(6):
            if not plans.run_once(self.sessions, self.clock):
                return self.view()
        self.fail("未按计划停止")

    def choose(self, plan, candidate_id):
        with self.sessions() as db:
            return plans.select_scope(db, "admin", 1, plan["version"], candidate_id, self.now)

    def extend(self, plan, days):
        with self.sessions() as db:
            return plans.extend(db, "admin", 1, plan["version"], days, self.now)

    def test_select_scope_requires_fresh_approval_and_survives_restart(self):
        self.add_campaign("other", "c", 3)
        self.add_campaign("other", "new", 5)
        self.act("approve")
        pending = self.drain()
        self.assertEqual(pending["status"], "waiting_scope")
        self.assertIsNone(pending["wake_at"])
        self.assertEqual(pending["steps"][0]["status"], "completed")
        candidates = {(item["scope"]["account"], item["scope"]["campaign"]): item
                      for item in pending["candidates"]}
        self.assertEqual(set(candidates), {("acc", "c"), ("other", "c"), ("other", "new")})
        with self.assertRaises(HTTPException):
            self.choose(pending, "unknown")
        item = candidates["other", "c"]
        selected = self.choose(pending, item["id"])
        self.assertEqual(selected["status"], "waiting_approval")
        self.assertEqual(selected["ad_scope"], item["scope"])
        with self.assertRaises(HTTPException):
            self.choose(pending, candidates["acc", "c"]["id"])
        with self.assertRaises(HTTPException):
            self.act("approve", pending["version"])
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.act("approve")
        self.child("while run_once(sessions, clock): pass")
        initial = self.view()
        self.assertEqual(initial["status"], "waiting_review")
        self.assertEqual(initial["steps"][0], pending["steps"][0])
        self.assertEqual(initial["steps"][1]["result"]["scope"], item["scope"])
        self.add_campaign("later", "c", 7)
        self.now += timedelta(days=1)
        result = self.drain()
        self.assertEqual(result["status"], "completed")
        review = result["steps"][-1]["result"]["attribution"]
        self.assertEqual(review["scope"], item["scope"])
        self.assertEqual([s["line"] for s in review["current"]["sources"]], [4])

    def test_deny_selected_scope_keeps_completed_orders(self):
        self.add_campaign("acc", "second", 3)
        self.act("approve")
        pending = self.drain()
        self.choose(pending, pending["candidates"][0]["id"])
        denied = self.act("deny")
        self.now += timedelta(days=2)
        self.assertEqual(denied["status"], "denied")
        self.assertEqual(denied["steps"][0], pending["steps"][0])
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        with self.assertRaises(HTTPException):
            self.extend(denied, 2)

    def test_competing_scope_choices_accept_only_one_version(self):
        self.add_campaign("other", "c", 3)
        self.act("approve")
        pending = self.drain()

        def select_candidate(candidate):
            try:
                return self.choose(pending, candidate["id"])["ad_scope"]
            except HTTPException as error:
                self.assertEqual(error.status_code, 409)
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(select_candidate, pending["candidates"]))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(self.view()["ad_scope"], next(filter(bool, results)))
        self.assertFalse(plans.run_once(self.sessions, self.clock))

    def test_revocation_prevents_scope_choice(self):
        self.add_campaign("other", "c", 3)
        self.act("approve")
        pending = self.drain()
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership))
        with self.assertRaises(HTTPException):
            self.choose(pending, pending["candidates"][0]["id"])
        self.assertFalse(plans.run_once(self.sessions, self.clock))

    def test_review_first_discovers_multiple_scopes(self):
        with self.sessions.begin() as db:
            db.execute(delete(AdFact))
        self.act("approve")
        first = self.drain()
        self.assertEqual(first["status"], "waiting_review")
        self.add_campaign("acc", "one", 3)
        self.add_campaign("acc", "two", 5)
        self.now += timedelta(days=1)
        pending = self.drain()
        self.assertEqual(pending["status"], "waiting_scope")
        chosen = pending["candidates"][0]
        self.assertEqual(self.choose(pending, chosen["id"])["status"], "waiting_approval")
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.act("approve")
        done = self.drain()
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["steps"][:3], first["steps"][:3])
        self.assertEqual(done["steps"][-1]["result"]["attribution"]["scope"], chosen["scope"])

    def test_extension_pins_scope_and_preserves_every_round(self):
        self.act("approve")
        self.now += timedelta(days=1)
        first = self.drain()
        self.assertEqual(first["status"], "completed")
        self.assertTrue(first["can_extend"])
        original_scope = first["steps"][1]["result"]["scope"]
        self.add_campaign("other", "c", 3)
        for invalid in (1, 31):
            with self.assertRaises(HTTPException):
                self.extend(first, invalid)
        second = self.extend(first, 2)
        self.assertEqual((second["status"], second["round"]), ("waiting_approval", 2))
        self.assertEqual(second["ad_scope"], original_scope)
        self.assertEqual(second["history"][0]["steps"], first["steps"])
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        with self.assertRaises(HTTPException):
            self.extend(first, 3)
        self.act("approve")
        waiting = self.drain()
        self.assertEqual(waiting["status"], "waiting_review")
        self.assertEqual(waiting["steps"][1]["result"]["scope"], original_scope)
        orders = waiting["steps"][0]["result"]
        self.assertEqual((orders["start"], orders["end"]), ("2026-12-17", "2026-12-20"))
        self.assertTrue(waiting["can_extend"])
        third = self.extend(waiting, 3)
        self.assertEqual(third["round"], 3)
        denied = self.act("deny")
        self.now += timedelta(days=4)
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.assertEqual(denied["status"], "denied")
        rounds = {h["round"]: h for h in self.view()["history"]}
        self.assertEqual(set(rounds), {1, 2})
        for index, previous in enumerate((first, waiting), 1):
            self.assertEqual(rounds[index]["days"], previous["days"])
            self.assertEqual(rounds[index]["steps"], previous["steps"])

    def test_policy_revoked(self):
        self.act("approve")
        with self.sessions.begin() as db:
            save_rule(db, "admin", "*", descriptor(None, "query_finance", {}), "deny")
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.assertEqual(self.view()["status"], "blocked")

    def test_expiry_retry(self):
        self.act("approve")
        self.act("pause")
        self.now += timedelta(days=9)
        self.act("resume")
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        self.assertEqual(self.view()["status"], "waiting_approval")
        self.act("approve")
        for _ in range(3):
            claim = plans.claim_step(self.sessions, self.clock)
            plans.finish_step(self.sessions, claim, None, self.clock)
            self.now += plans.LEASE
        self.assertEqual(self.view()["status"], "blocked")
        self.act("retry")
        self.assertTrue(plans.run_once(self.sessions, self.clock))
