from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.automation.scheduler import AutomationScheduler
from app.db.models import Base, McpConnection, Watch, WatchSnapshot
from app.db.session import build_session_factory, ensure_database_schema
from app.env import Settings
from app.integrations.kleardata import (
    KlearData,
    _MCP_TOOLS_CACHE,
    run_detail_with_escalation,
    run_with_failover,
)
from app.integrations.market_platforms import _PLATFORM_CACHE, load_market_platforms
from app.integrations.mcp_client import McpError
from app.main import create_app
from app.analysis.research import social_posts
from app.services.competitors import SHANGHAI, detail_snapshot, watch_search_items


class _DummyLLM:
    api_key = ""


def _tool(name: str, props: dict[str, dict] | None = None, *, read_only: bool | None = True):
    return SimpleNamespace(
        name=name,
        description=name,
        inputSchema={"type": "object", "properties": props or {}},
        annotations=SimpleNamespace(readOnlyHint=read_only),
    )


def _call_result(structured=None, *, text: str | None = None, is_error: bool = False):
    blocks = []
    if text is not None:
        blocks.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(isError=is_error, structuredContent=structured, content=blocks)


def _apify_tools():
    return [
        _tool("get-actor-run", {"runId": {"type": "string"}, "waitSecs": {"type": "integer"}}),
        _tool("get-dataset-items", {"datasetId": {"type": "string"}, "limit": {"type": "integer"}}),
        _tool(
            "zen-studio--taobao-detail-scraper",
            {
                "items": {"type": "array"},
                "fetchReviews": {"type": "boolean"},
                "maxReviewsPerItem": {"type": "integer"},
                "waitSecs": {"type": "integer"},
            },
        ),
        _tool(
            "zen-studio--taobao-search-scraper",
            {
                "keyword": {"type": "string"},
                "maxItems": {"type": "integer"},
                "tmallOnly": {"type": "boolean"},
                "waitSecs": {"type": "integer"},
            },
        ),
        _tool(
            "silentflow--jd-products-scraper",
            {
                "keywords": {"type": "array"},
                "productIds": {"type": "array"},
                "startUrls": {"type": "array"},
                "maxItems": {"type": "integer"},
                "includeDetails": {"type": "boolean"},
                "waitSecs": {"type": "integer"},
            },
        ),
        _tool(
            "zen-studio--rednote-search-scraper",
            {
                "keywords": {"type": "array"},
                "maxResults": {"type": "integer"},
                "includeFullBody": {"type": "boolean"},
                "waitSecs": {"type": "integer"},
            },
        ),
        _tool(
            "zen-studio--douyin-search-scraper",
            {
                "keywords": {"type": "array"},
                "maxResultsPerQuery": {"type": "integer"},
                "waitSecs": {"type": "integer"},
            },
        ),
    ]


def _kleardata_tools():
    return [
        _tool(
            "run",
            {
                "operation": {"type": "string"},
                "input": {"type": "object"},
                "idempotency_key": {"type": "string"},
            },
        ),
        _tool("task", {"task_ref": {"type": "string"}, "view": {"type": "string"}}),
    ]


class _FakeMcpSession:
    def __init__(self, tools, call_handler):
        self._tools = tools
        self._call_handler = call_handler

    async def list_tools(self, cursor=None):
        return SimpleNamespace(tools=self._tools, nextCursor=None)

    async def call_tool(self, name: str, arguments: dict):
        return await self._call_handler(name, arguments)


class TestMultiMcpFailover(unittest.TestCase):
    def setUp(self) -> None:
        _MCP_TOOLS_CACHE.clear()
        _PLATFORM_CACHE.clear()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_multi_mcp.db"
        self.database_url = f"sqlite:///{self.db_path.as_posix()}"
        self.sessions = build_session_factory(self.database_url)
        engine = self.sessions.kw["bind"]
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            ensure_database_schema(conn)
        self.settings = Settings(
            database_url=self.database_url,
            deepseek_key="",
            daily_hour=9,
            scheduler_enabled=False,
        )

    def tearDown(self) -> None:
        _MCP_TOOLS_CACHE.clear()
        _PLATFORM_CACHE.clear()
        self.sessions.kw["bind"].dispose()
        self._tmpdir.cleanup()

    def _make_conn(self, cid: int, name: str, endpoint: str, priority: int):
        return SimpleNamespace(
            id=cid,
            name=name,
            transport="streamable_http",
            endpoint=endpoint,
            command="",
            args=[],
            env={},
            headers={},
            api_key="",
            capabilities={},
            enabled=True,
            priority=priority,
            market_source=(priority == 1),
            revision=f"rev-{cid}",
        )

    def test_detail_failover_from_kleardata_to_apify_taobao_and_jd(self):
        """KlearData 报错或额度用尽后，自动顺延到已启用的 Apify 采集淘宝/京东单品详情并拉取 dataset。"""
        klear_conn = self._make_conn(1, "kleardata", "https://api.kleardata.ai/mcp", 10)
        apify_conn = self._make_conn(3, "apify", "https://mcp.apify.com/", 100)
        klear = KlearData(klear_conn)
        apify = KlearData(apify_conn)
        calls: list[tuple[str, str, dict]] = []

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "kleardata" in client_self.endpoint:
                async def klear_call(name, args):
                    calls.append(("kleardata", name, args))
                    return _call_result(
                        {"error": {"code": "insufficient_credits", "status": 402, "message": "No credits"}}
                    )

                yield _FakeMcpSession(_kleardata_tools(), klear_call)
            else:
                async def apify_call(name, args):
                    calls.append(("apify", name, args))
                    if name == "zen-studio--taobao-detail-scraper":
                        return _call_result(
                            {"runId": "run-tb-1", "status": "RUNNING", "defaultDatasetId": "ds-tb-1"}
                        )
                    if name == "get-actor-run":
                        return _call_result(
                            {"runId": "run-tb-1", "status": "SUCCEEDED", "defaultDatasetId": "ds-tb-1"}
                        )
                    if name == "get-dataset-items" and args["datasetId"] == "ds-tb-1":
                        return _call_result(
                            {
                                "items": [
                                    {
                                        "title": "无线静音鼠标 Apify 抓取",
                                        "currentPrice": "19.90",
                                        "originalPrice": "39.90",
                                        "shopName": "顺延测试旗舰店",
                                        "mainImage": "https://img.alicdn.com/test.jpg",
                                        "attributes": {"品牌": "裕合联", "连接方式": "蓝牙"},
                                        "stock": 520,
                                    }
                                ]
                            }
                        )
                    if name == "silentflow--jd-products-scraper":
                        return _call_result(
                            {"defaultDatasetId": "ds-jd-1", "status": "SUCCEEDED"}
                        )
                    if name == "get-dataset-items" and args["datasetId"] == "ds-jd-1":
                        return _call_result(
                            text=json.dumps(
                                [
                                    {
                                        "skuId": "10099762837324",
                                        "title": "华硕灵耀双屏笔记本 Apify 抓取",
                                        "jdPrice": "10199.00",
                                        "shopName": "华硕自营旗舰店",
                                        "images": ["https://img13.360buyimg.com/test.jpg"],
                                    }
                                ]
                            )
                        )
                    raise AssertionError(f"Unexpected Apify call: {name} {args}")

                yield _FakeMcpSession(_apify_tools(), apify_call)

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            win_p, tb_payload, _ = asyncio.run(
                run_detail_with_escalation([klear, apify], "taobao", "1001908842435", "k-tb")
            )
            win_jd, jd_payload, _ = asyncio.run(
                run_detail_with_escalation([klear, apify], "jd", "10099762837324", "k-jd")
            )

        self.assertEqual(win_p.reference["id"], 3)
        tb_snap = detail_snapshot(tb_payload)
        self.assertEqual(tb_snap["title"], "无线静音鼠标 Apify 抓取")
        self.assertEqual(tb_snap["price"], "19.90")
        self.assertEqual(tb_snap["shop_name"], "顺延测试旗舰店")
        self.assertEqual(tb_snap["stock"], "520")
        self.assertIn("原价 ¥39.90", tb_snap["promotion"])
        self.assertIn("品牌：裕合联", tb_snap["selling_points"])

        self.assertEqual(win_jd.reference["id"], 3)
        jd_snap = detail_snapshot(jd_payload)
        self.assertEqual(jd_snap["title"], "华硕灵耀双屏笔记本 Apify 抓取")
        self.assertEqual(jd_snap["price"], "10199.00")
        self.assertEqual(jd_snap["shop_name"], "华硕自营旗舰店")

    def test_detail_failover_to_generic_third_party_mcp_product_detail(self):
        """除了 Apify，任意提供标准 product_detail 的第三方 MCP 同样参与顺延。"""
        klear = KlearData(self._make_conn(1, "kleardata", "https://api.kleardata.ai/mcp", 10))
        custom = KlearData(self._make_conn(9, "custom-mcp", "https://custom.example.com/mcp", 50))

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "kleardata" in client_self.endpoint:
                raise McpError("KlearData 暂不可用", error_code="mcp_connect_timeout")
            async def custom_call(name, args):
                self.assertEqual(name, "product_detail")
                self.assertEqual(args["platform"], "jd")
                self.assertEqual(args["item_id"], "888888")
                return _call_result(
                    {
                        "title": "自定义 MCP 商品",
                        "price": "288.00",
                        "shop_name": "自定义专营店",
                    }
                )

            yield _FakeMcpSession(
                [_tool("product_detail", {"platform": {"type": "string"}, "item_id": {"type": "string"}})],
                custom_call,
            )

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            winner, payload, _ = asyncio.run(
                run_detail_with_escalation([klear, custom], "jd", "888888", "k-custom")
            )

        self.assertEqual(winner.reference["id"], 9)
        snap = detail_snapshot(payload)
        self.assertEqual(snap["title"], "自定义 MCP 商品")
        self.assertEqual(snap["price"], "288.00")

    def test_social_failover_from_kleardata_to_apify_rednote_and_douyin(self):
        """小红书/抖音社媒检索在 KlearData 不可用时自动顺延到 Apify 并由 social_posts 正确解析。"""
        klear = KlearData(self._make_conn(1, "kleardata", "https://api.kleardata.ai/mcp", 10))
        apify = KlearData(self._make_conn(3, "apify", "https://mcp.apify.com/", 100))

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "kleardata" in client_self.endpoint:
                raise McpError("连接超时")
            async def apify_call(name, args):
                if name == "zen-studio--rednote-search-scraper":
                    return _call_result({"defaultDatasetId": "ds-xhs"})
                if name == "get-dataset-items" and args["datasetId"] == "ds-xhs":
                    return _call_result(
                        {
                            "items": [
                                {
                                    "noteId": "xhs-1",
                                    "title": "火锅底料真实测评",
                                    "body": "牛油味非常香 #火锅底料 #测评",
                                    "authorName": "美食达人",
                                    "likeCount": 128,
                                    "commentCount": 16,
                                    "publishedAt": "2026-11-15T10:00:00Z",
                                    "noteUrl": "https://www.xiaohongshu.com/explore/xhs-1",
                                }
                            ]
                        }
                    )
                if name == "zen-studio--douyin-search-scraper":
                    return _call_result({"defaultDatasetId": "ds-dy"})
                if name == "get-dataset-items" and args["datasetId"] == "ds-dy":
                    return _call_result(
                        {
                            "items": [
                                {
                                    "awemeId": "dy-1",
                                    "desc": "冬天在家吃火锅太爽了 #火锅",
                                    "nickname": "抖音吃货",
                                    "diggCount": 520,
                                    "commentCount": 33,
                                    "createTime": "2026-12-01T08:00:00Z",
                                    "videoUrl": "https://www.douyin.com/video/dy-1",
                                }
                            ]
                        }
                    )
                raise AssertionError(f"Unexpected call {name}")

            yield _FakeMcpSession(_apify_tools(), apify_call)

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            p_xhs, xhs_payload = asyncio.run(
                run_with_failover([klear, apify], "social.xhs.note.search", {"query": "火锅"}, "k-xhs")
            )
            p_dy, dy_payload = asyncio.run(
                run_with_failover(
                    [klear, apify],
                    "search_social_content",
                    {"platform": "douyin", "query": "火锅"},
                    "k-dy",
                )
            )

        self.assertEqual(p_xhs.reference["id"], 3)
        xhs_posts = social_posts(xhs_payload)
        self.assertEqual(len(xhs_posts), 1)
        self.assertEqual(xhs_posts[0]["title"], "火锅底料真实测评")
        self.assertEqual(xhs_posts[0]["author"], "美食达人")
        self.assertEqual(xhs_posts[0]["month"], "2026-11")

        self.assertEqual(p_dy.reference["id"], 3)
        dy_posts = social_posts(dy_payload)
        self.assertEqual(len(dy_posts), 1)
        self.assertEqual(dy_posts[0]["author"], "抖音吃货")
        self.assertEqual(dy_posts[0]["month"], "2026-12")

    def test_scheduler_and_product_search_and_platforms_work_with_apify_when_kleardata_down(self):
        """定时调度器、商品搜索接口与平台列表在 KlearData 不可用时全部自动顺延到 Apify。"""
        with self.sessions.begin() as db:
            db.add_all(
                [
                    McpConnection(
                        name="kle-down",
                        transport="streamable_http",
                        endpoint="https://api.kleardata.ai/mcp",
                        enabled=True,
                        priority=10,
                        market_source=True,
                        revision="rev-k",
                    ),
                    McpConnection(
                        name="apify",
                        transport="streamable_http",
                        endpoint="https://mcp.apify.com/",
                        enabled=True,
                        priority=100,
                        market_source=False,
                        revision="rev-a",
                    ),
                    Watch(
                        product_type="笔记本电脑",
                        name="华硕笔记本",
                        platform="jd",
                        product_id="10099762837324",
                        url="https://item.jd.com/10099762837324.html",
                        active=True,
                    ),
                ]
            )

        @asynccontextmanager
        async def fake_session(client_self, timeout=None):
            if "kleardata" in client_self.endpoint:
                raise McpError("KlearData 连接超时", error_code="mcp_connect_timeout")
            async def apify_call(name, args):
                if name == "silentflow--jd-products-scraper":
                    return _call_result({"defaultDatasetId": "ds-jd-all"})
                if name == "get-dataset-items" and args["datasetId"] == "ds-jd-all":
                    return _call_result(
                        {
                            "items": [
                                {
                                    "skuId": "10099762837324",
                                    "title": "华硕笔记本 Apify 定时采得",
                                    "price": "10199.00",
                                    "shopName": "华硕官方旗舰店",
                                    "url": "https://item.jd.com/10099762837324.html",
                                }
                            ]
                        }
                    )
                raise AssertionError(f"Unexpected call {name}")

            yield _FakeMcpSession(_apify_tools(), apify_call)

        with patch("app.integrations.mcp_client.McpClient.session", new=fake_session):
            # 1) 平台发现能从 Apify 工具推断出全平台
            platforms = asyncio.run(load_market_platforms(self.sessions))
            self.assertEqual(platforms.get("淘宝"), "taobao")
            self.assertEqual(platforms.get("京东"), "jd")
            self.assertEqual(platforms.get("小红书"), "xhs")
            self.assertEqual(platforms.get("抖音"), "douyin")

            # 2) 定时调度器把 Apify 纳入 compatible_providers 并完成采集
            scheduler = AutomationScheduler(self.sessions, self.settings)
            scheduler.enable_task("competitor_monitor")
            asyncio.run(scheduler.tick(datetime(2026, 12, 9, 13, 0, tzinfo=SHANGHAI)))

            with self.sessions() as db:
                snaps = db.scalars(select(WatchSnapshot)).all()
                self.assertEqual(len(snaps), 1)
                self.assertEqual(snaps[0].data["title"], "华硕笔记本 Apify 定时采得")

            # 3) 商品搜索在 KlearData 全挂时也能顺延到 Apify 搜索京东商品
            app = create_app(settings=self.settings, llm=_DummyLLM())
            with TestClient(app) as client:
                login = client.post(
                    "/api/auth/login",
                    json={
                        "username": self.settings.admin_username,
                        "password": self.settings.admin_password,
                    },
                )
                headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
                resp = client.post(
                    "/api/competitors/product-search",
                    json={"platform": "jd", "keyword": "华硕笔记本"},
                    headers=headers,
                )
                self.assertEqual(resp.status_code, 200)
                items = resp.json().get("items") or []
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["sku"], "10099762837324")


if __name__ == "__main__":
    unittest.main()
