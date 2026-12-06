"""P2-S5 离线集成测试：财务利润看板总览接口、平台筛选、保本 ROI 预警与官方模板导出。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import URL

from app.db.models import StoreDaily
from app.env import Settings
from app.importers.tabular import read_operating_rows
from app.main import create_app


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
                "日期,店铺,SKU,平台,销量,销售额,商品成本,推广费,平台佣金,物流费,退款金额,访客数,订单数,退款订单数,可售库存,评价摘要",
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


if __name__ == "__main__":
    unittest.main()
