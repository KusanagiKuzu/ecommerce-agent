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
from app.metrics.calculator import calculate_finance_metrics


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
        self.assertEqual(summary["acos"], Decimal("0.200000"))
        self.assertEqual(summary["refund_rate"], Decimal("0.100000"))
        self.assertIn("gross_profit", summary["formulas"])
        self.assertIn("net_profit", summary["formulas"])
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
            "acos",
            "refund_rate",
        ):
            self.assertIsNone(empty_metrics[key])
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


if __name__ == "__main__":
    unittest.main()
