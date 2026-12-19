"""成功复查事件与逐版本阅读回执。使用真实 API、隔离数据库和可控执行器。"""
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from app.db.models import Investigation, StoreDaily, StoreMembership
from app.main import create_app
from app.services import business_plans as plans
from tests import test_business_plans as durable, test_task_center as center
from tests.test_business_plans import NOW
from tests.test_task_center import headers

API = "/api/business-reports"


def receipt(item):
    return f"{API}/{item['plan_id']}/{item['version']}/read"


class BusinessReportTests(unittest.TestCase):
    database_url = center.TaskCenterTests.database_url
    propose = center.TaskCenterTests.propose
    setUp = center.TaskCenterTests.setUp

    def listing(self, user="admin", **params):
        return self.client.get(API, headers=headers(user), params=params).raise_for_status().json()

    def mark(self, item, user="admin"):
        return self.client.post(receipt(item), headers=headers(user))

    def approve(self, version=1, when=NOW + timedelta(minutes=1)):
        with self.sessions() as db:
            plans.change(db, "admin", 1, version, "approve", when)

    def execute(self, day=1):
        for _ in range(4):
            self.assertTrue(plans.run_once(self.sessions, lambda: NOW + timedelta(days=day)))

    def complete(self):
        self.approve()
        self.execute()
        item, = self.listing()["items"]
        return item

    def test_login_validation_and_flags(self):
        self.assertEqual(self.client.get(API).status_code, 401)
        self.assertEqual(self.client.post(API + "/1/1/read").status_code, 401)
        self.assertEqual(self.client.post(API + f"/{10**30}/1/read", headers=headers("admin")).status_code, 422)
        for params in ({"page": 0}, {"page_size": 0}, {"page_size": 101}, {"unread_only": "invalid"}):
            self.assertEqual(self.client.get(API, headers=headers("admin"), params=params).status_code, 422)
        for flag in ("ad_reports_enabled", "investigations_enabled"):
            app = create_app(settings=replace(self.settings, **{flag: False}), llm=SimpleNamespace(api_key=""))
            with TestClient(app) as client:
                self.assertEqual(client.get(API, headers=headers("admin")).status_code, 404)
                self.assertEqual(client.post(API + "/1/1/read", headers=headers("admin")).status_code, 404)

    def test_incomplete_snapshot_never_generates_a_result(self):
        self.approve()
        with self.sessions.begin() as db:
            db.execute(delete(StoreDaily).filter_by(store="A", sku="JKT01", day=NOW.date()))
        self.execute()
        with self.sessions() as db:
            waiting = plans.read(db, "admin", 1)
        self.assertEqual(waiting["status"], "waiting_review")
        self.assertFalse(waiting["events"][-1]["detail"]["snapshot"]["complete"])
        self.assertEqual(self.listing()["unread"], 0)
        with self.sessions.begin() as db:
            db.add(StoreDaily(store="A", platform="tmall", day=NOW.date(), sku="JKT01",
                              sales=200, orders=6, ad_spend=10))
        self.assertTrue(plans.run_once(self.sessions, lambda: NOW + timedelta(days=2)))
        item, = self.listing()["items"]
        self.assertEqual(self.mark(dict(item, version=waiting["version"])).status_code, 404)
        self.assertEqual(self.listing()["unread"], 1)

    def test_owner_and_membership_are_required_even_for_existing_receipts(self):
        item = self.complete()
        self.assertEqual(self.listing("operator")["total"], 0)
        self.assertEqual(self.mark(item, "operator").status_code, 404)
        self.assertEqual(self.listing()["unread"], 1)
        self.mark(item).raise_for_status()
        with self.sessions.begin() as db:
            db.execute(update(Investigation).filter_by(id=1).values(sku="changed"))
        self.assertEqual(self.listing()["items"], [])
        self.assertEqual(self.mark(item).status_code, 404)
        with self.sessions.begin() as db:
            db.execute(update(Investigation).filter_by(id=1).values(sku="JKT01"))
            db.execute(delete(StoreMembership).filter_by(store="A", user_id=self.admin_id))
        self.assertEqual(self.listing()["total"], 0)
        self.assertEqual(self.mark(item).status_code, 404)

    def test_two_rounds_late_receipt_does_not_clear_new_result(self):
        first = self.complete()
        with self.sessions() as db:
            second = plans.extend(db, "admin", 1, first["version"], 2, NOW + timedelta(days=1))
        old, = self.listing()["items"]
        self.assertFalse(old["current"])
        self.assertEqual((old["days"], old["round"]), (1, 1))
        durable.DurableTests.add_campaign(self, "acc", "c", 3, offsets=(-2, 1))
        with self.sessions.begin() as db:
            for offset in (-2, 1):
                db.add(StoreDaily(store="A", platform="tmall", day=NOW.date() + timedelta(days=offset),
                                  sku="JKT01", sales=200, orders=10, ad_spend=10))
        self.approve(second["version"], NOW + timedelta(days=1, minutes=1))
        self.execute(day=2)
        page = self.listing(page_size=1)
        self.assertEqual((page["total"], page["unread"]), (2, 2))
        latest, = page["items"]
        self.assertTrue(latest["current"])
        self.assertEqual((latest["days"], latest["round"]), (2, 2))
        self.assertEqual(self.listing(page_size=1, page=2)["items"], [old])
        self.mark(first).raise_for_status()
        unread = self.listing(unread_only=True)
        self.assertEqual((unread["total"], unread["unread"], unread["items"]), (1, 1, [latest]))
        self.assertEqual(self.listing()["total"], 2)
        self.assertEqual(self.listing(page=3, page_size=1)["unread"], 1)

    def test_worker_exit_concurrent_reads_and_server_restart(self):
        self.approve()
        self.url = self.settings.database_url
        self.now = NOW + timedelta(days=1)
        durable.DurableTests.child(self, "while run_once(sessions, clock): pass")
        page = self.listing()
        item, = page["items"]
        self.assertEqual((item["store"], item["sku"], item["case_id"]), ("A", "JKT01", 1))
        self.assertTrue(item["risk"])
        self.assertIn("未保住订单", item["summary"])
        self.assertIn("2026-12-21", item["recommendation"])
        self.assertIn("重新审批", item["recommendation"])
        self.assertIsNone(item["read_at"])
        self.assertNotIn("batch_id", str(page))
        self.assertFalse({"steps", "events", "snapshot", "approval_id", "scope"} & item.keys())
        self.assertEqual(self.listing()["unread"], 1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            times = {r.raise_for_status().json()["read_at"] for r in pool.map(self.mark, [item] * 4)}
        self.assertEqual(len(times), 1)
        for value in [page["as_of"], item["created_at"], *times]:
            self.assertEqual(datetime.fromisoformat(value).utcoffset(), timedelta(0))
        with self.sessions.begin() as db:
            case = db.get(Investigation, 1)
            self.assertEqual((case.status, case.version), ("processing", 1))
            self.assertEqual(plans.read(db, "admin", 1)["version"], item["version"])
            case.status = "completed"
        app = create_app(settings=self.settings, llm=SimpleNamespace(api_key=""))
        with patch("app.main.serve_plans", new=lambda sessions, stop: stop.wait()), TestClient(app) as client:
            reopened = client.get(API, headers=headers("admin")).raise_for_status().json()
            self.assertEqual(reopened["unread"], 0)
            action = reopened["items"][0]["recommendation"]
            self.assertIn("重新打开调查", action)
            self.assertEqual(reopened["items"], [dict(item, read_at=times.pop(), recommendation=action)])
