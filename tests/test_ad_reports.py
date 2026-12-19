"""M2 模拟 CSV 契约：通过 HTTP 验证预览、授权、版本与整批原子性。"""

import csv
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import URL, delete, select, update

from app.auth.security import create_access_token
from app.db.models import AdFact, AdImport, StoreDaily, StoreMembership, User, utc_now
from app.db.session import build_session_factory
from app.env import Settings
from app.main import create_app

API = "/api/ad-reports"
ROW = dict(
    store="A", account="acc1", site="CN", timezone="Asia/Shanghai", day="2026-12-10",
    campaign="c1", ad_type="SP", window_days=7, currency="CNY", level="campaign",
    object_id="c1", as_of="2026-12-11T00:00:00Z", spend="10.01",
    attributed_sales="50.02", clicks=10, orders=2,
)
LATER = "2026-12-12T00:00:00Z"
LATEST = "2026-12-13T00:00:00Z"


def _csv(*changes):
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(ROW))
    writer.writeheader()
    for change in changes:
        writer.writerow({**ROW, **change})
    return buffer.getvalue().encode()


def _auth(username):
    token = create_access_token(data={"sub": username})
    return {"Authorization": f"Bearer {token}"}


class AdReportTests(unittest.TestCase):
    def database_url(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        return URL.create("sqlite", database=str(Path(folder) / "reports.db"))

    def setUp(self):
        settings = Settings(
            database_url=self.database_url(),
            scheduler_enabled=False, ad_reports_enabled=True,
        )
        self.settings = settings
        self.app = create_app(settings=settings, llm=SimpleNamespace(api_key=""))
        self.client = self.enterContext(TestClient(self.app))
        self.admin = _auth("admin")
        self.operator = _auth("operator")
        with self.app.state.sessions.begin() as db:
            admin = db.scalar(select(User).where(User.username == "admin"))
            operator = User(username="operator", hashed_password="unused")
            db.add(operator)
            db.flush()
            self.admin_id = admin.id
            for store in ("A", "B"):
                db.add(StoreDaily(store=store, day=date.fromisoformat(ROW["day"]), sku="sku", platform="tmall"))
                db.add(StoreMembership(user_id=operator.id, store=store, platform="tmall"))
            db.add(StoreMembership(user_id=admin.id, store="A", platform="tmall"))

    def _upload(self, content, user=None, expected=200):
        response = self.client.post(
            f"{API}/preview", headers=user or self.admin,
            files={"file": ("sample.csv", content, "text/csv")},
        )
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def _preview(self, *changes, **kwargs):
        return self._upload(_csv(*changes), **kwargs)

    def _confirm(self, preview, user=None, expected=200):
        response = self.client.post(
            f"{API}/confirm", headers=user or self.admin, json={"preview_id": preview["preview_id"]},
        )
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def _history(self, store="A", user=None, expected=200):
        response = self.client.get(f"{API}/history", params={"store": store}, headers=user or self.admin)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json()

    def test_expired_preview_and_site_timezone_drift(self):
        expired = self._preview({})
        with self.app.state.sessions.begin() as db:
            db.get(AdImport, expired["preview_id"]).created_at = utc_now() - timedelta(hours=1)
        self._confirm(expired, expected=409)
        self.assertEqual(self._history(), [])
        self._confirm(self._preview({}))
        self._preview(dict(timezone="UTC", account="acc2"), expected=409)
        self.assertEqual(len(self._history()), 1)

    def test_feature_rollback_preserves_history(self):
        saved = self._confirm(self._preview({}))
        with TestClient(create_app(settings=replace(self.settings, ad_reports_enabled=False),
                                   llm=SimpleNamespace(api_key=""))) as disabled:
            self.assertEqual(disabled.get(f"{API}/history?store=A", headers=self.admin).status_code, 404)
            self.assertEqual(disabled.get("/api/investigations", headers=self.admin).status_code, 200)
        self.assertEqual(self._confirm(saved), saved)
        self.assertEqual(len(self._history()), 1)

    def test_existing_daily_data_survives_additive_migration_and_rollback(self):
        url = self.database_url()
        sessions = build_session_factory(url)
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        StoreDaily.__table__.create(engine)
        with sessions.begin() as db:
            db.add(StoreDaily(store="legacy", day=date(2026, 12, 1), sku="x", sales=Decimal("3.01")))
        for enabled in (True, False, True):
            settings = replace(self.settings, database_url=url, ad_reports_enabled=enabled)
            app = create_app(settings=settings, llm=SimpleNamespace(api_key=""))
            with TestClient(app), sessions() as db:
                self.assertEqual(db.scalar(select(StoreDaily.sales)), Decimal("3.01"))
                self.assertIsNone(db.scalar(select(AdFact)))
                self.assertIsNone(db.scalar(select(AdImport)))

    def test_immutable_preview_and_decimal_round_trip(self):
        preview = self._preview(dict(spend="9999999999999.99", attributed_sales="0"))
        payload = {"preview_id": preview["preview_id"], "rows": [dict(spend="1")]}
        response = self.client.post(f"{API}/confirm", headers=self.admin, json=payload)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self._history(), [])
        self._confirm(preview)
        current, = self._history()
        self.assertEqual(current["spend"], "9999999999999.99")
        self.assertEqual(current["attributed_sales"], "0.00")

    def test_template_and_preview_before_write(self):
        response = self.client.get(f"{API}/template", headers=self.admin)
        self.assertEqual(response.status_code, 200)
        reader = csv.DictReader(StringIO(response.content.decode("utf-8-sig")))
        self.assertCountEqual(reader.fieldnames, ROW)
        self.assertTrue(list(reader))
        preview = self._preview({})
        self.assertEqual(preview["store"], "A")
        self.assertTrue(preview["digest"])
        self.assertTrue(preview["preview_id"])
        self.assertEqual(self._history(), [])
        row, = preview["rows"]
        self.assertEqual((row["line"], row["action"], row["revision"]), (2, "new", 1))
        saved = self._confirm(preview)
        self.assertEqual(self._confirm(preview), saved)
        repeated = self._preview({})
        self.assertEqual(preview["digest"], repeated["digest"])
        self.assertEqual(repeated["rows"][0]["action"], "duplicate")
        self._confirm(repeated)
        current, = self._history()
        self.assertTrue(current["current"])
        self.assertEqual(current["batch_id"], preview["preview_id"])
        self.assertEqual(current["digest"], preview["digest"])
        self.assertEqual((current["actor"], current["line"]), ("admin", 2))
        self.assertEqual(Decimal(str(current["spend"])), Decimal("10.01"))

    def test_same_file_duplicate_line_numbers_and_site_midnight(self):
        midnight = dict(as_of="2026-12-09T16:00:00Z")
        preview = self._preview(midnight, midnight)
        self.assertEqual([(r["line"], r["action"]) for r in preview["rows"]],
                         [(2, "new"), (3, "duplicate")])
        self._confirm(preview)
        self.assertEqual(len(self._history()), 1)
        error = self._preview({}, dict(account="acc2", as_of="2026-12-09T15:59:59Z"), expected=422)
        self.assertIn("3", str(error["detail"]))
        self.assertIn("as_of", str(error["detail"]))

    def test_business_dimensions_do_not_merge(self):
        variants = [
            {}, dict(account="acc2"), dict(site="HK"), dict(day="2026-12-09"),
            dict(campaign="c2", object_id="c2"), dict(ad_type="SB"),
            dict(window_days=14), dict(currency="USD"),
            dict(level="product"), dict(level="product", object_id="sku2"),
        ]
        preview = self._preview(*variants)
        self.assertEqual([r["action"] for r in preview["rows"]], ["new"] * len(variants))
        self._confirm(preview)
        history = self._history()
        self.assertEqual(len(history), len(variants))
        self.assertTrue(all(r["current"] and r["revision"] == 1 for r in history))
        self._confirm(self._preview(*variants))
        self.assertEqual(self._history(), history)

    def test_revision_watermark_and_late_data(self):
        self._confirm(self._preview({}))
        for revision, change in enumerate([
            dict(as_of=LATER, attributed_sales="99.93"),
            dict(as_of=LATEST, attributed_sales="99.93"),
        ], start=2):
            preview = self._preview(change)
            row, = preview["rows"]
            self.assertEqual((row["action"], row["revision"]), ("revision", revision))
            self._confirm(preview)
        before = self._history()
        self.assertCountEqual([(r["revision"], r["current"]) for r in before],
                              [(1, False), (2, False), (3, True)])
        latest, = [r for r in before if r["current"]]
        self.assertEqual(Decimal(str(latest["attributed_sales"])), Decimal("99.93"))
        late = self._preview(dict(as_of="2026-12-12T12:00:00Z", attributed_sales="12.00"))
        self.assertEqual(late["rows"][0]["action"], "stale")
        self._confirm(late)
        self.assertEqual(self._history(), before)

    def test_bad_rows_and_conflicts_are_atomic(self):
        for bad in [
            dict(store="B"), dict(timezone="Bad/Zone"), dict(day="2026-02-30"),
            dict(as_of="2026-12-08T00:00:00Z"), dict(as_of="2026-12-11T00:00:00"),
            dict(currency="cny"), dict(window_days=0), dict(window_days=91),
            dict(level="unknown"), dict(object_id="different"),
            dict(spend="-0.01"), dict(spend="1.001"), dict(attributed_sales="NaN"),
            dict(clicks=-1), dict(orders="1.5"), dict(account=""),
        ]:
            with self.subTest(bad=bad):
                self._preview({}, {"account": "acc2", **bad}, user=self.operator, expected=422)
        self._upload(_csv({}).replace(b"orders", b"wrong_header"), expected=422)
        self._preview({}, dict(clicks=999), expected=422)
        self.assertEqual(self._history(), [])
        self._confirm(self._preview({}))
        self._preview(dict(account="acc2"), dict(clicks=999), expected=409)
        only, = self._history()
        self.assertEqual(only["clicks"], 10)

    def test_store_scope_preview_owner_and_membership_revocation(self):
        self.assertEqual(self.client.get(f"{API}/history?store=A").status_code, 401)
        self._preview(dict(store="B"), expected=404)
        b = self._preview(dict(store="B", spend="90.00"), user=self.operator)
        self._confirm(b, user=self.operator)
        self._history(store="B", expected=404)
        a = self._preview({})
        self._confirm(a, user=self.operator, expected=404)
        self.assertEqual(self._history(), [])
        self._confirm(a)
        self.assertEqual(len(self._history(user=self.operator)), 1)
        other, = self._history("B", self.operator)
        self.assertEqual(Decimal(str(other["spend"])), Decimal("90.00"))
        pending = self._preview(dict(as_of=LATER))
        with self.app.state.sessions.begin() as db:
            db.execute(delete(StoreMembership).where(StoreMembership.user_id == self.admin_id))
        self._confirm(pending, expected=404)
        self._history(expected=404)
        self.assertEqual(len(self._history(user=self.operator)), 1)

    def test_changed_store_platform_blocks_confirmation(self):
        pending = self._preview({})
        with self.app.state.sessions.begin() as db:
            db.execute(update(StoreDaily).where(StoreDaily.store == "A").values(platform="jd"))
        self._confirm(pending, expected=404)
        self._history(expected=404)

    def test_changed_plan_rejects_entire_batch(self):
        self._confirm(self._preview({}))
        pending = self._preview(dict(account="acc2"), dict(as_of=LATER, spend="50.00"))
        self._confirm(self._preview(dict(as_of=LATEST, spend="51.00")))
        before = self._history()
        self._confirm(pending, expected=409)
        self.assertEqual(self._history(), before)

    def test_concurrent_confirm(self):
        barrier = Barrier(2, timeout=10)

        def confirm(preview):
            barrier.wait()
            return self.client.post(f"{API}/confirm", headers=self.admin,
                                    json={"preview_id": preview["preview_id"]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            same = self._preview({})
            first, second = pool.map(confirm, [same, same])
            self.assertEqual((first.status_code, second.status_code), (200, 200))
            self.assertEqual(first.json(), second.json())
            self.assertEqual(len(self._history()), 1)
            competing = [self._preview(dict(as_of=LATER, spend=value)) for value in ("20.00", "30.00")]
            results = list(pool.map(confirm, competing))
            self.assertCountEqual([r.status_code for r in results], [200, 409])
        self.assertCountEqual([(r["revision"], r["current"]) for r in self._history()],
                              [(1, False), (2, True)])
