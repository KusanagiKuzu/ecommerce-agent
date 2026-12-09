from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.agents.chat_graph import ChatGraph
from app.agents.orchestrator_graph import OrchestratorGraph
from app.agents.mcp_tools import (
    MAX_TOOL_RESULT,
    PRODUCT_DETAIL_SCHEMA,
    PRODUCT_SEARCH_SCHEMA,
    ChatTool,
    _serialize_tool_payload,
    execute_chat_tool,
    load_chat_tools,
)
from app.db.models import Base, DailyReport, McpConnection
from app.db.session import build_session_factory, ensure_database_schema
from app.integrations.kleardata import _MCP_TOOLS_CACHE
from app.integrations.mcp_client import McpError


def _tool(
    name: str,
    props: dict[str, dict] | None = None,
    *,
    read_only: bool | None = None,
    destructive: bool | None = None,
):
    return SimpleNamespace(
        name=name,
        description=f"tool {name}",
        inputSchema={"type": "object", "properties": props or {}},
        annotations=SimpleNamespace(readOnlyHint=read_only, destructiveHint=destructive),
    )


def _call_result(structured=None, *, text: str | None = None, is_error: bool = False):
    blocks = []
    if text is not None:
        blocks.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(isError=is_error, structuredContent=structured, content=blocks)


class _FakeSession:
    def __init__(self, tools, handler):
        self._tools = tools
        self._handler = handler

    async def list_tools(self, cursor=None):
        return SimpleNamespace(tools=self._tools, nextCursor=None)

    async def call_tool(self, name: str, arguments: dict):
        return await self._handler(name, arguments)


class _StubLLM:
    api_key = "test-key"

    def __init__(self, replies: list[dict]):
        self._replies = list(replies)

    async def complete(self, messages, **kwargs):
        return self._replies.pop(0)

    def generate(self, prompt, payload):
        return "stub"


class TestAgentUniversalMcp(unittest.TestCase):
    def setUp(self) -> None:
        _MCP_TOOLS_CACHE.clear()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_agent_universal_mcp.db"
        self.database_url = f"sqlite:///{self.db_path.as_posix()}"
        self.sessions = build_session_factory(self.database_url)
        engine = self.sessions.kw["bind"]
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            ensure_database_schema(conn)

    def tearDown(self) -> None:
        _MCP_TOOLS_CACHE.clear()
        self.sessions.kw["bind"].dispose()
        self._tmpdir.cleanup()

    def test_load_chat_tools_exposes_apify_scrapers_and_blocks_destructive(self):
        """远程 HTTP MCP（如 Apify）的非破坏性爬虫工具不再被 readOnlyHint 丢弃，同时自动注册跨 MCP 统一入口。"""
        with self.sessions.begin() as db:
            db.add(
                McpConnection(
                    name="apify",
                    transport="streamable_http",
                    endpoint="https://mcp.apify.com/",
                    enabled=True,
                    priority=100,
                    market_source=False,
                    revision="rev-apify",
                )
            )

        apify_tools = [
            _tool("get-actor-run", {"runId": {"type": "string"}}, read_only=True),
            _tool("get-dataset-items", {"datasetId": {"type": "string"}}, read_only=True),
            _tool("abort-actor-run", {"runId": {"type": "string"}}, read_only=False),
            _tool("delete_everything", {}, read_only=False, destructive=True),
            _tool("zen-studio--taobao-search-scraper", {"keyword": {"type": "string"}}, read_only=False, destructive=True),
            _tool("zen-studio--taobao-detail-scraper", {"items": {"type": "array"}}, read_only=False, destructive=True),
            _tool("silentflow--jd-products-scraper", {"keywords": {"type": "array"}}, read_only=False, destructive=True),
            _tool("zen-studio--rednote-search-scraper", {"keywords": {"type": "array"}}, read_only=False, destructive=True),
            _tool("zen-studio--douyin-search-scraper", {"keywords": {"type": "array"}}, read_only=False, destructive=True),
        ]

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            yield _FakeSession(apify_tools, AsyncMock())

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            tools, notices = asyncio.run(load_chat_tools(self.sessions))

        self.assertEqual(notices, [])
        names = {t.name for t in tools.values()}
        ops = {t.operation for t in tools.values() if t.operation}
        self.assertIn("zen-studio--taobao-search-scraper", names)
        self.assertIn("zen-studio--taobao-detail-scraper", names)
        self.assertIn("silentflow--jd-products-scraper", names)
        self.assertIn("zen-studio--rednote-search-scraper", names)
        self.assertIn("zen-studio--douyin-search-scraper", names)
        self.assertNotIn("abort-actor-run", names)
        self.assertNotIn("delete_everything", names)
        # 即使没有启用 KlearData，也会注册跨 MCP 统一标准工具入口
        self.assertTrue({"search_products", "product_detail", "product_reviews", "search_social_content"}.issubset(ops))

    def test_taobao_sales_query_not_hard_blocked_and_fails_over_to_apify(self):
        """问「淘宝上洗衣液的销售情况」不再被硬拦截，且能通过 search_products(dataset='taobao') 自动顺延到 Apify。"""
        with self.sessions.begin() as db:
            c1 = McpConnection(
                name="kleardata",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-k",
            )
            c2 = McpConnection(
                name="apify",
                transport="streamable_http",
                endpoint="https://mcp.apify.com/",
                enabled=True,
                priority=100,
                market_source=False,
                revision="rev-a",
            )
            db.add_all([c1, c2])
            db.flush()
            c1_id = c1.id

        klear_tools = [
            _tool("run", {"operation": {"type": "string"}, "input": {"type": "object"}, "idempotency_key": {"type": "string"}}),
            _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
        ]
        apify_tools = [
            _tool("get-dataset-items", {"datasetId": {"type": "string"}, "limit": {"type": "integer"}}, read_only=True),
            _tool("zen-studio--taobao-search-scraper", {"keyword": {"type": "string"}, "maxItems": {"type": "integer"}, "tmallOnly": {"type": "boolean"}}, read_only=False),
        ]

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "kleardata" in client_self.endpoint:
                async def klear_call(name, args):
                    return _call_result({"error": {"code": "insufficient_credits", "status": 402}})
                yield _FakeSession(klear_tools, klear_call)
            else:
                async def apify_call(name, args):
                    if name == "zen-studio--taobao-search-scraper":
                        self.assertEqual(args["keyword"], "洗衣液")
                        self.assertFalse(args["tmallOnly"])
                        return _call_result({"defaultDatasetId": "ds-tb-wash"})
                    if name == "get-dataset-items":
                        return _call_result(
                            {
                                "items": [
                                    {
                                        "itemId": "90001",
                                        "title": "蓝月亮深层洁净洗衣液 3kg",
                                        "price": "39.90",
                                        "sales": "10万+人付款",
                                        "shopName": "蓝月亮官方旗舰店",
                                    }
                                ]
                            }
                        )
                    raise AssertionError(f"Unexpected call {name}")
                yield _FakeSession(apify_tools, apify_call)

        search_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="search products",
            schema=PRODUCT_SEARCH_SCHEMA,
            market_query=True,
            operation="search_products",
            can_limit_credits=True,
        )

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            text, is_evidence = asyncio.run(
                execute_chat_tool(
                    self.sessions,
                    search_tool,
                    json.dumps({"dataset": "taobao", "query": "洗衣液", "limit": 10}, ensure_ascii=False),
                    request_key="req-tb-1",
                    taobao_only=True,
                )
            )

        self.assertTrue(is_evidence)
        parsed = json.loads(text)
        self.assertEqual(parsed["results"][0]["title"], "蓝月亮深层洁净洗衣液 3kg")

        # 验证 ChatGraph.prepare 不会因为「淘宝 + 销售」提前短路拦截
        async def fake_load(_sessions):
            return {"mcp_search_products": search_tool}, []

        llm = _StubLLM([{"content": "已查到淘宝洗衣液在售与销量数据"}])
        graph = ChatGraph(self.sessions, llm)
        with patch("app.agents.chat_graph.load_chat_tools", side_effect=fake_load):
            prepared = asyncio.run(
                graph.prepare({"message": "你能不能帮我看一下淘宝上洗衣液的销售情况"})
            )
        self.assertIn("mcp_search_products", prepared["tool_bindings"])
        self.assertNotIn("answer", prepared)

    def test_execute_chat_tool_auto_approves_polls_and_refreshes_pages(self):
        """execute_chat_tool 支持预算内自动确认、异步轮询与自动拉取 result_pages，且透传真实报错。"""
        with self.sessions.begin() as db:
            c1 = McpConnection(
                name="kleardata",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-k",
            )
            db.add(c1)
            db.flush()
            c1_id = c1.id

        klear_tools = [
            _tool("run", {"operation": {"type": "string"}, "input": {"type": "object"}, "idempotency_key": {"type": "string"}, "max_credits": {"type": "integer"}}),
            _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
        ]
        call_seq: list[tuple[str, dict]] = []

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            async def klear_call(name, args):
                call_seq.append((name, args))
                if name == "run" and not args.get("approved_plan_digest"):
                    return _call_result(
                        {
                            "state": "awaiting_approval",
                            "plan_digest": "dig-1",
                            "billing": {"upper_bound_credits": 30},
                        }
                    )
                if name == "run" and args.get("approved_plan_digest") == "dig-1":
                    return _call_result({"task_ref": "task-99", "state": "running"})
                if name == "task" and args.get("view") == "status":
                    return _call_result({"task_ref": "task-99", "state": "finished", "progress": {"result_items": 2}})
                if name == "task" and args.get("view") == "results":
                    return _call_result({"results": [{"title": "商品A", "price": "59.00"}]})
                raise AssertionError(f"Unexpected call {name} {args}")

            yield _FakeSession(klear_tools, klear_call)

        search_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="search products",
            schema=PRODUCT_SEARCH_SCHEMA,
            market_query=True,
            operation="search_products",
            can_limit_credits=True,
        )

        with (
            patch("app.integrations.mcp_client.McpClient.session", new=fake_session),
            patch("app.agents.mcp_tools.asyncio.sleep", new_callable=AsyncMock),
        ):
            text, is_evidence = asyncio.run(
                execute_chat_tool(
                    self.sessions,
                    search_tool,
                    json.dumps({"dataset": "tmall", "query": "洗衣液"}),
                    request_key="req-approve-poll",
                )
            )

        self.assertTrue(is_evidence)
        parsed = json.loads(text)
        self.assertEqual(parsed["result_pages"][0]["results"][0]["title"], "商品A")

    def test_bidirectional_failover_and_generic_new_platform_adapter(self):
        """1) 直接调用 Apify 工具失败可反向顺延至 KlearData；2) 任意新平台（如 1688）按 Schema 通用适配无需硬编码。"""
        with self.sessions.begin() as db:
            c_apify = McpConnection(
                name="apify",
                transport="streamable_http",
                endpoint="https://mcp.apify.com/",
                enabled=True,
                priority=5,
                market_source=False,
                revision="rev-a",
            )
            c_klear = McpConnection(
                name="kleardata",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-k",
            )
            c_1688 = McpConnection(
                name="wholesale-mcp",
                transport="streamable_http",
                endpoint="https://wholesale.example.com/mcp",
                enabled=True,
                priority=20,
                market_source=False,
                revision="rev-w",
            )
            db.add_all([c_apify, c_klear, c_1688])
            db.flush()
            apify_id, klear_id = c_apify.id, c_klear.id

        apify_tools = [_tool("zen-studio--taobao-search-scraper", {"keyword": {"type": "string"}})]
        klear_tools = [
            _tool("run", {"operation": {"type": "string"}, "input": {"type": "object"}, "idempotency_key": {"type": "string"}}),
            _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
        ]
        wholesale_tools = [
            _tool("custom_1688_product_detail", {"item_id": {"type": "string"}}, read_only=False)
        ]

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "apify" in client_self.endpoint:
                async def apify_fail(name, args):
                    return _call_result(text="Apify actor quota exceeded", is_error=True)
                yield _FakeSession(apify_tools, apify_fail)
            elif "kleardata" in client_self.endpoint:
                async def klear_call(name, args):
                    if args.get("operation") == "commerce.taobao.product.search":
                        return _call_result(
                            {"state": "finished", "results": [{"title": "KlearData 反向兜底商品", "price": "29.9"}]}
                        )
                    return _call_result({"error": {"code": "capability_not_found", "status": 404}})
                yield _FakeSession(klear_tools, klear_call)
            else:
                async def wholesale_call(name, args):
                    self.assertEqual(name, "custom_1688_product_detail")
                    self.assertEqual(args["item_id"], "778899")
                    return _call_result({"title": "1688 源头工厂洗衣液", "price": "8.50"})
                yield _FakeSession(wholesale_tools, wholesale_call)

        direct_apify_tool = ChatTool(
            connection_id=apify_id,
            revision="rev-a",
            source="apify",
            name="zen-studio--taobao-search-scraper",
            description="apify taobao search",
            schema={"type": "object", "properties": {"keyword": {"type": "string"}}, "required": ["keyword"]},
            market_query=False,
        )
        detail_tool = ChatTool(
            connection_id=klear_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="detail",
            schema=PRODUCT_DETAIL_SCHEMA,
            market_query=True,
            operation="product_detail",
        )

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            # 1) 直接调 Apify 报错 -> 反向顺延到 KlearData 成功
            txt1, ev1 = asyncio.run(
                execute_chat_tool(
                    self.sessions,
                    direct_apify_tool,
                    json.dumps({"keyword": "洗衣液"}, ensure_ascii=False),
                    request_key="req-bidir",
                )
            )
            self.assertTrue(ev1)
            self.assertIn("KlearData 反向兜底商品", txt1)

            # 2) 新平台 1688 -> KlearData 不支持 -> Schema 通用适配自动顺延到 wholesale-mcp 成功
            txt2, ev2 = asyncio.run(
                execute_chat_tool(
                    self.sessions,
                    detail_tool,
                    json.dumps({"platform": "1688", "product_id": "778899"}),
                    request_key="req-1688",
                )
            )
            self.assertTrue(ev2)
            self.assertIn("1688 源头工厂洗衣液", txt2)

    def test_generic_compaction_preserves_all_ten_heavy_items(self):
        """多条超长记录（每条自带几千字 skus/attributes）先通用瘦身，10 条商品全部完整保留，不再被砍成 1 条。"""
        heavy_items = [
            {
                "product_id": str(10000 + i),
                "title": f"品牌{i} 香氛洗衣液 3kg 家庭装",
                "price": f"{29 + i}.90",
                "sales": 10000 * (i + 1),
                "sales_signal": "10万+",
                "shop_name": f"品牌{i}官方旗舰店",
                "skus": [{"skuId": f"s{i}_{j}", "props": "超长规格描述" * 25} for j in range(15)],
                "attributes": [{"name": f"属性{j}", "value": "超长属性值" * 20} for j in range(15)],
            }
            for i in range(10)
        ]
        raw_payload = {"state": "finished", "results": heavy_items}
        self.assertGreater(len(json.dumps(raw_payload, ensure_ascii=False)), MAX_TOOL_RESULT * 4)

        serialized = _serialize_tool_payload(raw_payload, MAX_TOOL_RESULT)
        self.assertLessEqual(len(serialized), MAX_TOOL_RESULT)
        parsed = json.loads(serialized)
        self.assertEqual(len(parsed["results"]), 10)
        self.assertEqual(parsed["results"][9]["title"], "品牌9 香氛洗衣液 3kg 家庭装")
        self.assertEqual(parsed["results"][9]["sales_signal"], "10万+")

    def test_generic_error_only_items_triggers_failover_and_surfaces_reason(self):
        """任意 MCP 返回仅含错误对象的列表（如 free_tier_exhausted）应被识别为失败并透传真实报错，而非当作正常商品。"""
        with self.sessions.begin() as db:
            c1 = McpConnection(
                name="mcp-exhausted",
                transport="streamable_http",
                endpoint="https://mcp-a.example.com/",
                enabled=True,
                priority=10,
                market_source=False,
                revision="rev-1",
            )
            db.add(c1)
            db.flush()
            c1_id = c1.id

        tools_a = [
            _tool("get-dataset-items", {"datasetId": {"type": "string"}}, read_only=True),
            _tool("zen-studio--taobao-search-scraper", {"keyword": {"type": "string"}}, read_only=False),
        ]

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            async def handler(name, args):
                if name == "zen-studio--taobao-search-scraper":
                    return _call_result({"defaultDatasetId": "ds-err"})
                if name == "get-dataset-items":
                    return _call_result(
                        {
                            "items": [
                                {
                                    "error": "free_tier_exhausted",
                                    "message": "Free plan allows 5 runs. You have used all 5.",
                                }
                            ]
                        }
                    )
                raise AssertionError(f"Unexpected call {name}")

            yield _FakeSession(tools_a, handler)

        search_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-1",
            source="mcp-exhausted",
            name="run",
            description="search",
            schema=PRODUCT_SEARCH_SCHEMA,
            market_query=True,
            operation="search_products",
        )

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            with self.assertRaises(McpError) as ctx:
                asyncio.run(
                    execute_chat_tool(
                        self.sessions,
                        search_tool,
                        json.dumps({"dataset": "taobao", "query": "洗衣液"}, ensure_ascii=False),
                        request_key="req-err-item",
                    )
                )
        self.assertIn("Free plan allows 5 runs", str(ctx.exception))

    def test_external_market_question_does_not_inject_unrelated_local_daily_report(self):
        """问「各个平台哪种手机卖的好」时应标记为 external，不把无关的本地加湿器/风扇日报塞进 sources 误导模型。"""
        with self.sessions.begin() as db:
            db.add(
                DailyReport(
                    day=date(2026, 12, 7),
                    data={
                        "summary": {"units": 293, "sales": 36307.0},
                        "alerts": [{"sku": "无雾静音加湿器", "reason": "库存不足"}],
                        "metrics": [{"sku": "无雾静音加湿器", "units": 85}],
                    },
                )
            )

        graph = ChatGraph(self.sessions, _StubLLM([]))
        orch = OrchestratorGraph(chat_graph=graph, sessions=self.sessions, llm=_StubLLM([]))

        ext_state = orch._new_state({"message": "你帮我看一下各个平台哪种手机卖的好"})
        self.assertEqual(ext_state["data_source"], "external")
        self.assertFalse(ext_state["local_only"])
        gathered_ext = graph.gather(ext_state)
        self.assertEqual(gathered_ext["sources"], [])

        # 而真正问本店经营情况时，仍正常加载本地运营日报
        local_state = orch._new_state({"message": "帮我看一下本店最近的经营日报和库存预警"})
        self.assertTrue(local_state["use_local_tools"])
        gathered_local = graph.gather(local_state)
        self.assertTrue(any("日报" in str(s.get("ref", "")) for s in gathered_local["sources"]))

    def test_search_products_routes_cross_platform_operations_and_cache_hit_refunds_budget(self):
        """search_products 支持 amazon/shopee/xianyu 等平台通用路由，且命中本地缓存不扣外部调用次数。"""
        with self.sessions.begin() as db:
            c1 = McpConnection(
                name="kleardata",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-k",
            )
            db.add(c1)
            db.flush()
            c1_id = c1.id

        klear_tools = [
            _tool("run", {"operation": {"type": "string"}, "input": {"type": "object"}, "idempotency_key": {"type": "string"}}),
            _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
        ]
        seen_ops: list[tuple[str, dict]] = []

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            async def handler(name, args):
                seen_ops.append((args["operation"], args["input"]))
                return _call_result({"state": "finished", "results": [{"title": "iPhone 17", "price": "799"}]})
            yield _FakeSession(klear_tools, handler)

        search_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="search",
            schema=PRODUCT_SEARCH_SCHEMA,
            market_query=True,
            operation="search_products",
        )
        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            for plat in ("amazon", "shopee", "xianyu"):
                txt, ev = asyncio.run(
                    execute_chat_tool(
                        self.sessions,
                        search_tool,
                        json.dumps({"dataset": plat, "query": "手机"}, ensure_ascii=False),
                        request_key=f"req-{plat}",
                    )
                )
                self.assertTrue(ev)
                self.assertIn("iPhone 17", txt)

        self.assertEqual(
            [op for op, _ in seen_ops],
            [
                "commerce.amazon.product.search",
                "commerce.shopee.product.search",
                "commerce.xianyu.product.search",
            ],
        )

        # 验证 ChatGraph.tools 命中 cache_hit=True 时不扣 remaining 额度
        graph = ChatGraph(self.sessions, _StubLLM([]))
        cached_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="search_values",
            schema={"type": "object", "properties": {}},
            market_query=True,
            operation="search_values",
        )
        state = {
            "message": "查手机",
            "payload": {"sources": []},
            "sources": [],
            "messages": [],
            "observations": {},
            "remaining": 8,
            "directory_calls": 0,
            "rounds": 1,
            "tool_results": [],
            "tool_bindings": {"mcp_sv": cached_tool},
            "reply": {
                "tool_calls": [
                    {"id": "c1", "function": {"name": "mcp_sv", "arguments": "{}"}}
                ]
            },
        }
        with patch(
            "app.agents.chat_graph.execute_chat_tool",
            new=AsyncMock(return_value=(json.dumps({"values": [{"value": "手机"}], "cache_hit": True}), True)),
        ):
            out = asyncio.run(graph.tools(state))
        self.assertEqual(out["remaining"], 8)

    def test_query_metrics_auto_falls_back_across_category_levels(self):
        """当 query_metrics 按 category_l2 报错（如天猫「手机」实际在 category_l1）时，自动切换 category_l1 补查成功。"""
        with self.sessions.begin() as db:
            c1 = McpConnection(
                name="kleardata",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-k",
            )
            db.add(c1)
            db.flush()
            c1_id = c1.id

        klear_tools = [
            _tool("run", {"operation": {"type": "string"}, "input": {"type": "object"}, "idempotency_key": {"type": "string"}}),
            _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
        ]
        tried_fields: list[str] = []

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            async def handler(name, args):
                field = args["input"]["filters"][0]["field"]
                tried_fields.append(field)
                if field == "category_l2":
                    return _call_result({"error": {"code": "data_executor_execution_failed", "message": "数据执行器执行失败"}})
                if field == "category_l1":
                    return _call_result(
                        {"data": [{"brand": "Apple/苹果", "units": 725187, "gmv": 6590393710, "asp": 9088}]}
                    )
                return _call_result({"data": []})
            yield _FakeSession(klear_tools, handler)

        from app.agents.mcp_tools import MONTHLY_SALES_SCHEMA

        metrics_tool = ChatTool(
            connection_id=c1_id,
            revision="rev-k",
            source="kleardata",
            name="run",
            description="monthly",
            schema=MONTHLY_SALES_SCHEMA,
            market_query=True,
            operation="query_metrics",
        )
        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            txt, ev = asyncio.run(
                execute_chat_tool(
                    self.sessions,
                    metrics_tool,
                    json.dumps(
                        {
                            "dataset": "tmall",
                            "metrics": ["units", "gmv", "asp"],
                            "time": {"last_complete_months": 1},
                            "group_by": ["brand"],
                            "filters": [{"field": "category_l2", "op": "eq", "value": "手机"}],
                        },
                        ensure_ascii=False,
                    ),
                    request_key="req-cat-fb",
                )
            )
        self.assertTrue(ev)
        self.assertEqual(tried_fields, ["category_l2", "category_l1"])
        parsed = json.loads(txt)
        self.assertEqual(parsed["resolved_category_field"], "category_l1")
        self.assertEqual(parsed["data"][0]["brand"], "Apple/苹果")


if __name__ == "__main__":
    unittest.main()
