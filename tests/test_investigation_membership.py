from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import URL, create_engine, select, update
from sqlalchemy.orm import Session

from app.db.models import Base, Investigation, StoreDaily, StoreMembership, User, utc_now
from scripts.investigation_membership import main


class MembershipTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "副本 #1.db"
        self.engine = create_engine(URL.create("sqlite", database=str(self.path)))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all([
                User(username="alice", hashed_password="unused"),
                User(username="bob", hashed_password="unused", is_active=False),
                StoreDaily(day=date(2026, 1, 1), store="A", sku="1", platform="JD",
                           sales=Decimal("0.10"), orders=0),
                StoreDaily(day=date(2026, 1, 1), store="A", sku="2", platform="JD",
                           sales=Decimal("0.20"), ad_spend=Decimal("1.11")),
                StoreDaily(day=date(2026, 1, 2), store="A", sku="1", platform=" jd "),
                StoreDaily(day=date(2026, 1, 1), store="B", sku="1", platform="jd"),
                StoreDaily(day=date(2026, 1, 2), store="B", sku="1", platform="tmall"),
                StoreDaily(day=date(2026, 1, 1), store="", sku="1", platform="jd"),
                StoreDaily(day=date(2026, 1, 1), store="C", sku="1", platform=None),
            ])
            db.commit()

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            main(["--db", str(self.path), *args])
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def test_audit_has_no_side_effects_and_preserves_nulls(self):
        before = self.path.read_bytes()
        rows = self.cli()
        self.assertEqual(self.path.read_bytes(), before)
        one, two = [row for row in rows if row["store"] == "A"]
        self.assertEqual(one, {
            "store": "A", "platform": "JD", "day": "2026-01-01", "rows": 2,
            "sales": "0.30", "ad_spend": "1.11", "orders": 0, "quarantine_reason": None,
            "missing": {"sales": 0, "ad_spend": 1, "orders": 1},
        })
        self.assertIsNone(two["sales"])
        self.assertIsNone(two["orders"])
        self.assertTrue(all(row["quarantine_reason"] for row in rows if row["store"] != "A"))

    def test_no_implicit_creation_or_ambiguous_grants(self):
        before = self.path.read_bytes()
        missing = self.path.with_name("missing.db")
        with self.assertRaises(SystemExit):
            self.cli("--db", str(missing))
        self.assertFalse(missing.exists())
        with self.assertRaises(SystemExit):
            self.cli("--store", "A", "--grant", "alice")
        for store, user in [("", "alice"), ("B", "alice"), ("C", "alice"), ("D", "alice"),
                            ("A", "bob"), ("A", "unknown")]:
            with self.subTest(store=store, user=user), self.assertRaises(SystemExit):
                self.cli("--store", store, "--grant", user, "--confirm")
        self.assertEqual(self.path.read_bytes(), before)

    def test_grant_replay_and_revoke_after_platform_change(self):
        def change(action):
            return self.cli("--store", "A", action, "alice", "--confirm")[0]["changed"]

        self.assertTrue(change("--grant"))
        self.assertFalse(change("--grant"))
        with Session(self.engine) as db:
            self.assertEqual(db.scalars(select(StoreMembership.platform)).one(), "jd")
            db.execute(update(StoreDaily).where(StoreDaily.store == "A").values(platform="pdd"))
            db.commit()
        with self.assertRaises(SystemExit):
            change("--grant")
        self.assertTrue(change("--revoke"))
        self.assertFalse(change("--revoke"))
        with Session(self.engine) as db:
            self.assertIsNone(db.scalar(select(StoreMembership)))

    def test_existing_investigation_blocks_remapping_even_without_members(self):
        with Session(self.engine) as db:
            db.add(Investigation(
                store="A", platform="tmall", date=date(2025, 1, 1), sku="1", alert_type="stock",
                owner="alice", status="processing", version=1, created_at=utc_now(), updated_at=utc_now(),
            ))
            db.commit()
        self.assertIn("调查平台", self.cli("--store", "A")[0]["quarantine_reason"])
        with self.assertRaises(SystemExit):
            self.cli("--store", "A", "--grant", "alice", "--confirm")
