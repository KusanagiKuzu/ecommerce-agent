import csv
import unittest
from datetime import date, datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path

from app.importers.ad_report import parse_report

DEMO = (Path(__file__).resolve().parents[1] / "app/importers/ad_demo.csv").read_bytes()
HEADER, SAMPLE, _ = csv.reader(StringIO(DEMO.decode("utf-8-sig")))


def report(*rows):
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=HEADER)
    writer.writeheader()
    for changes in rows:
        writer.writerow({**dict(zip(HEADER, SAMPLE)), **changes})
    return buffer.getvalue().encode()


class AdReportParserTest(unittest.TestCase):
    def test_template_and_types(self):
        first, second = parse_report(DEMO)
        self.assertNotEqual(first["campaign"], second["campaign"])
        self.assertEqual(first["store"], "测试通勤店")
        self.assertEqual(first["day"], date(2026, 12, 7))
        self.assertEqual(first["as_of"], datetime(2026, 12, 8, 1))
        self.assertEqual(first["spend"], Decimal("80.00"))
        self.assertEqual(second["attributed_sales"], Decimal("0.00"))
        self.assertEqual([first["line"], second["line"]], [2, 3])

    def test_local_midnight_ranges_and_product(self):
        data = report(
            dict(as_of="2026-12-06T16:00:00.123456Z", level="product", object_id="sku,1",
                 clicks="2147483647", orders="0", window_days="90", spend="9999999999999.99"),
            dict(site="US", timezone="America/New_York", window_days="1"),
        )
        first, second = parse_report(b"\xef\xbb\xbf" + data)
        self.assertEqual(first["as_of"], datetime(2026, 12, 6, 16, 0, 0, 123456))
        self.assertEqual(first["object_id"], "sku,1")
        self.assertEqual(first["spend"], Decimal("9999999999999.99"))
        self.assertEqual((first["clicks"], first["orders"]), (2147483647, 0))
        self.assertEqual((first["window_days"], second["window_days"]), (90, 1))

    def test_invalid_fields_never_echo_content(self):
        cases = {
            "store": ["", "other-secret"], "account": [" x", "x ", "a"*65, "a\x00b", "a\nb"],
            "site": [""], "currency": ["Cny", "CNYX"], "timezone": ["../secret", "UTC"],
            "day": ["2026-12-7", "2026-02-29", "20261207"],
            "as_of": ["2026-12-06T15:59:59Z", "2026-12-07T01:00:00+00:00",
                      "2026-12-07T01:00:00", "2026-12-07T25:00:00Z", "2026-12-07"],
            "level": ["keyword"], "object_id": ["different"], "ad_type": [""],
            "spend": ["-1", "1.001", "10000000000000", "NaN", "1e2"],
            "attributed_sales": [""], "orders": ["1.0", "2147483648"], "clicks": ["-1"],
            "window_days": ["0", "91"],
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(ValueError, "第 3 行") as failure:
                        parse_report(report({}, {field: value}))
                    self.assertNotIn("secret", str(failure.exception))

    def test_csv_errors(self):
        for line, data in [
            (1, b""), (1, report({}).replace(b"store,", b"site,")), (2, report()),
            (3, report({}) + b"\xff"), (3, report({}) + b'"open'),
            (3, report({}) + b"few,fields"), (3, report({}) + b"\n"),
        ]:
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, f"第 {line} 行"):
                parse_report(data)

    def test_limit_counts_duplicate_rows(self):
        rows = parse_report(report(*([{}] * 1000)))
        self.assertEqual(len(rows), 1000)
        self.assertEqual(rows[-1]["line"], 1001)
        with self.assertRaisesRegex(ValueError, "第 1002 行"):
            parse_report(report(*([{}] * 1001)))
