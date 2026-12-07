"""E2-S1 离线单元测试：StoreDaily 财务/平台扩展、无损迁移、Tabular 导入校验与局部 upsert。"""
from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, text

from app.db.models import Base, StoreDaily
from app.db.repository import upsert_operating_rows
from app.db.session import build_session_factory, ensure_sqlite_dev_schema
from app.importers.tabular import read_operating_rows


def _build_xlsx_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    book = Workbook()
    first = True
    for title, rows in sheets.items():
        if first:
            sheet = book.active
            sheet.title = title
            first = False
        else:
            sheet = book.create_sheet(title=title)
        for row in rows:
            sheet.append(row)
    buf = BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


class TestTabularImporterAndMigration(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = build_session_factory("sqlite:///:memory:")
        self.engine = self.sessions.kw["bind"]

    def test_legacy_store_daily_migration_adds_columns_losslessly(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE store_daily (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        day DATE NOT NULL,
                        store VARCHAR(100) NOT NULL,
                        sku VARCHAR(100) NOT NULL,
                        units INTEGER,
                        sales NUMERIC(15, 2),
                        visitors INTEGER,
                        orders INTEGER,
                        refunds INTEGER,
                        stock INTEGER,
                        review TEXT,
                        UNIQUE(day, store, sku)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO store_daily
                        (day, store, sku, units, sales, visitors, orders, refunds, stock, review)
                    VALUES
                        ('2026-01-01', '旗舰店', 'SKU-OLD', 10, 999.50, 200, 9, 1, 50, '旧数据')
                    """
                )
            )

        ensure_sqlite_dev_schema(self.engine)
        # 幂等性验证：二次调用不报错
        ensure_sqlite_dev_schema(self.engine)

        cols = {
            col["name"]: col
            for col in sa_inspect(self.engine).get_columns("store_daily")
        }
        expected_new = {
            "platform",
            "product_cost",
            "ad_spend",
            "platform_fee",
            "logistics_fee",
            "refund_amount",
        }
        self.assertTrue(expected_new.issubset(cols.keys()))
        for name in expected_new:
            self.assertTrue(cols[name]["nullable"], f"{name} should be nullable")

        with self.sessions() as db:
            row = db.scalar(select(StoreDaily).where(StoreDaily.sku == "SKU-OLD"))
            self.assertIsNotNone(row)
            assert row is not None
            self.assertEqual(row.day, date(2026, 1, 1))
            self.assertEqual(row.store, "旗舰店")
            self.assertEqual(row.units, 10)
            self.assertEqual(row.sales, Decimal("999.50"))
            self.assertEqual(row.review, "旧数据")
            for name in expected_new:
                self.assertIsNone(getattr(row, name))

    def test_csv_and_xlsx_aliases_import_financial_fields_and_platform(self) -> None:
        csv_content = (
            "日期,店铺名称,商家编码,平台,销量,成交金额,商品成本,直通车花费,平台佣金,运费,售后退款\n"
            "2026-03-01,天猫旗舰店,SKU-1,  TMall ,12,\"￥1,234.5\",400.125,120.5,61.72,36,50.0\n"
            "2026-03-02,京东自营,SKU-2,,5,500,200,0,25,15,0\n"
        ).encode("utf-8-sig")

        csv_rows = read_operating_rows("ops.csv", csv_content)
        self.assertEqual(len(csv_rows), 2)

        r1, r2 = csv_rows[0], csv_rows[1]
        self.assertEqual(r1["day"], date(2026, 3, 1))
        self.assertEqual(r1["platform"], "tmall")
        self.assertEqual(r1["units"], 12)
        self.assertEqual(r1["sales"], Decimal("1234.50"))
        self.assertEqual(r1["product_cost"], Decimal("400.12"))
        self.assertEqual(r1["ad_spend"], Decimal("120.50"))
        self.assertEqual(r1["platform_fee"], Decimal("61.72"))
        self.assertEqual(r1["logistics_fee"], Decimal("36.00"))
        self.assertEqual(r1["refund_amount"], Decimal("50.00"))

        self.assertNotIn("platform", r2)
        self.assertEqual(r2["ad_spend"], Decimal("0.00"))
        self.assertEqual(r2["refund_amount"], Decimal("0.00"))

        xlsx_bytes = _build_xlsx_bytes(
            {
                "财务明细": [
                    [
                        "day",
                        "store",
                        "sku",
                        "platform",
                        "sales",
                        "product_cost",
                        "ad_spend",
                        "platform_fee",
                        "logistics_fee",
                        "refund_amount",
                    ],
                    [
                        "2026-03-03",
                        "拼多多官方店",
                        "SKU-3",
                        "PDD",
                        "¥888.8",
                        300,
                        88.88,
                        "26.66",
                        12.3,
                        "0",
                    ],
                ],
                "中文别名": [
                    [
                        "日期",
                        "店铺",
                        "商品编码",
                        "电商平台",
                        "推广费",
                        "平台扣点",
                        "物流费",
                        "退款金额",
                    ],
                    [
                        "2026-03-04",
                        "抖音店",
                        "SKU-4",
                        "DouYin",
                        "150.25",
                        "45.1",
                        "18.5",
                        "10",
                    ],
                ],
            }
        )
        xlsx_rows = read_operating_rows("ops.xlsx", xlsx_bytes)
        self.assertEqual(len(xlsx_rows), 2)
        self.assertEqual(xlsx_rows[0]["platform"], "pdd")
        self.assertEqual(xlsx_rows[0]["sales"], Decimal("888.80"))
        self.assertEqual(xlsx_rows[0]["product_cost"], Decimal("300.00"))
        self.assertEqual(xlsx_rows[0]["ad_spend"], Decimal("88.88"))
        self.assertEqual(xlsx_rows[0]["platform_fee"], Decimal("26.66"))
        self.assertEqual(xlsx_rows[0]["logistics_fee"], Decimal("12.30"))
        self.assertEqual(xlsx_rows[0]["refund_amount"], Decimal("0.00"))

        self.assertEqual(xlsx_rows[1]["platform"], "douyin")
        self.assertEqual(xlsx_rows[1]["ad_spend"], Decimal("150.25"))
        self.assertEqual(xlsx_rows[1]["platform_fee"], Decimal("45.10"))
        self.assertEqual(xlsx_rows[1]["logistics_fee"], Decimal("18.50"))
        self.assertEqual(xlsx_rows[1]["refund_amount"], Decimal("10.00"))

    def test_invalid_platform_enum_raises_value_error(self) -> None:
        # 中文平台名应被正常归一化识别
        cn_csv = (
            "日期,店铺,商品,平台,销售额\n"
            "2026-03-01,旗舰店,便携风扇,淘宝,100\n"
            "2026-03-02,旗舰店,便携风扇,天猫,200\n"
            "2026-03-03,旗舰店,便携风扇,拼多多,300\n"
        ).encode("utf-8")
        cn_rows = read_operating_rows("cn_platform.csv", cn_csv)
        self.assertEqual([r["platform"] for r in cn_rows], ["taobao", "tmall", "pdd"])

        for bad_platform in ("amazon", "wechat_shop"):
            csv_content = (
                "day,store,sku,platform,sales\n"
                f"2026-03-01,旗舰店,SKU-1,{bad_platform},100\n"
            ).encode("utf-8")
            with self.subTest(platform=bad_platform):
                with self.assertRaises(ValueError) as ctx:
                    read_operating_rows("bad_platform.csv", csv_content)
                self.assertIn("CSV 第 2 行", str(ctx.exception))
                self.assertIn("平台", str(ctx.exception))

    def test_financial_decimal_validation_rejects_invalid_negative_and_overflow(self) -> None:
        amount_fields = [
            "sales",
            "product_cost",
            "ad_spend",
            "platform_fee",
            "logistics_fee",
            "refund_amount",
        ]
        bad_values = [
            "abc",
            "NaN",
            "Infinity",
            "-Infinity",
            "-0.01",
            "-100",
            "9999999999999.999",
            "10000000000000.00",
        ]
        for field in amount_fields:
            for bad_value in bad_values:
                csv_content = (
                    f"day,store,sku,{field}\n"
                    f"2026-03-01,旗舰店,SKU-1,{bad_value}\n"
                ).encode("utf-8")
                with self.subTest(field=field, bad_value=bad_value):
                    with self.assertRaises(ValueError) as ctx:
                        read_operating_rows("bad_amount.csv", csv_content)
                    self.assertIn("CSV 第 2 行", str(ctx.exception))
                    self.assertIn(field, str(ctx.exception))

        # Numeric(15, 2) 上限边界值应正常通过并量化到 0.01
        max_csv = (
            "day,store,sku,sales,product_cost\n"
            "2026-03-01,旗舰店,SKU-MAX,9999999999999.99,9999999999999.99\n"
        ).encode("utf-8")
        rows = read_operating_rows("max_amount.csv", max_csv)
        self.assertEqual(rows[0]["sales"], Decimal("9999999999999.99"))
        self.assertEqual(rows[0]["product_cost"], Decimal("9999999999999.99"))

    def test_upsert_operating_rows_persists_new_fields_and_partial_updates(self) -> None:
        Base.metadata.create_all(self.engine)
        ensure_sqlite_dev_schema(self.engine)

        # 首次导入：包含基础销量/销售额、platform 与部分财务列
        first_csv = (
            "day,store,sku,platform,units,sales,product_cost\n"
            "2026-04-01,旗舰店,SKU-100,taobao,20,2000.00,800.00\n"
        ).encode("utf-8")
        first_rows = read_operating_rows("first.csv", first_csv)

        with self.sessions() as db:
            upsert_operating_rows(db, first_rows)
            db.commit()

        # 二次增量导入同一主键 (day, store, sku)：仅补录推广费、物流费与平台扣点
        second_csv = (
            "day,store,sku,ad_spend,platform_fee,logistics_fee\n"
            "2026-04-01,旗舰店,SKU-100,150.50,100.00,45.25\n"
        ).encode("utf-8")
        second_rows = read_operating_rows("second.csv", second_csv)

        with self.sessions() as db:
            upsert_operating_rows(db, second_rows)
            db.commit()

        # 三次局部更新：仅更新退款金额与平台，其余字段应原样保留
        third_csv = (
            "day,store,sku,platform,refund_amount\n"
            "2026-04-01,旗舰店,SKU-100,tmall,88.80\n"
        ).encode("utf-8")
        third_rows = read_operating_rows("third.csv", third_csv)

        with self.sessions() as db:
            upsert_operating_rows(db, third_rows)
            db.commit()

        with self.sessions() as db:
            record = db.scalar(
                select(StoreDaily).where(
                    StoreDaily.day == date(2026, 4, 1),
                    StoreDaily.store == "旗舰店",
                    StoreDaily.sku == "SKU-100",
                )
            )
            self.assertIsNotNone(record)
            assert record is not None
            self.assertEqual(record.platform, "tmall")
            self.assertEqual(record.units, 20)
            self.assertEqual(record.sales, Decimal("2000.00"))
            self.assertEqual(record.product_cost, Decimal("800.00"))
            self.assertEqual(record.ad_spend, Decimal("150.50"))
            self.assertEqual(record.platform_fee, Decimal("100.00"))
            self.assertEqual(record.logistics_fee, Decimal("45.25"))
            self.assertEqual(record.refund_amount, Decimal("88.80"))


if __name__ == "__main__":
    unittest.main()
