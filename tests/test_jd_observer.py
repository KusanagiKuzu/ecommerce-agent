import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.db.models import Base, ConversationMessage, ConversationSession
from app.db.session import build_session_factory
from app.services.simulated_store import clock, metadata, trials
from scripts.jd_observer import observe, snapshot


class ObserverTests(TestCase):
    def test_only_scoped_aggregates(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / "demo"
        home.mkdir()
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        with self.assertRaises(ValueError):
            snapshot(sessions, home)
        Base.metadata.create_all(engine)
        metadata.create_all(engine)
        sessions.configure(info={"jd_simulation": True})
        with sessions.begin() as db:
            day = date(2026, 12, 24)
            db.execute(clock.insert().values(mode="accelerated", origin=day, through=day))
            db.execute(trials.insert().values(case_id=1, state={"status": "待批准", "receipt": "private"}))
            db.add(ConversationSession(id="private", user_id="private", title="private"))
            db.flush()
            db.add(ConversationMessage(conversation_id="private", role="user", content="private"))
        with observe(sessions, home):
            with closing(sqlite3.connect(home.parent / "jd-p2-usage.sqlite")) as db, db:
                db.execute("CREATE TABLE limits(sample,calls)")
                db.execute("INSERT INTO limits VALUES ('demo',8)")
                db.execute("CREATE TABLE attempts(sample,receipt,prompt,completion)")
                db.executemany("INSERT INTO attempts VALUES (?,?,?,?)", [
                    ("other", "else", 90, 5), ("demo", "private", 30, 6), ("demo", None, None, None)])
        log = (home / "monitor.jsonl").read_text(encoding="utf8")
        self.assertNotIn("private", log)
        last = json.loads(log.splitlines()[-1])
        self.assertEqual(last["statuses"], ["待批准"])
        self.assertEqual([last[k] for k in ("questions", "limit", "attempts", "receipts", "pending", "tokens")],
                         [1, 8, 2, 1, 1, 36])
