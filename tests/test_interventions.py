"""只展示当前需要介入的事件，验证授权、恢复及与复查回执的独立性。"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.models import StoreMembership
from app.main import create_app
from app.services import business_plans as plans
from app.services.tool_policy import descriptor, save_rule
from tests import test_business_plans as durable, test_task_center as center
from tests.test_business_plans import NOW
from tests.test_business_reports import receipt
from tests.test_task_center import headers

API = "/api/business-interventions"


class InterventionTests(unittest.TestCase):
    database_url = center.TaskCenterTests.database_url
    propose = center.TaskCenterTests.propose

    def setUp(self):
        center.TaskCenterTests.setUp(self)
        self.now = NOW + timedelta(minutes=1)
        self.enterContext(patch("app.services.interventions.utc_now", self.clock))
        self.enterContext(patch("app.services.business_plans.utc_now", self.clock))
        self.enterContext(patch("app.services.task_center.utc_now", self.clock))

    def clock(self):
        return self.now

    def listing(self, user="admin", **params):
        return self.client.get(API, headers=headers(user), params=params).raise_for_status().json()

    def change(self, action, version=1):
        with self.sessions() as db:
            return plans.change(db, "admin", 1, version, action, self.now)

    def current(self, kind):
        page = self.listing()
        self.assertEqual(page["total"], 1)
        item, = page["items"]
        self.assertEqual((item["kind"], item["case_id"], item["sku"]), (kind, 1, "JKT01"))
        self.assertTrue(all(item[key] for key in ("title", "reason", "action")))
        self.assertEqual(datetime.fromisoformat(item["created_at"]).utcoffset(), timedelta(0))
        self.assertFalse({"steps", "events", "approval_id", "candidates", "snapshot"} & item.keys())
        self.assertEqual(self.listing()["items"], [item])
        return item

    def test_pending_expiry_pagination_and_owner_visibility(self):
        self.assertEqual(self.client.get(API).status_code, 401)
        for params in ({"page": 0}, {"page_size": 0}, {"page_size": 101}):
            self.assertEqual(self.client.get(API, headers=headers("admin"), params=params).status_code, 422)
        self.propose(12, "异店审批")
        self.assertEqual(self.listing()["total"], 0)
        self.now += timedelta(days=1)
        first = self.listing(page_size=1)
        self.assertEqual((first["total"], first["page"], first["page_size"]), (2, 1, 1))
        second = self.listing(page=2, page_size=1)
        self.assertEqual({first["items"][0]["case_id"], second["items"][0]["case_id"]}, {1, 12})
        self.assertEqual(self.listing(page=3, page_size=1)["total"], 2)
        self.assertEqual(self.listing("operator")["total"], 0)
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership).filter_by(store="北区", user_id=self.admin_id))
        self.assertEqual(self.current("expired")["version"], 1)
        fresh = self.change("approve")
        self.assertEqual(fresh["status"], "waiting_approval")
        self.assertEqual(self.current("expired")["version"], fresh["version"])
        self.change("approve", fresh["version"])
        self.assertEqual(self.listing()["total"], 0)

    def test_expired_grant_requires_new_approval(self):
        self.change("approve")
        self.now += timedelta(days=9)
        self.assertIsNone(plans.claim_step(self.sessions, self.clock))
        expired = self.current("expired")
        self.assertIsNone(plans.claim_step(self.sessions, self.clock))
        self.assertEqual(self.current("expired"), expired)
        self.change("deny", expired["version"])
        self.assertEqual(self.listing()["items"], [])

    def test_renew_is_never_approval(self):
        path = "/api/investigations/1/plan"
        def renew(version):
            return self.client.post(path + "/action", headers=headers("admin"),
                                    json={"action": "renew", "version": version})

        self.assertEqual(renew(1).status_code, 409)
        self.now += timedelta(days=1)
        tasks = self.client.get("/api/business-tasks", headers=headers("admin")).raise_for_status().json()
        self.assertTrue(tasks["items"][0]["approval_expired"])
        expired = self.client.get(path, headers=headers("admin")).raise_for_status().json()
        self.assertIn("renew", expired["actions"])
        self.assertNotIn("approve", expired["actions"])
        fresh = renew(1).raise_for_status().json()
        self.assertEqual(fresh["status"], "waiting_approval")
        self.assertIn("approve", fresh["actions"])
        tasks = self.client.get("/api/business-tasks", headers=headers("admin")).raise_for_status().json()
        self.assertFalse(tasks["items"][0]["approval_expired"])
        self.assertEqual(renew(1).status_code, 409)
        self.assertIsNone(plans.claim_step(self.sessions, self.clock))
        self.current("expired")
        self.change("approve", fresh["version"])
        self.assertEqual(self.listing()["total"], 0)

    def test_scope_selection_removes_intervention_but_requires_approval(self):
        durable.DurableTests.add_campaign(self, "other", "second", 3)
        self.change("approve")
        for _ in range(2):
            self.assertTrue(plans.run_once(self.sessions, self.clock))
        item = self.current("scope")
        self.assertEqual(self.client.post(receipt(item), headers=headers("admin")).status_code, 404)
        with self.sessions() as db:
            choice = plans.read(db, "admin", 1)["candidates"][0]["id"]
            selected = plans.select_scope(db, "admin", 1, item["version"], choice, self.now)
        self.assertEqual(selected["status"], "waiting_approval")
        self.assertEqual(self.listing()["total"], 0)
        self.assertIsNone(plans.claim_step(self.sessions, self.clock))

    def test_failed_round_retry_and_stale_claim_do_not_affect_receipts(self):
        self.change("approve")
        self.now += timedelta(days=1)
        for _ in range(4):
            self.assertTrue(plans.run_once(self.sessions, self.clock))
        reports = "/api/business-reports"
        first, = self.client.get(reports, headers=headers("admin")).json()["items"]
        with self.sessions() as db:
            second = plans.extend(db, "admin", 1, first["version"], 2, self.now)
        self.change("approve", second["version"])
        for _ in range(plans.LIMIT):
            self.assertEqual(self.listing()["total"], 0)
            claim = plans.claim_step(self.sessions, self.clock)
            self.assertFalse(plans.finish_step(self.sessions, claim, None, self.clock))
            self.now += plans.LEASE
        failure = self.current("failure")
        self.assertEqual(failure["round"], 2)
        self.assertEqual(self.client.get(reports, headers=headers("admin")).json()["unread"], 1)
        self.client.post(receipt(first), headers=headers("admin")).raise_for_status()
        self.assertEqual(self.current("failure"), failure)
        self.change("retry", failure["version"])
        self.assertFalse(plans.finish_step(self.sessions, claim, None, self.clock))
        self.assertTrue(plans.run_once(self.sessions, self.clock))
        self.assertEqual(self.listing()["total"], 0)
        self.assertEqual(self.client.get(reports, headers=headers("admin")).json()["unread"], 0)

    def test_repeated_lease_loss_and_permission_revocation(self):
        self.change("approve")
        for _ in range(plans.LIMIT):
            self.assertIsNotNone(plans.claim_step(self.sessions, self.clock))
            self.now += plans.LEASE
        self.assertIsNone(plans.claim_step(self.sessions, self.clock))
        self.current("failure")
        with self.sessions.begin() as db:
            db.execute(delete(StoreMembership).filter_by(store="A", user_id=self.admin_id))
        self.assertEqual(self.listing()["total"], 0)

    def test_access_block_survives_restart_and_clears_on_cancel(self):
        self.change("approve")
        with self.sessions.begin() as db:
            save_rule(db, "admin", "*", descriptor(None, "query_finance", {}), "deny")
        self.assertFalse(plans.run_once(self.sessions, self.clock))
        item = self.current("access")
        app = create_app(settings=self.settings, llm=SimpleNamespace(api_key=""))
        with patch("app.main.serve_plans", new=lambda sessions, stop: stop.wait()), TestClient(app) as client:
            page = client.get(API, headers=headers("admin")).raise_for_status().json()
            self.assertEqual(page["items"], [item])
        self.change("cancel", item["version"])
        self.assertEqual(self.listing()["total"], 0)
