import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from scripts.check_jd_usage import reconcile


class UsageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "usage.sqlite"
        self.report = Path(tmp.name) / "export.zip"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE limits(sample,calls)")
            db.execute("INSERT INTO limits VALUES ('test',2)")
            db.execute("CREATE TABLE attempts(sample,sent,receipt,prompt,completion,hit)")
            db.execute("INSERT INTO attempts VALUES ('test','2026-12-24 16:02:03','a',80,5,30)")

    def export(self, calls=1, cost="0.0000706"):
        row = "2026-12-25T00:00:00+08:00,2026-12-25T01:00:00+08:00,deepseek-flash,"
        head = "start_time_iso,end_time_iso,model,"
        with ZipFile(self.report, "w") as z:
            z.writestr("cost-day.csv", head + "currency,cost\n" + row + "CNY," + cost)
            z.writestr("amount-day.csv", head + "type,price,amount\n" + "\n".join(
                row + line for line in (f"request_count,,{calls}", "input_cache_hit_tokens,0.00000002,30",
                                        "input_cache_miss_tokens,0.000001,50", "output_tokens,0.000004,5")))

    def test_rollover_and_decimal(self):
        self.export()
        (hour, counts, cost), = reconcile(self.path, "test", self.report)
        self.assertEqual((hour.day, hour.hour, counts["request_count"], cost), (25, 0, 1, Decimal("0.0000706")))

    def test_extra_calls_or_wrong_cost(self):
        for args in ({"calls": 2}, {"cost": "0"}):
            self.export(**args)
            with self.assertRaises(ValueError):
                reconcile(self.path, "test", self.report)

    def test_missing_or_repeated_receipt(self):
        self.export()
        for receipt in (None, "a"):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("INSERT OR REPLACE INTO attempts(rowid,sample,sent,receipt,prompt,completion,hit) "
                           "VALUES (2,'test','2026-12-24 16:04:05',?,80,5,30)", (receipt,))
            with self.assertRaisesRegex(ValueError, "回执缺失或重复"):
                reconcile(self.path, "test", self.report)
