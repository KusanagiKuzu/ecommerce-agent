"""E2-S2 离线单元测试：确定性 Decimal 财务核算、反幻觉缺失字段防护与 AI 财务查询工具。"""
from __future__ import annotations

import asyncio
import json
import unittest
from datetime import date
from decimal import Decimal

from app.agents.chat_graph import CHAT_PROMPT, ChatGraph
from app.agents.mcp_tools import tool_arguments
from app.agents.tools import LOCAL_TOOLS, ChatTools, create_chat_tools, tool_schema
from app.db.models import Base, StoreDaily
from app.db.session import build_session_factory
from app.integrations.mcp_client import McpError
from app.metrics.calculator import FINANCE_FORMULAS, calculate_finance_metrics


class _DummyLLM:
    def generate(self, prompt: str, payload: dict) -> str:
        return "ok"


class TestFinanceMetricsAndTools(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = build_session_factory("sqlite:///:memory:")
        self.engine = self.sessions.kw["bind"]
        Base.metadata.create_all(self.engine)
        self.tools = ChatTools(self.sessions)

    def _insert_rows(self, rows: list[StoreDaily]) -> None:
        with self.sessions() as db:
            db.add_all(rows)
            db.commit()

    def test_full_fields_exact_decimal_finance_metrics(self) -> None:
        """全字段齐备时，Decimal 精确计算毛利、毛利率、净利、净利率、推广 ROI、ACOS、退款损耗率。"""
        rows = [
            StoreDaily(
                day=date(2026, 3, 1),
                store="旗舰店",
                sku="SKU-001",
                platform="tmall",
                units=10,
                sales=Decimal("1000.00"),
                product_cost=Decimal("400.00"),
                ad_spend=Decimal("200.00"),
                platform_fee=Decimal("50.00"),
                logistics_fee=Decimal("30.00"),
                refund_amount=Decimal("100.00"),
            ),
            StoreDaily(
                day=date(2026, 3, 2),
                store="旗舰店",
                sku="SKU-001",
                platform="tmall",
                units=5,
                sales=Decimal("500.00"),
                product_cost=Decimal("200.00"),
                ad_spend=Decimal("100.00"),
                platform_fee=Decimal("25.00"),
                logistics_fee=Decimal("15.00"),
                refund_amount=Decimal("50.00"),
            ),
        ]
        self._insert_rows(rows)

        # 总计：sales=1500, product_cost=600, ad_spend=300, platform_fee=75, logistics_fee=45, refund_amount=150
        # gross_profit = 1500 - 150 - 600 = 750.00, gross_margin = 750 / 1500 = 0.500000
        # net_profit = 1500 - 150 - 600 - 300 - 75 - 45 = 330.00, net_margin = 330 / 1500 = 0.220000
        # ad_roi = 1500 / 300 = 5.000000, acos = 300 / 1500 = 0.200000, refund_rate = 150 / 1500 = 0.100000
        result = self.tools.query_finance(store="旗舰店", sku="SKU-001", days=7, platform="tmall")

        self.assertTrue(result["is_complete"])
        self.assertEqual(result["missing_fields"], [])
        self.assertEqual(result["missing_row_counts"], {})
        self.assertEqual(result["scope"]["row_count"], 2)
        self.assertEqual(result["scope"]["platform"], "tmall")

        summary = result["summary"]
        self.assertEqual(summary["sales"], Decimal("1500.00"))
        self.assertEqual(summary["product_cost"], Decimal("600.00"))
        self.assertEqual(summary["ad_spend"], Decimal("300.00"))
        self.assertEqual(summary["platform_fee"], Decimal("75.00"))
        self.assertEqual(summary["logistics_fee"], Decimal("45.00"))
        self.assertEqual(summary["refund_amount"], Decimal("150.00"))
        self.assertEqual(summary["gross_profit"], Decimal("750.00"))
        self.assertEqual(summary["gross_margin"], Decimal("0.500000"))
        self.assertEqual(summary["net_profit"], Decimal("330.00"))
        self.assertEqual(summary["net_margin"], Decimal("0.220000"))
        self.assertEqual(summary["ad_roi"], Decimal("5.000000"))
        self.assertEqual(summary["breakeven_roi"], Decimal("2.000000"))
        self.assertFalse(summary["loss_making_ad_warning"])
        self.assertEqual(summary["ad_roi_status"], "healthy")
        self.assertEqual(summary["acos"], Decimal("0.200000"))
        self.assertEqual(summary["refund_rate"], Decimal("0.100000"))
        self.assertIn("gross_profit", summary["formulas"])
        self.assertIn("net_profit", summary["formulas"])
        self.assertIn("breakeven_roi", summary["formulas"])
        self.assertIn("breakeven_roi", FINANCE_FORMULAS)
        self.assertEqual(len(result["daily"]), 2)
        self.assertEqual(len(result["by_platform"]), 1)
        self.assertEqual(result["by_platform"][0]["platform"], "tmall")

    def test_partial_day_missing_logistics_fee_does_not_estimate_zero(self) -> None:
        """仅部分天缺失 logistics_fee 时，严禁按 0 估算：net_profit/net_margin 为 None，但毛利和 ROI/ACOS 可精确计算。"""
        rows = [
            StoreDaily(
                day=date(2026, 3, 1),
                store="旗舰店",
                sku="SKU-002",
                platform="jd",
                sales=Decimal("1000.00"),
                product_cost=Decimal("400.00"),
                ad_spend=Decimal("250.00"),
                platform_fee=Decimal("50.00"),
                logistics_fee=Decimal("20.00"),
                refund_amount=Decimal("100.00"),
            ),
            StoreDaily(
                day=date(2026, 3, 2),
                store="旗舰店",
                sku="SKU-002",
                platform="jd",
                sales=Decimal("1000.00"),
                product_cost=Decimal("400.00"),
                ad_spend=Decimal("250.00"),
                platform_fee=Decimal("50.00"),
                logistics_fee=None,  # 仅第二天缺失物流费
                refund_amount=Decimal("100.00"),
            ),
        ]
        self._insert_rows(rows)

        result = self.tools.query_profit(store="旗舰店", sku="SKU-002", days=7)
        self.assertFalse(result["is_complete"])
        self.assertEqual(result["missing_fields"], ["logistics_fee"])
        self.assertEqual(result["missing_row_counts"], {"logistics_fee": 1})
        self.assertIn("logistics_fee", result["notice"])

        summary = result["summary"]
        self.assertIsNone(summary["logistics_fee"])
        self.assertIsNone(summary["net_profit"])
        self.assertIsNone(summary["net_margin"])
        # 独立完整字段对应的毛利、ROI、ACOS、退款损耗率仍精确计算
        self.assertEqual(summary["gross_profit"], Decimal("1000.00"))
        self.assertEqual(summary["gross_margin"], Decimal("0.500000"))
        self.assertEqual(summary["ad_roi"], Decimal("4.000000"))
        self.assertEqual(summary["acos"], Decimal("0.250000"))
        self.assertEqual(summary["refund_rate"], Decimal("0.100000"))

    def test_missing_product_cost_blocks_gross_and_net_profit_but_keeps_ad_metrics(self) -> None:
        """全部缺失 product_cost 时，毛利/毛利率/净利/净利率必须为 None，而 ad_roi/acos/refund_rate 仍可计算。"""
        rows = [
            StoreDaily(
                day=date(2026, 3, 5),
                store="抖音店",
                sku="SKU-003",
                platform="douyin",
                sales=Decimal("800.00"),
                product_cost=None,
                ad_spend=Decimal("200.00"),
                platform_fee=Decimal("40.00"),
                logistics_fee=Decimal("24.00"),
                refund_amount=Decimal("80.00"),
            ),
        ]
        metrics = calculate_finance_metrics(rows)
        self.assertFalse(metrics["is_complete"])
        self.assertEqual(metrics["missing_fields"], ["product_cost"])
        self.assertEqual(metrics["missing_row_counts"], {"product_cost": 1})
        self.assertIsNone(metrics["product_cost"])
        self.assertIsNone(metrics["gross_profit"])
        self.assertIsNone(metrics["gross_margin"])
        self.assertIsNone(metrics["net_profit"])
        self.assertIsNone(metrics["net_margin"])
        self.assertEqual(metrics["ad_roi"], Decimal("4.000000"))
        self.assertIsNone(metrics["breakeven_roi"])
        self.assertFalse(metrics["loss_making_ad_warning"])
        self.assertEqual(metrics["ad_roi_status"], "insufficient_data")
        self.assertEqual(metrics["acos"], Decimal("0.250000"))
        self.assertEqual(metrics["refund_rate"], Decimal("0.100000"))
        self.assertIsNotNone(metrics["missing_notice"])

    def test_tool_schema_validation_for_profit_and_finance(self) -> None:
        """校验 query_profit/query_finance 的 schema 参数合法性与非法字段拦截。"""
        self.assertIn("query_profit", LOCAL_TOOLS)
        self.assertIn("query_finance", LOCAL_TOOLS)

        for name in ("query_profit", "query_finance"):
            schema = tool_schema(name)
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["properties"]["days"]["minimum"], 1)
            self.assertEqual(schema["properties"]["days"]["maximum"], 365)

            valid = tool_arguments(
                schema,
                json.dumps({"store": "旗舰店", "sku": "SKU-001", "days": 90, "platform": "tmall"}),
            )
            self.assertEqual(valid["platform"], "tmall")
            self.assertEqual(valid["days"], 90)

            # 非法额外字段应被拦截
            with self.assertRaises(McpError):
                tool_arguments(schema, json.dumps({"platform": "tmall", "unknown_field": 123}))

            # 越界 days 应被拦截
            with self.assertRaises(McpError):
                tool_arguments(schema, json.dumps({"days": 400}))

    def test_platform_filtering_and_chat_graph_execute_local_evidence(self) -> None:
        """验证按 platform 过滤、create_chat_tools 包装及 ChatGraph._execute_local 证据判定。"""
        self._insert_rows(
            [
                StoreDaily(
                    day=date(2026, 3, 10),
                    store="多平台店",
                    sku="SKU-A",
                    platform="tmall",
                    sales=Decimal("1000.00"),
                    product_cost=Decimal("500.00"),
                    ad_spend=Decimal("100.00"),
                    platform_fee=Decimal("50.00"),
                    logistics_fee=Decimal("20.00"),
                    refund_amount=Decimal("50.00"),
                ),
                StoreDaily(
                    day=date(2026, 3, 10),
                    store="多平台店",
                    sku="SKU-B",
                    platform="pdd",
                    sales=Decimal("600.00"),
                    product_cost=Decimal("300.00"),
                    ad_spend=Decimal("60.00"),
                    platform_fee=Decimal("18.00"),
                    logistics_fee=Decimal("12.00"),
                    refund_amount=Decimal("30.00"),
                ),
            ]
        )

        # 按 platform 大小写不敏感过滤
        pdd_res = self.tools.query_finance(platform="PDD", days=30)
        self.assertEqual(pdd_res["scope"]["platform"], "pdd")
        self.assertEqual(pdd_res["scope"]["row_count"], 1)
        self.assertEqual(pdd_res["summary"]["sales"], Decimal("600.00"))
        self.assertEqual(pdd_res["summary"]["net_profit"], Decimal("180.00"))
        self.assertEqual([item["platform"] for item in pdd_res["by_platform"]], ["pdd"])

        # LangChain 工具列表包含 query_profit 与 query_finance
        lc_tools = create_chat_tools(self.tools)
        lc_names = {getattr(t, "name", "") for t in lc_tools}
        if lc_tools:
            self.assertIn("query_profit", lc_names)
            self.assertIn("query_finance", lc_names)

        # ChatGraph._execute_local 证据判定为 True
        graph = ChatGraph(self.sessions, _DummyLLM())
        raw_json, is_evidence = asyncio.run(
            graph._execute_local("query_profit", json.dumps({"platform": "tmall", "days": 30}))
        )
        self.assertTrue(is_evidence)
        parsed = json.loads(raw_json)
        self.assertEqual(parsed["scope"]["platform"], "tmall")
        self.assertEqual(parsed["scope"]["row_count"], 1)
        self.assertEqual(parsed["summary"]["net_profit"], "280.00")

        # CHAT_PROMPT 包含财务反幻觉提示
        self.assertIn("query_profit", CHAT_PROMPT)
        self.assertIn("query_finance", CHAT_PROMPT)
        self.assertIn("严禁将缺失字段按 0 估算", CHAT_PROMPT)

    def test_empty_data_scenario_returns_none_metrics_and_non_empty_scope(self) -> None:
        """无数据场景返回全 None 指标、is_complete=False、可读提示，且 scope 非空满足证据判定。"""
        empty_metrics = calculate_finance_metrics([])
        self.assertFalse(empty_metrics["is_complete"])
        self.assertEqual(empty_metrics["row_count"], 0)
        for key in (
            "sales",
            "product_cost",
            "ad_spend",
            "platform_fee",
            "logistics_fee",
            "refund_amount",
            "gross_profit",
            "gross_margin",
            "net_profit",
            "net_margin",
            "ad_roi",
            "breakeven_roi",
            "acos",
            "refund_rate",
        ):
            self.assertIsNone(empty_metrics[key])
        self.assertFalse(empty_metrics["loss_making_ad_warning"])
        self.assertEqual(empty_metrics["ad_roi_status"], "insufficient_data")
        self.assertTrue(empty_metrics["missing_notice"])

        res = self.tools.query_finance(store="不存在的店铺", days=14, platform="taobao")
        self.assertFalse(res["is_complete"])
        self.assertEqual(res["scope"]["row_count"], 0)
        self.assertEqual(res["scope"]["store"], "不存在的店铺")
        self.assertEqual(res["scope"]["platform"], "taobao")
        self.assertEqual(res["scope"]["days"], 14)
        self.assertEqual(res["daily"], [])
        self.assertEqual(res["by_platform"], [])
        self.assertTrue(res["notice"])
        self.assertTrue(res["anti_hallucination_rule"])

        graph = ChatGraph(self.sessions, _DummyLLM())
        _, is_evidence = asyncio.run(
            graph._execute_local("query_finance", json.dumps({"store": "不存在的店铺"}))
        )
        self.assertTrue(is_evidence)

    def test_breakeven_roi_precision_and_loss_making_warning_boundaries(self) -> None:
        """校验 breakeven_roi 精确计算、gross_margin<=0 返回 None、亏本投放预警边界及工具透传。"""
        # 1) 精确 ROUND_HALF_UP：sales=1000, refund=160, product_cost=600 -> gross_profit=240, gross_margin=0.240000
        # breakeven_roi = 1 / 0.24 = 4.1666666... -> 4.166667
        # ad_spend=300 -> ad_roi = 1000 / 300 = 3.333333 < 4.166667 -> loss_making_ad_warning=True
        loss_row = StoreDaily(
            day=date(2026, 3, 20),
            store="测试店",
            sku="SKU-LOSS",
            platform="tmall",
            sales=Decimal("1000.00"),
            product_cost=Decimal("600.00"),
            ad_spend=Decimal("300.00"),
            platform_fee=Decimal("50.00"),
            logistics_fee=Decimal("20.00"),
            refund_amount=Decimal("160.00"),
        )
        loss_metrics = calculate_finance_metrics([loss_row])
        self.assertEqual(loss_metrics["gross_margin"], Decimal("0.240000"))
        self.assertEqual(loss_metrics["breakeven_roi"], Decimal("4.166667"))
        self.assertEqual(loss_metrics["ad_roi"], Decimal("3.333333"))
        self.assertTrue(loss_metrics["loss_making_ad_warning"])
        self.assertEqual(loss_metrics["ad_roi_status"], "loss_making")

        # 2) 恰好保本边界：ad_roi == breakeven_roi (2.000000) -> 不触发亏本预警
        even_row = StoreDaily(
            day=date(2026, 3, 21),
            store="测试店",
            sku="SKU-EVEN",
            platform="jd",
            sales=Decimal("1000.00"),
            product_cost=Decimal("400.00"),
            ad_spend=Decimal("500.00"),
            platform_fee=Decimal("30.00"),
            logistics_fee=Decimal("20.00"),
            refund_amount=Decimal("100.00"),
        )
        even_metrics = calculate_finance_metrics([even_row])
        self.assertEqual(even_metrics["gross_margin"], Decimal("0.500000"))
        self.assertEqual(even_metrics["breakeven_roi"], Decimal("2.000000"))
        self.assertEqual(even_metrics["ad_roi"], Decimal("2.000000"))
        self.assertFalse(even_metrics["loss_making_ad_warning"])
        self.assertEqual(even_metrics["ad_roi_status"], "healthy")

        # 3) gross_margin <= 0 时 breakeven_roi 为 None，不触发亏本预警，状态为 insufficient_data
        zero_margin_row = StoreDaily(
            day=date(2026, 3, 22),
            store="测试店",
            sku="SKU-NEG",
            platform="pdd",
            sales=Decimal("1000.00"),
            product_cost=Decimal("900.00"),
            ad_spend=Decimal("100.00"),
            platform_fee=Decimal("20.00"),
            logistics_fee=Decimal("10.00"),
            refund_amount=Decimal("200.00"),
        )
        neg_metrics = calculate_finance_metrics([zero_margin_row])
        self.assertLess(neg_metrics["gross_margin"], Decimal("0"))
        self.assertIsNone(neg_metrics["breakeven_roi"])
        self.assertFalse(neg_metrics["loss_making_ad_warning"])
        self.assertEqual(neg_metrics["ad_roi_status"], "insufficient_data")

        # 4) ad_spend == 0 时 ad_roi 为 None，不触发亏本预警，状态为 insufficient_data
        zero_ad_row = StoreDaily(
            day=date(2026, 3, 23),
            store="测试店",
            sku="SKU-NOAD",
            platform="taobao",
            sales=Decimal("1000.00"),
            product_cost=Decimal("400.00"),
            ad_spend=Decimal("0.00"),
            platform_fee=Decimal("20.00"),
            logistics_fee=Decimal("10.00"),
            refund_amount=Decimal("50.00"),
        )
        zero_ad_metrics = calculate_finance_metrics([zero_ad_row])
        self.assertIsNone(zero_ad_metrics["ad_roi"])
        self.assertIsNotNone(zero_ad_metrics["breakeven_roi"])
        self.assertFalse(zero_ad_metrics["loss_making_ad_warning"])
        self.assertEqual(zero_ad_metrics["ad_roi_status"], "insufficient_data")

        # 5) _build_finance_report 透传新字段到 summary / daily / by_platform
        self._insert_rows([loss_row])
        report = self.tools.query_finance(store="测试店", sku="SKU-LOSS", days=7)
        self.assertEqual(report["summary"]["breakeven_roi"], Decimal("4.166667"))
        self.assertTrue(report["summary"]["loss_making_ad_warning"])
        self.assertEqual(report["summary"]["ad_roi_status"], "loss_making")
        self.assertEqual(report["daily"][0]["breakeven_roi"], Decimal("4.166667"))
        self.assertTrue(report["daily"][0]["loss_making_ad_warning"])
        self.assertEqual(report["daily"][0]["ad_roi_status"], "loss_making")
        self.assertEqual(report["by_platform"][0]["breakeven_roi"], Decimal("4.166667"))
        self.assertTrue(report["by_platform"][0]["loss_making_ad_warning"])
        self.assertEqual(report["by_platform"][0]["ad_roi_status"], "loss_making")


if __name__ == "__main__":
    unittest.main()
