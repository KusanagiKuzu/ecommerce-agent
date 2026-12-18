"""P2-S5 离线集成测试：财务利润看板总览接口、平台筛选、保本 ROI 预警与官方模板导出。"""
from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import URL

from app.db.models import DailyReport, StoreDaily
from app.env import Settings
from app.importers.tabular import read_operating_rows
from app.main import create_app
from app.routes.operations import _sanitize_csv_cell


class _DummyLLM:
    api_key = ""

    def generate(self, system_prompt: str, user_prompt: Any, *, structured: bool = False) -> str:
        return "{}"


def _make_settings(db_path: Path) -> Settings:
    return Settings(
        database_url=URL.create("sqlite+pysqlite", database=str(db_path)),
        llm_provider="deepseek",
        deepseek_key="",
        deepseek_model="deepseek-chat",
        scheduler_enabled=False,
    )


def _auth_headers(client: TestClient, username: str = "admin", password: str = "admin123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


class TestOperationsFinanceRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self._tmp.name) / "finance.db"
        self.app = create_app(settings=_make_settings(self.db_path), llm=_DummyLLM())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_finance_overview_requires_auth_and_rejects_invalid_platform(self) -> None:
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/operations/finance/overview").status_code, 401)
            self.assertEqual(client.get("/imports/operations/template").status_code, 401)

            headers = _auth_headers(client)
            bad = client.get("/operations/finance/overview?platform=unknown_market", headers=headers)
            self.assertEqual(bad.status_code, 400)

    def test_finance_overview_aggregation_platform_filter_and_loss_warning(self) -> None:
        with self.app.state.sessions() as db:
            db.add_all(
                [
                    # tmall 第1天：毛利率 = (1000 - 100 - 650) / 1000 = 0.25 -> breakeven_roi = 4.00
                    # ad_roi = 1000 / 400 = 2.50 < 4.00 -> 触发亏本预警
                    StoreDaily(
                        day=date(2026, 3, 1),
                        store="天猫旗舰店",
                        sku="SKU-TM-1",
                        platform="tmall",
                        units=10,
                        sales=Decimal("1000.00"),
                        product_cost=Decimal("650.00"),
                        ad_spend=Decimal("400.00"),
                        platform_fee=Decimal("50.00"),
                        logistics_fee=Decimal("30.00"),
                        refund_amount=Decimal("100.00"),
                    ),
                    # tmall 第2天：毛利率 = (2000 - 200 - 800) / 2000 = 0.50 -> breakeven_roi = 2.00
                    # ad_roi = 2000 / 200 = 10.00 >= 2.00 -> 健康
                    StoreDaily(
                        day=date(2026, 3, 2),
                        store="天猫旗舰店",
                        sku="SKU-TM-1",
                        platform="tmall",
                        units=20,
                        sales=Decimal("2000.00"),
                        product_cost=Decimal("800.00"),
                        ad_spend=Decimal("200.00"),
                        platform_fee=Decimal("100.00"),
                        logistics_fee=Decimal("60.00"),
                        refund_amount=Decimal("200.00"),
                    ),
                    # jd 缺失商品成本：严禁按 0 估算，breakeven_roi=None, loss_making_ad_warning=False
                    StoreDaily(
                        day=date(2026, 3, 2),
                        store="京东自营店",
                        sku="SKU-JD-1",
                        platform="jd",
                        units=8,
                        sales=Decimal("800.00"),
                        product_cost=None,
                        ad_spend=Decimal("300.00"),
                        platform_fee=Decimal("40.00"),
                        logistics_fee=Decimal("20.00"),
                        refund_amount=Decimal("80.00"),
                    ),
                ]
            )
            db.commit()

        with TestClient(self.app) as client:
            headers = _auth_headers(client)

            # 1) 全部平台：因 jd 缺失 product_cost，总览反幻觉返回 missing_fields=["product_cost"]
            all_res = client.get("/operations/finance/overview?days=30", headers=headers)
            self.assertEqual(all_res.status_code, 200, all_res.text)
            all_data = all_res.json()

            self.assertEqual(all_data["available_platforms"], ["jd", "tmall"])
            self.assertEqual(all_data["filters"]["days"], 30)
            self.assertIsNone(all_data["filters"]["platform"])
            self.assertFalse(all_data["summary"]["is_complete"])
            self.assertEqual(all_data["summary"]["missing_fields"], ["product_cost"])
            self.assertIsNone(all_data["summary"]["gross_profit"])
            self.assertIsNone(all_data["summary"]["net_profit"])
            self.assertIsNone(all_data["summary"]["breakeven_roi"])
            self.assertFalse(all_data["summary"]["loss_making_ad_warning"])
            self.assertEqual(all_data["summary"]["ad_roi_status"], "insufficient_data")
            self.assertTrue(all_data["summary"]["missing_notice"])
            for entry in [all_data["summary"], *all_data["daily"], *all_data["by_platform"]]:
                self.assertEqual(entry["spend_share"], entry["acos"])

            # by_platform 按平台分别计算，tmall 完整且健康，jd 缺失成本
            by_plat = {item["platform"]: item for item in all_data["by_platform"]}
            self.assertEqual(set(by_plat.keys()), {"jd", "tmall"})
            self.assertTrue(by_plat["tmall"]["is_complete"])
            self.assertFalse(by_plat["jd"]["is_complete"])
            self.assertIsNone(by_plat["jd"]["gross_profit"])

            # 2) 按 platform=tmall 筛选：全部字段完整
            # 总计 sales=3000, refund=300, cost=1450 -> gross_profit=1250, gross_margin=1250/3000=0.416667
            # breakeven_roi = 1 / 0.416667 = 2.399998, ad_roi = 3000 / 600 = 5.0 -> healthy
            tmall_res = client.get("/operations/finance/overview?days=30&platform=TMall", headers=headers)
            self.assertEqual(tmall_res.status_code, 200, tmall_res.text)
            tmall_data = tmall_res.json()
            self.assertEqual(tmall_data["filters"]["platform"], "tmall")
            self.assertTrue(tmall_data["summary"]["is_complete"])
            self.assertAlmostEqual(float(tmall_data["summary"]["sales"]), 3000.0, places=2)
            self.assertAlmostEqual(float(tmall_data["summary"]["gross_profit"]), 1250.0, places=2)
            self.assertFalse(tmall_data["summary"]["loss_making_ad_warning"])
            self.assertEqual(tmall_data["summary"]["ad_roi_status"], "healthy")

            # daily 按日升序：第 1 天触发亏本投放预警，第 2 天健康
            self.assertEqual([d["date"] for d in tmall_data["daily"]], ["2026-03-01", "2026-03-02"])
            self.assertTrue(tmall_data["daily"][0]["loss_making_ad_warning"])
            self.assertEqual(tmall_data["daily"][0]["ad_roi_status"], "loss_making")
            self.assertFalse(tmall_data["daily"][1]["loss_making_ad_warning"])
            self.assertEqual(tmall_data["daily"][1]["ad_roi_status"], "healthy")

            # 3) days=1 仅取最近一天（2026-03-02），验证 days 过滤生效
            day1_res = client.get("/operations/finance/overview?days=1&platform=tmall", headers=headers)
            self.assertEqual(day1_res.status_code, 200)
            day1_data = day1_res.json()
            self.assertEqual([d["date"] for d in day1_data["daily"]], ["2026-03-02"])
            self.assertAlmostEqual(float(day1_data["summary"]["sales"]), 2000.0, places=2)

    def test_download_operations_template_bom_and_tabular_import_compatible(self) -> None:
        with TestClient(self.app) as client:
            headers = _auth_headers(client)
            res = client.get("/imports/operations/template", headers=headers)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("text/csv", res.headers.get("content-type", ""))
            self.assertIn(
                'filename="operations-template.csv"',
                res.headers.get("content-disposition", ""),
            )
            self.assertTrue(res.content.startswith(b"\xef\xbb\xbf"), "模板必须包含 UTF-8 BOM")

            text = res.content.decode("utf-8-sig")
            first_line = text.splitlines()[0]
            self.assertEqual(
                first_line,
                "日期,店铺,商品,平台,销量,销售额,商品成本,推广费,平台佣金,物流费,退款金额,访客数,订单数,退款订单数,可售库存,评价摘要",
            )

            # 验证下载的模板可直接被 tabular.py 解析
            parsed = read_operating_rows("operations-template.csv", res.content)
            self.assertEqual(len(parsed), 1)
            row = parsed[0]
            self.assertEqual(row["platform"], "tmall")
            for col in (
                "sales",
                "product_cost",
                "ad_spend",
                "platform_fee",
                "logistics_fee",
                "refund_amount",
            ):
                self.assertIn(col, row)

    def test_finance_export_auth_invalid_platform_bom_missing_empty_and_formula_guard(self) -> None:
        self.assertEqual(_sanitize_csv_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(_sanitize_csv_cell("+cmd|'/C calc'!A0"), "'+cmd|'/C calc'!A0")
        self.assertEqual(_sanitize_csv_cell("-cmd|'/C calc'!A0"), "'-cmd|'/C calc'!A0")
        self.assertEqual(_sanitize_csv_cell("@SUM(1,1)"), "'@SUM(1,1)")
        self.assertEqual(_sanitize_csv_cell("\t=1+1"), "'\t=1+1")
        self.assertEqual(_sanitize_csv_cell("\r=1+1"), "'\r=1+1")
        self.assertEqual(_sanitize_csv_cell("-123.45"), "-123.45")
        self.assertEqual(_sanitize_csv_cell("-230.00"), "-230.00")
        self.assertEqual(_sanitize_csv_cell(None), "")

        with self.app.state.sessions() as db:
            db.add_all(
                [
                    # tmall 完整记录：gross_profit=250.00, net_profit=-230.00, ad_roi=2.50 < breakeven_roi=4.00
                    StoreDaily(
                        day=date(2026, 3, 1),
                        store="天猫旗舰店",
                        sku="SKU-TM-1",
                        platform="tmall",
                        units=10,
                        orders=10,
                        sales=Decimal("1000.00"),
                        product_cost=Decimal("650.00"),
                        ad_spend=Decimal("400.00"),
                        platform_fee=Decimal("50.00"),
                        logistics_fee=Decimal("30.00"),
                        refund_amount=Decimal("100.00"),
                    ),
                    # jd 缺失货品成本与订单数：导出必须输出空字符串 ""，严禁填 0
                    StoreDaily(
                        day=date(2026, 3, 2),
                        store="京东自营店",
                        sku="SKU-JD-1",
                        platform="jd",
                        units=8,
                        orders=None,
                        sales=Decimal("800.00"),
                        product_cost=None,
                        ad_spend=Decimal("300.00"),
                        platform_fee=Decimal("40.00"),
                        logistics_fee=Decimal("20.00"),
                        refund_amount=Decimal("80.00"),
                    ),
                ]
            )
            db.commit()

        with TestClient(self.app) as client:
            self.assertEqual(client.get("/operations/finance/export").status_code, 401)
            headers = _auth_headers(client)

            bad = client.get("/operations/finance/export?platform=unknown_market", headers=headers)
            self.assertEqual(bad.status_code, 400)

            res = client.get("/operations/finance/export?days=30", headers=headers)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("text/csv", res.headers.get("content-type", ""))
            self.assertIn(
                'filename="finance_overview_export.csv"',
                res.headers.get("content-disposition", ""),
            )
            self.assertTrue(res.content.startswith(b"\xef\xbb\xbf"), "财务 CSV 必须包含 UTF-8 BOM")

            rows = list(csv.reader(StringIO(res.content.decode("utf-8-sig"))))
            self.assertEqual(
                rows[0],
                [
                    "日期",
                    "平台",
                    "销售额",
                    "订单数",
                    "货品成本",
                    "广告花费",
                    "平台扣点",
                    "物流费",
                    "退款金额",
                    "毛利",
                    "毛利率%",
                    "净利",
                    "净利率%",
                    "推广ROI",
                    "保本ROI",
                    "投放预警状态",
                    "缺失字段提示",
                ],
            )
            # 汇总行因 jd 缺失成本/订单数，对应衍生指标必须为 ""
            summary_row = rows[1]
            self.assertEqual(summary_row[0], "汇总")
            self.assertEqual(summary_row[1], "全部平台")
            self.assertEqual(summary_row[2], "1800.00")
            self.assertEqual(summary_row[3], "")
            self.assertEqual(summary_row[4], "")
            self.assertEqual(summary_row[9], "")
            self.assertEqual(summary_row[11], "")
            self.assertEqual(summary_row[14], "")
            self.assertIn("商品成本", summary_row[16])

            # tmall 行完整且保留合法负数净利 -230.00（不得被当作公式注入加前缀引号）
            tmall_row = rows[2]
            self.assertEqual(tmall_row[0], "2026-03-01")
            self.assertEqual(tmall_row[1], "tmall")
            self.assertEqual(tmall_row[3], "10")
            self.assertEqual(tmall_row[9], "250.00")
            self.assertEqual(tmall_row[10], "25.00")
            self.assertEqual(tmall_row[11], "-230.00")
            self.assertEqual(tmall_row[12], "-23.00")
            self.assertEqual(tmall_row[13], "2.50")
            self.assertEqual(tmall_row[14], "4.00")
            self.assertEqual(tmall_row[15], "亏本投放预警")

            # jd 行缺失成本与订单数，全部对应单元格必须为 ""（严禁造 0）
            jd_row = rows[3]
            self.assertEqual(jd_row[0], "2026-03-02")
            self.assertEqual(jd_row[1], "jd")
            self.assertEqual(jd_row[3], "")
            self.assertEqual(jd_row[4], "")
            self.assertEqual(jd_row[9], "")
            self.assertEqual(jd_row[10], "")
            self.assertEqual(jd_row[11], "")
            self.assertEqual(jd_row[12], "")
            self.assertEqual(jd_row[14], "")

    def test_daily_report_export_markdown(self) -> None:
        with self.app.state.sessions() as db:
            db.add(
                DailyReport(
                    day=date(2026, 3, 2),
                    summary="2026-03-02 经营简报：共发现 1 个异常。",
                    risk_count=1,
                    pending_count=1,
                    report_data={},
                    data={
                        "day": "2026-03-02",
                        "baseline_start": "2026-02-23",
                        "summary": {
                            "units": 20,
                            "sales": 2000,
                            "units_change": -0.1,
                            "sales_change": None,
                            "visitors": 500,
                            "conversion": 0.04,
                            "refund_rate": 0.05,
                        },
                        "alerts": [
                            {
                                "store": "天猫旗舰店",
                                "sku": "SKU-TM-1",
                                "code": "stock",
                                "label": "可售天数不足",
                                "severity": "high",
                                "stock": 10,
                                "value": 3.5,
                                "reference": 7,
                                "status": "pending",
                            }
                        ],
                        "metrics": [
                            {
                                "store": "天猫旗舰店",
                                "sku": "SKU-TM-1",
                                "units": 20,
                                "units_change": -0.1,
                                "sales": 2000,
                                "visitors": 500,
                                "orders": 20,
                                "conversion": 0.04,
                                "refund_rate": 0.05,
                                "stock": 10,
                                "stock_days": 3.5,
                            }
                        ],
                        "director_report": {
                            "summary": "2026-03-02 经营简报：共发现 1 个异常。",
                            "top_risks": [
                                {
                                    "store": "天猫旗舰店",
                                    "sku": "SKU-TM-1",
                                    "recommended_actions": ["及时安排补货并控制推广流速"],
                                }
                            ],
                        },
                    },
                )
            )
            db.commit()

        with TestClient(self.app) as client:
            self.assertEqual(client.get("/operations/daily-report/export").status_code, 401)
            headers = _auth_headers(client)
            self.assertEqual(
                client.get("/operations/daily-report/export?day=2026-03-09", headers=headers).status_code,
                404,
            )
            res = client.get("/operations/daily-report/export?day=2026-03-02", headers=headers)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("text/markdown", res.headers.get("content-type", ""))
            self.assertIn('filename="daily_report_2026-03-02.md"', res.headers.get("content-disposition", ""))
            text = res.content.decode("utf-8")
            self.assertIn("# 运营日报（2026-03-02）", text)
            self.assertIn("## 核心指标", text)
            self.assertIn("## 异常诊断", text)
            self.assertIn("## 商品经营明细", text)
            self.assertIn("## 行动建议", text)
            self.assertIn("及时安排补货并控制推广流速", text)


if __name__ == "__main__":
    unittest.main()
