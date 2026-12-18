"""隔离的文件库，覆盖巡检重算、应用重启与并发 HTTP 请求。"""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import URL, delete, select, update

from app.auth.security import create_access_token
from app.db.models import (
    AlertTask,
    CaseEvent,
    EvidenceSnapshot,
    Investigation,
    StoreDaily,
    StoreMembership,
    User,
)
from app.env import Settings
from app.main import create_app
from app.services.daily_analysis import run_daily_analysis

API = "/api/investigations"
DAY = date(2026, 12, 18)


def _headers(username):
    token = create_access_token(data={"sub": username})
    return {"Authorization": f"Bearer {token}"}


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = Settings(
            database_url=URL.create("sqlite", database=str(Path(folder) / "cases.db")),
            scheduler_enabled=False,
        )
        self.app = self._app()
        self.admin = _headers("admin")
        self.operator = _headers("operator")
        with self.app.state.sessions.begin() as db:
            admin = db.scalar(select(User).where(User.username == "admin"))
            operator = User(username="operator", hashed_password="unused")
            db.add(operator)
            db.flush()
            for user, store, stock in [(admin, "A", 0), (operator, "B", 40)]:
                db.add(StoreMembership(user_id=user.id, store=store, platform="tmall"))
                for offset in range(3):
                    db.add(StoreDaily(
                        day=DAY - timedelta(days=offset), store=store,
                        sku="shared", platform="tmall", units=10, stock=stock,
                    ))
            db.flush()
            run_daily_analysis(db, DAY)
            db.flush()
            self.signals = {
                row.store: dict(alert_id=row.id, store=row.store, sku=row.sku,
                                date=row.date.isoformat(), alert_type=row.alert_type)
                for row in db.scalars(select(AlertTask))
            }
        self.assertEqual(set(self.signals), {"A", "B"})

    def _app(self):
        return create_app(settings=self.settings, llm=SimpleNamespace(api_key=""))

    def _open(self, client, store="A"):
        headers = self.admin if store == "A" else self.operator
        response = client.post(API, json=self.signals[store], headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_isolation_and_revocation_even_for_admin(self):
        with TestClient(self.app) as client:
            path = API + "/signals"
            params = {"day": DAY.isoformat(), "store": "A"}
            self.assertEqual(client.get(path, params=params, headers=self.admin).json(), [self.signals["A"]])
            self.assertEqual(client.get(path, params=params, headers=self.operator).status_code, 404)
            self.assertEqual(client.get(API).status_code, 401)
            a = self._open(client)
            b = self._open(client, "B")
            self.assertNotEqual(a["id"], b["id"])
            self.assertEqual(a["evidence"]["rule_context"]["observed"], 0)
            self.assertEqual(b["evidence"]["rule_context"]["observed"], 4)
            self.assertEqual([x["id"] for x in client.get(API, headers=self.admin).json()], [a["id"]])
            self.assertEqual(client.get(API, params={"store": "B"}, headers=self.admin).json(), [])

            def denied(store, case):
                path = f"{API}/{case['id']}"
                post = client.post(API, headers=self.admin, json=self.signals[store])
                self.assertEqual(post.status_code, 404)
                self.assertEqual(client.get(path, headers=self.admin).status_code, 404)
                patch = client.patch(path, headers=self.admin, json={"version": 1, "status": "ignored"})
                self.assertEqual(patch.status_code, 404)

            denied("B", b)
            with self.app.state.sessions.begin() as db:
                db.execute(delete(StoreMembership).where(StoreMembership.store == "A"))
            denied("A", a)
            self.assertEqual(client.get(API, headers=self.admin).json(), [])

    def test_feature_rollback_keeps_alerts_and_case_history(self):
        with TestClient(self.app) as client:
            info = client.get("/api/status", headers=self.admin).json()
            self.assertTrue(info["investigations_enabled"])
            self.assertEqual(info["investigation_stores"], ["A"])
            case = self._open(client)
            path = f"{API}/{case['id']}"
            saved = client.patch(path, headers=self.admin, json={"version": 1, "status": "needs_data"})
            self.assertEqual(saved.status_code, 200)
        disabled = replace(self.settings, investigations_enabled=False)
        with TestClient(create_app(settings=disabled, llm=SimpleNamespace(api_key=""))) as client:
            info = client.get("/api/status", headers=self.admin).json()
            self.assertFalse(info["investigations_enabled"])
            self.assertEqual(info["investigation_stores"], [])
            self.assertEqual(client.get(path, headers=self.admin).status_code, 404)
            self.assertEqual(client.get("/alerts", headers=self.admin).status_code, 200)
        self.app = self._app()
        with TestClient(self.app) as client:
            self.assertEqual(client.get(path, headers=self.admin).json(), saved.json())

    def test_platform_change_quarantines_even_existing_cases(self):
        with TestClient(self.app) as client:
            case = self._open(client)
            path = f"{API}/{case['id']}"
            for mixed in (True, False):
                with self.subTest(mixed=mixed), self.app.state.sessions.begin() as db:
                    rows = update(StoreDaily).where(StoreDaily.store == "A")
                    if mixed:
                        rows = rows.where(StoreDaily.day == DAY - timedelta(days=1))
                    db.execute(rows.values(platform="jd"))
                self.assertEqual(client.get(API, headers=self.admin).json(), [])
                self.assertEqual(client.get(path, headers=self.admin).status_code, 404)
                response = client.post(API, json=self.signals["A"], headers=self.admin)
                self.assertEqual(response.status_code, 404)

    def test_snapshot_excludes_unrelated_context_and_agent_output(self):
        with TestClient(self.app) as client:
            with self.app.state.sessions.begin() as db:
                row = db.get(AlertTask, self.signals["A"]["alert_id"])
                row.rule_context = {**row.rule_context, "raw": "private-review"}
                row.agent_result = {"debug": "private-result"}
            case = self._open(client)
            self.assertNotIn("private-review", str(case))
            self.assertNotIn("private-result", str(case))
            self.assertEqual(case["evidence"]["rule_context"]["baseline"], 7)

    def test_recalculation_deletion_restart_and_signal_reappearance(self):
        def recalculate(stock):
            with self.app.state.sessions.begin() as db:
                db.execute(update(StoreDaily).where(
                    StoreDaily.store == "A", StoreDaily.day == DAY,
                ).values(stock=stock))
                run_daily_analysis(db, DAY)

        with TestClient(self.app) as client:
            original = self._open(client)
            self.assertEqual(original["evidence"]["severity"], "high")
            recalculate(50)
            with self.app.state.sessions() as db:
                self.assertEqual(db.get(AlertTask, self.signals["A"]["alert_id"]).severity, "medium")
            self.assertEqual(self._open(client), original)
            recalculate(100)
            with self.app.state.sessions() as db:
                self.assertIsNone(db.get(AlertTask, self.signals["A"]["alert_id"]))
        self.app = self._app()
        with TestClient(self.app) as client:
            path = f"{API}/{original['id']}"
            self.assertEqual(client.get(path, headers=self.admin).json(), original)
            recalculate(50)
            with self.app.state.sessions() as db:
                alert = db.scalar(select(AlertTask).where(AlertTask.store == "A"))
                self.signals["A"]["alert_id"] = alert.id
            self.assertEqual(self._open(client), original)

    def test_creation_requires_matching_daily_row_and_server_owned_evidence(self):
        with TestClient(self.app) as client:
            forged = {**self.signals["A"], "owner": "operator", "evidence": {"reason": "forged"}}
            self.assertEqual(client.post(API, json=forged, headers=self.admin).status_code, 422)
            with self.app.state.sessions.begin() as db:
                db.execute(delete(StoreDaily).where(StoreDaily.store == "A", StoreDaily.day == DAY))
            info = client.get("/api/status", headers=self.admin).json()
            self.assertEqual(info["investigation_stores"], ["A"])
            response = client.post(API, json=self.signals["A"], headers=self.admin)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(client.get(API, headers=self.admin).json(), [])

    def test_stale_alert_identity_is_not_accepted(self):
        with TestClient(self.app) as client:
            for field, value in [
                ("alert_id", self.signals["B"]["alert_id"]), ("date", "2026-12-17"),
                ("sku", "different"), ("alert_type", "conversion"),
            ]:
                with self.subTest(field=field):
                    payload = {**self.signals["A"], field: value}
                    self.assertEqual(client.post(API, json=payload, headers=self.admin).status_code, 404)
            self.assertEqual(client.get(API, headers=self.admin).json(), [])

    def test_state_history_and_explicit_reopen(self):
        with TestClient(self.app) as client:
            case = self._open(client)
            path = f"{API}/{case['id']}"
            self.assertEqual(case["owner"], "admin")
            self.assertEqual((case["version"], case["status"]), (1, "processing"))

            def change(version, status, expected=200):
                response = client.patch(path, headers=self.admin, json={"version": version, "status": status})
                self.assertEqual(response.status_code, expected, response.text)
                return response.json()

            self.assertEqual(change(1, "processing"), case)
            change(1, "needs_data")
            change(1, "ignored", 409)
            closed = change(2, "completed")
            self.assertEqual(self._open(client), closed)
            change(3, "needs_data", 409)
            change(3, "processing")
            change(4, "ignored")
            reopened = change(5, "processing")
            self.assertEqual(reopened["evidence"], case["evidence"])
            expected = ["processing", "needs_data", "completed", "processing", "ignored", "processing"]
            self.assertEqual(
                [(e["version"], e["status"], e["actor"]) for e in reopened["events"]],
                [(v, status, "admin") for v, status in enumerate(expected, 1)],
            )

    def test_concurrent_create_and_compare_and_swap(self):
        with TestClient(self.app) as client, ThreadPoolExecutor(max_workers=2) as pool:
            barrier = Barrier(2, timeout=10)

            def create(_):
                barrier.wait()
                return self._open(client)

            first, second = pool.map(create, range(2))
            self.assertEqual(first, second)
            path = f"{API}/{first['id']}"

            def change(status):
                barrier.wait()
                return client.patch(path, headers=self.admin, json={"version": 1, "status": status})

            results = list(pool.map(change, ["needs_data", "ignored"]))
            self.assertCountEqual([r.status_code for r in results], [200, 409])
            winner = next(r.json() for r in results if r.status_code == 200)
            self.assertEqual(winner["version"], 2)
            self.assertEqual(client.get(path, headers=self.admin).json(), winner)
            with self.app.state.sessions() as db:
                self.assertEqual(db.query(Investigation).count(), 1)
                self.assertEqual(db.query(EvidenceSnapshot).count(), 1)
                self.assertEqual(db.query(CaseEvent).count(), 2)
