"""任务中心使用真实 HTTP、隔离库和可控时钟，后台执行由测试逐步推进。"""
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import URL, delete, select, update

from app.auth.security import create_access_token
from app.db.models import Investigation, StoreDaily, StoreMembership, User
from app.env import Settings
from app.main import create_app
from app.services import business_plans as plans
from tests.test_business_plans import NOW, seed

API = "/api/business-tasks"


def headers(username):
    token = create_access_token(data={"sub": username})
    return {"Authorization": f"Bearer {token}"}


class TaskCenterTests(unittest.TestCase):
    def database_url(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        return URL.create("sqlite", database=str(Path(folder) / "center.db"))

    def setUp(self):
        self.settings = Settings(database_url=self.database_url(), scheduler_enabled=False,
                                 investigations_enabled=True, ad_reports_enabled=True)
        app = create_app(settings=self.settings, llm=SimpleNamespace(api_key=""))
        self.sessions = app.state.sessions
        with patch("app.main.serve_plans", new=lambda sessions, stop: stop.wait()):
            self.client = self.enterContext(TestClient(app))
        with self.sessions.begin() as db:
            seed(db)
            operator = User(username="operator", hashed_password="unused")
            db.add(operator)
            db.flush()
            admin = db.scalar(select(User).filter_by(username="admin"))
            self.admin_id = admin.id
            db.add(StoreMembership(store="A", platform="tmall", user_id=operator.id))
            db.add(StoreMembership(store="北区", platform="tmall", user_id=admin.id))
            for case_id, store, sku in [(11, "A", "AB_CD"), (12, "北区", "ABXCD")]:
                db.add(StoreDaily(store=store, platform="tmall", day=NOW.date(), sku=sku))
                db.add(Investigation(id=case_id, store=store, platform="tmall", date=NOW.date(),
                                     sku=sku, alert_type="refund", owner="admin", status="needs_data",
                                     version=1, created_at=NOW, updated_at=NOW))
        self.propose(1, "核对订单")

    def propose(self, case_id, goal, user="admin"):
        with self.sessions() as db, patch.object(plans, "utc_now", return_value=NOW + timedelta(seconds=case_id)):
            return plans.propose(db, user, case_id, goal, 1, plans.DEFAULT_STEPS)

    def listing(self, user="admin", **params):
        return self.client.get(API, headers=headers(user), params=params).raise_for_status().json()

    def test_login_flags_and_query_validation(self):
        self.assertEqual(self.client.get(API).status_code, 401)
        for params in ({"status": "invalid"}, {"page": 0}, {"page_size": -1}, {"page_size": 101},
                       {"q": "x" * 129}, {"page": 1_000_001}, {"store": "x" * 101}):
            self.assertEqual(self.client.get(API, headers=headers("admin"), params=params).status_code, 422)
        for flag in ("ad_reports_enabled", "investigations_enabled"):
            app = create_app(settings=replace(self.settings, **{flag: False}), llm=SimpleNamespace(api_key=""))
            with TestClient(app) as client:
                self.assertEqual(client.get(API, headers=headers("admin")).status_code, 404)

    def test_owner_and_store_revocation_even_for_admin(self):
        self.propose(1, "同店其他成员的目标", "operator")
        self.propose(12, "异店目标")
        self.assertEqual(self.listing()["total"], 2)
        self.assertEqual(self.client.get(API + "/attention", headers=headers("admin")).json(), {"attention": 2})
        self.assertEqual(self.client.get(API + "/attention", headers=headers("operator")).json(), {"attention": 1})
        self.assertEqual(self.listing(q="其他成员")["counts"]["all"], 0)
        own = self.listing("operator")
        self.assertEqual(own["stores"], ["A"])
        self.assertEqual([item["goal"] for item in own["items"]], ["同店其他成员的目标"])
        self.assertEqual(self.listing("operator", store="北区")["items"], [])
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership).filter_by(store="A", user_id=self.admin_id))
        remaining = self.listing()
        self.assertEqual(remaining["stores"], ["北区"])
        self.assertEqual(remaining["counts"]["all"], 1)
        self.assertEqual([i["case_id"] for i in remaining["items"]], [12])
        with self.sessions.begin() as db:
            db.execute(update(StoreDaily).filter_by(store="北区").values(platform="jd"))
        empty = self.listing()
        self.assertEqual(self.client.get(API + "/attention", headers=headers("admin")).json(), {"attention": 0})
        self.assertEqual((empty["items"], empty["stores"], empty["counts"]["attention"]), ([], [], 0))

    def test_pagination_literal_search_and_counts_before_status(self):
        self.propose(11, "核对费用 10%")
        self.propose(12, "核对费用 100")
        with self.sessions() as db:
            plans.change(db, "admin", 12, 1, "deny", NOW + timedelta(minutes=1))
        first = self.listing(page_size=1)
        self.assertEqual((first["total"], first["page"], first["page_size"]), (3, 1, 1))
        self.assertEqual(first["items"][0]["case_id"], 11)
        self.assertEqual(first["items"][0]["case_status"], "needs_data")
        self.assertEqual(self.listing(page=2, page_size=1)["items"][0]["case_id"], 1)
        self.assertEqual(self.listing(page=3, page_size=1)["items"][0]["case_id"], 12)
        filtered = self.listing(q="费用", status="attention")
        self.assertEqual(filtered["total"], 1)
        for key, value in {"all": 2, "attention": 1, "waiting_approval": 1, "denied": 1,
                           "active": 0, "stopped": 1}.items():
            self.assertEqual(filtered["counts"][key], value, key)
        self.assertEqual(self.listing(store="A", status="stopped")["counts"]["all"], 2)
        for term, case_id in (("#1", 1), ("JK", 1), ("_", 11), ("%", 11), ("北区", 12)):
            with self.subTest(query=term):
                self.assertEqual([item["case_id"] for item in self.listing(q=term)["items"]], [case_id])

    def test_running_lease_is_not_a_review_and_pause_requires_attention(self):
        with self.sessions() as db:
            plans.change(db, "admin", 1, 1, "approve", NOW + timedelta(minutes=1))
        claim = plans.claim_step(self.sessions, lambda: NOW + timedelta(minutes=2))
        running, = self.listing(status="active")["items"]
        self.assertEqual((running["status"], running["version"]), ("running", claim.version))
        self.assertIsNone(running["wake_at"])
        with self.sessions() as db:
            plans.change(db, "admin", 1, running["version"], "pause", NOW + timedelta(minutes=3))
        paused, = self.listing(status="attention")["items"]
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(self.listing(status="active")["total"], 0)
        with self.sessions() as db:
            plans.change(db, "admin", 1, paused["version"], "resume", NOW + timedelta(minutes=4))
        self.assertEqual(self.listing(status="ready")["total"], 1)
        self.assertEqual(self.listing(status="attention")["total"], 0)

    def test_execution_review_and_extension_only_expose_summary(self):
        initial, = self.listing(status="waiting_approval")["items"]
        self.assertTrue(initial["attention"])
        self.assertEqual(initial["current_tool"], "orders")
        with self.sessions() as db:
            plans.change(db, "admin", 1, initial["version"], "approve", NOW + timedelta(minutes=1))
        self.assertEqual(self.listing(status="active")["total"], 1)
        for _ in range(3):
            self.assertTrue(plans.run_once(self.sessions, lambda: NOW + timedelta(hours=1)))
        waiting, = self.listing(status="waiting_review")["items"]
        self.assertEqual((waiting["completed_steps"], waiting["current_tool"]), (3, "review"))
        self.assertIsNotNone(waiting["wake_at"])
        self.assertFalse(waiting["attention"])
        self.assertTrue(plans.run_once(self.sessions, lambda: NOW + timedelta(days=1)))
        listing = self.listing(status="completed")
        item, = listing["items"]
        self.assertEqual((item["completed_steps"], item["case_status"]), (4, "processing"))
        self.assertEqual((item["account"], item["campaign"]), ("acc", "c"))
        self.assertIn("未保住订单", item["summary"])
        self.assertIsNone(item["wake_at"])
        for value in (listing["as_of"], item["updated_at"]):
            self.assertEqual(datetime.fromisoformat(value).utcoffset(), timedelta(0))
        self.assertFalse({"steps", "events", "history", "scope", "approval_id", "candidates"} & item.keys())
        self.assertNotIn("batch_id", str(listing))
        with self.sessions() as db:
            plans.extend(db, "admin", 1, item["version"], 2, NOW + timedelta(days=1))
        new, = self.listing(status="attention")["items"]
        self.assertEqual((new["round"], new["days"], new["completed_steps"]), (2, 2, 0))
        self.assertIsNone(new["summary"])
        self.assertEqual(self.listing(status="completed")["total"], 0)
