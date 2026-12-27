import asyncio
import json
import os
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import quote
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SCHEDULER_ENABLED", "0")
os.environ.setdefault("RAG_EMBEDDING_MODEL", " ")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("LLM_PROVIDER", "missing")
os.environ.setdefault("DEEPSEEK_API_KEY", " ")
os.environ.setdefault("REDIS_URL", " ")

from fastapi.testclient import TestClient

from app.db.models import StoreDaily, Watch, WatchProductSearch
from app.env import Settings
from app.integrations import browser_capture, local_browser
from app.main import create_app


class WorkbenchApiTests(unittest.TestCase):
    def setUp(self):
        status = patch("app.integrations.local_browser.browser_status", return_value={
            "running": False, "extension_connected": False,
        })
        self.browser = status.start()
        self.addCleanup(status.stop)
        capture = patch.object(browser_capture, "capture_browser_status", return_value={
            "playwright_available": False, "chrome_found": False,
            "browser_running": False, "profile_initialized": False,
        })
        self.capture = capture.start()
        self.addCleanup(capture.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        profile = patch.object(browser_capture, "PROFILE_DIR", Path(directory.name))
        profile.start()
        self.addCleanup(profile.stop)

    def test_capture_all_products_and_reuse_reviews_without_persisting_jpeg(self):
        self.capture.return_value.update(playwright_available=True, chrome_found=True, browser_running=True)
        self.connect_browser()
        client, headers = self._make_client()
        plan = {"id": "capture-all", "target": {"keyword": "旅行杯", "platform": "jd"},
                "blocks": [{"id": "reviews", "type": "review", "stage": 1},
                           {"id": "items", "type": "product_list", "stage": 1}]}
        urls = [f"https://item.jd.com/{i}.html" for i in range(3)]
        rows = [{"name": "旅行杯", "platform": "jd", "url": url, "image": "https://example.org/main.jpg"}
                for url in urls]
        pages = [{"ok": True, "screenshot_url": f"/api/workbench/captures/cap_{i:012x}.jpg",
                  "screenshot_data_url": "data:image/jpeg;base64," + value,
                  "reviews": [f"杯盖密封良好{i}", "容量合适", "方便携带", "杯底防滑"]}
                 for i, value in enumerate(("YQ==", "Yg==", "Yw=="))]
        model = Mock()
        model.generate.return_value = "{}"
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch("app.services.workbench._search_range", return_value=rows),
            patch.object(browser_capture, "capture_product_page", side_effect=pages) as capture,
            patch("app.services.workbench.asyncio.sleep", new_callable=AsyncMock) as delay,
            patch.object(local_browser, "fetch_product_page") as plugin,
            patch.object(local_browser, "fetch_product_reviews") as fetch,
            patch("app.services.workbench.run_detail_with_escalation") as paid,
            patch("app.services.workbench.vision_analyze", return_value={
                "status": "done", "data": {"silhouette": "直筒"},
            }) as vision,
        ):
            response = client.post("/api/workbench/run", headers=headers, json={
                "playbook": plan, "allow_live_mcp": True, "allow_browser_detail": True,
                "allow_vision": True, "allow_browser_reviews": True,
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c.args[0] for c in capture.await_args_list], urls)
        self.assertEqual([c.args for c in delay.await_args_list if c.args == (1.2,)], [(1.2,), (1.2,)])
        self.assertTrue(all(c.kwargs["include_reviews"] for c in capture.await_args_list))
        self.assertEqual([c.args[2] for c in vision.await_args_list], [p["screenshot_data_url"] for p in pages])
        plugin.assert_not_called()
        fetch.assert_not_called()
        paid.assert_not_called()
        outputs = response.json()["outputs"]
        self.assertEqual(outputs["reviews"]["source_detail"]["数据来源"], "本机采集浏览器提取真实商品评价")
        self.assertEqual(outputs["reviews"]["data"]["sample_count"], 9)
        for item, page in zip(outputs["items"]["data"]["items"], pages, strict=True):
            self.assertEqual(item["reviews"], page["reviews"][:3])
            self.assertEqual(item["screenshot_url"], page["screenshot_url"])
            self.assertEqual(item["vision"]["silhouette"], "直筒")
        saved = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        stored = next(p["last_outputs"] for p in saved if p["id"] == plan["id"])
        self.assertEqual(stored, outputs)
        self.assertNotIn("screenshot_data_url", json.dumps(stored))
        self.assertNotIn("data:image/jpeg", json.dumps(stored))

    def test_review_screenshot_only_when_dom_empty_and_same_stage_reuses_text(self):
        self.capture.return_value.update(playwright_available=True, chrome_found=True)
        client, headers = self._make_client()
        plan = {"id": "review-image", "target": {"keyword": "旅行杯", "platform": "jd"},
                "blocks": [{"id": "reviews", "type": "review", "stage": 1},
                           {"id": "items", "type": "product_list", "stage": 1}]}
        image = "data:image/jpeg;base64,YWJj"
        rows = [{"name": "旅行杯", "url": f"https://item.jd.com/{i}.html"} for i in range(2)]
        pages = [{"ok": True, "price": 20, "reviews": reviews, "review_screenshot_data_url": image}
                 for reviews in ([], ["外观好看"])]
        with (
            patch("app.services.workbench._search_range", return_value=rows),
            patch.object(browser_capture, "capture_product_page", side_effect=pages),
            patch("app.services.workbench.extract_reviews_from_screenshot", return_value=["杯盖漏水"]) as read,
            patch.object(local_browser, "fetch_product_reviews") as fetch,
            patch.object(client.app.state, "llm", None, create=True),
        ):
            response = client.post("/api/workbench/run-stream", headers=headers, json={
                "playbook": plan, "allow_live_mcp": True, "allow_browser_detail": True,
                "allow_browser_reviews": True, "allow_vision": True,
            })
        events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        read.assert_awaited_once()
        self.assertEqual(read.await_args.args, (image, "旅行杯"))
        fetch.assert_not_called()
        self.assertTrue(any("正在通过识图读取第 1/2 款商品的评价区截图" in e.get("text", "") for e in events))
        outputs = events[-1]["outputs"]
        self.assertEqual(outputs["items"]["data"]["items"][0]["reviews"], ["杯盖漏水"])
        self.assertEqual(outputs["reviews"]["data"]["sample_count"], 2)
        self.assertIn("杯盖漏水", outputs["reviews"]["data"]["suggestion"])
        saved = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        self.assertEqual(next(p for p in saved if p["id"] == plan["id"])["last_outputs"], outputs)
        for payload in (response.text, json.dumps(saved)):
            self.assertNotIn("review_screenshot_data_url", payload)
            self.assertNotIn("data:image/jpeg", payload)

    def test_local_capture_caps_at_ten_despite_legacy_count(self):
        self.capture.return_value.update(playwright_available=True, chrome_found=True)
        client, headers = self._make_client()
        urls = [f"https://item.jd.com/{i}.html" for i in range(12)]
        for count, params in ((2, {}), (0, {"limit": 18}), (1, {"limit": 4})):
            expected = min(params.get("limit", 10), 10)
            with (
                self.subTest(count=count),
                patch("app.services.workbench._search_range", return_value=[{"url": url} for url in urls]) as search,
                patch.object(browser_capture, "capture_product_page", return_value={
                    "ok": True, "price": 30, "review_screenshot_data_url": "data:image/jpeg;base64,YQ==",
                }) as capture,
                patch("app.services.workbench.extract_reviews_from_screenshot") as read,
            ):
                response = client.post("/api/workbench/run-block", headers=headers, json={
                    "target": {"keyword": "旅行杯", "platform": "jd", "auto_enrich_top": count},
                    "block": {"type": "product_list", "params": params},
                    "allow_live_mcp": True, "allow_browser_detail": True, "allow_vision": False,
                })
                self.assertEqual(search.await_args.args[3], expected)
                self.assertEqual(len(response.json()["data"]["items"]), expected)
                self.assertEqual([call.args[0] for call in capture.await_args_list], urls[:expected])
                read.assert_not_called()

    def test_store_summary_and_exact_encoded_delete_require_login(self):
        client, headers = self._make_client()
        name = "茶具店 / 上海 50%"
        path = "/api/workbench/stores"
        target = path + "/" + quote(name, safe="")
        with client.app.state.sessions() as db:
            for store, day, sku, platform in [
                (name, 1, "杯", "jd"), (name, 2, "杯", "jd"), (name, 3, "壶", "tmall"),
                (name + "分店", 1, "杯", None),
            ]:
                db.add(StoreDaily(day=date(2026, 12, day), store=store, sku=sku, platform=platform))
            db.commit()
        self.assertIn(client.get(path).status_code, (401, 403))
        self.assertIn(client.delete(target).status_code, (401, 403))
        stores = client.get(path, headers=headers).json()
        self.assertEqual(next(row for row in stores if row["store"] == name), {
            "store": name, "platforms": ["jd", "tmall"], "product_count": 2,
            "row_count": 3, "latest_day": "2026-12-03",
        })
        self.assertEqual(client.delete(target, headers=headers).json(), {"deleted_rows": 3, "store": name})
        self.assertEqual(client.delete(target, headers=headers).json()["deleted_rows"], 0)
        remaining = {row["store"] for row in client.get(path, headers=headers).json()}
        self.assertNotIn(name, remaining)
        self.assertIn(name + "分店", remaining)

    def test_browser_status_only_exposes_platform_login_flags_and_public_links(self):
        client, headers = self._make_client()
        path = "/api/workbench/browser/status"
        self.assertIn(client.get(path).status_code, (401, 403))
        empty = client.get(path, headers=headers).json()["platform_logins"]
        self.assertFalse(any(row["logged_in"] for row in empty))
        database = browser_capture.PROFILE_DIR / "Default" / "Network" / "Cookies"
        database.parent.mkdir(parents=True)
        db = sqlite3.connect(database)
        try:
            db.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, expires_utc INTEGER)")
            db.executemany("INSERT INTO cookies VALUES (?, ?, ?)", [
                (".tmall.com", "unb", 0), (".jd.com", "pin", 1), ("notjd.com", "thor", 0),
                (".jinritemai.com", "sessionid_ss", 20_000_000_000_000_000),
                ("www.xiaohongshu.com", "a1", 0), (".yangkeduo.com", "pdd_user_id", 0),
            ])
            db.commit()
        finally:
            db.close()
        response = client.get(path, headers=headers)
        self.assertEqual(response.status_code, 200)
        rows = response.json()["platform_logins"]
        self.assertEqual([row["platform"] for row in rows],
                         ["taobao", "jd", "douyin", "xiaohongshu", "pinduoduo"])
        self.assertEqual([row["logged_in"] for row in rows], [True, False, True, False, False])
        for row in rows:
            self.assertEqual(set(row), {"platform", "label", "logged_in", "login_url"})
            self.assertTrue(browser_capture._allowed(row["login_url"]))
        self.assertEqual(client.get("/api/workbench/bootstrap", headers=headers).json()["platform_logins"], rows)
        with patch.object(browser_capture, "open_login_browser", return_value={"ok": True}):
            opened = client.post("/api/workbench/browser/open", headers=headers, json={"url": rows[1]["login_url"]})
        self.assertEqual(opened.json()["platform_logins"], rows)
        db = sqlite3.connect(database)
        try:
            db.execute("INSERT INTO cookies VALUES (?, ?, ?)", (".xiaohongshu.com", "web_session", 0))
            db.commit()
        finally:
            db.close()
        self.assertTrue(browser_capture.platform_login_status()[3]["logged_in"])
        with patch.object(browser_capture.sqlite3, "connect", side_effect=sqlite3.OperationalError("locked")):
            self.assertEqual(browser_capture.platform_login_status(), empty)

    def test_capture_login_redirect_overrides_price_but_corner_prompt_does_not(self):
        page = Mock()
        page.url = "https://item.taobao.com/item.htm"
        page.evaluate.return_value = "请登录查看更多"
        self.assertIsNone(browser_capture._blocked(page, has_price=True))
        self.assertTrue(browser_capture._blocked(page)["needs_login"])
        page.evaluate.return_value = "请拖动滑块"
        self.assertTrue(browser_capture._blocked(page)["needs_login"])
        for url in ("https://login.taobao.com", "https://passport.jd.com", "https://sec.taobao.com",
                    "https://item.taobao.com/punish", "https://item.jd.com/verify", "https://item.jd.com/captcha"):
            with self.subTest(url=url):
                page.url = url
                self.assertTrue(browser_capture._blocked(page, has_price=True)["needs_login"])

    def test_review_viewport_is_memory_only(self):
        page = Mock()
        page.url = "https://item.jd.com/123.html"
        page.evaluate.side_effect = lambda script: (
            {"price": 20} if script == browser_capture._PRODUCT else
            ["杯盖漏水"] if script == browser_capture._REVIEWS else ""
        )
        page.screenshot.side_effect = [b"product", b"review"]
        with TemporaryDirectory() as directory, patch.object(browser_capture, "CAPTURE_DIR", Path(directory)):
            result = browser_capture._capture(page, page.url, True)
            self.assertEqual([call.args for call in page.mouse.wheel.call_args_list], [(0, 600), (0, 600)])
            self.assertEqual([call.args[0] for call in page.wait_for_timeout.call_args_list], [1500, 600, 600, 1200])
            self.assertTrue(page.get_by_text.call_args.args[0].search("累计评价（32）"))
            self.assertEqual(result["reviews"], ["杯盖漏水"])
            self.assertEqual(result["review_screenshot_data_url"], "data:image/jpeg;base64,cmV2aWV3")
            self.assertEqual([file.read_bytes() for file in Path(directory).iterdir()], [b"product"])

    def test_capture_route_only_serves_generated_names(self):
        client, headers = self._make_client()
        prefix = "/api/workbench/captures/"
        name = "cap_012345abcdef.jpg"
        with TemporaryDirectory() as directory, patch.object(browser_capture, "CAPTURE_DIR", Path(directory)):
            jpeg = bytes.fromhex("ffd8ffd9")
            (Path(directory) / name).write_bytes(jpeg)
            (Path(directory) / "secret.jpg").write_bytes(b"private")
            response = client.get(prefix + name, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "image/jpeg")
            self.assertEqual(response.content, jpeg)
            self.assertIsNone(browser_capture.read_capture_file("../secret.jpg"))
            for invalid in ("secret.jpg", "%2E%2E%2Fsecret.jpg", "%2E%2E%5Csecret.jpg", name + ".jpg"):
                self.assertEqual(client.get(prefix + invalid, headers=headers).status_code, 404)


    def connect_browser(self):
        self.browser.return_value = {"running": True, "extension_connected": True}

    def test_browser_reuses_session_and_clicks_review_tab(self):
        url = "https://item.taobao.com/item.htm?id=123"
        session = AsyncMock()
        session.call_tool.side_effect = [
            Mock(isError=False, content=[], structuredContent=body) for body in [
                {"session_id": "shared"},
                {"markdown": "[振牛照明旗舰店4.8分](https://shop123.taobao.com)\n领取政府补贴15%\n￥39.90"},
                {"session_id": "shared"},
                {"result": {"snapshot_id": "page", "elements": [
                    {"text": "商品详情", "element_ref": "detail"},
                    {"text": "宝贝评价（32）", "element_ref": "reviews"},
                ]}},
                {}, {}, {"reviews": ["灯光柔和不刺眼"]},
            ]
        ]

        async def collect(command, link, reviews):
            return await local_browser._read_page(session, link, reviews)

        with (
            patch.object(local_browser, "_SHARED_SESSION_ID", None),
            patch.object(local_browser, "_command", return_value="mock"),
            patch.object(local_browser, "_collect", collect),
        ):
            page = asyncio.run(local_browser.fetch_product_page(url))
            reviews = asyncio.run(local_browser.fetch_product_reviews(url))
        self.assertEqual(page["shop_name"], "振牛照明旗舰店")
        self.assertEqual(page["promo"], "领取政府补贴15%")
        self.assertEqual(page["price"], 39.9)
        self.assertEqual(reviews["reviews"], ["灯光柔和不刺眼"])
        calls = [c.args for c in session.call_tool.await_args_list]
        self.assertEqual([name for name, _ in calls],
                         ["navigate", "extract", "navigate", "observe", "click", "scroll", "extract"])
        self.assertEqual(calls[0][1], {"url": url, "visibility": "silent"})
        self.assertTrue(all(args["session_id"] == "shared" for _, args in calls[1:]))
        self.assertEqual(calls[4][1], {"session_id": "shared", "snapshot_id": "page", "element_ref": "reviews"})
        self.assertEqual(calls[5][1]["pixels"], 1600)

    def test_browser_retries_once_and_scrolls_without_review_button(self):
        for code in ("session_mismatch", "browser_capacity"):
            with self.subTest(code=code), patch.object(local_browser, "_SHARED_SESSION_ID", "old"):
                session = AsyncMock()
                session.call_tool.side_effect = [
                    Mock(isError=True, content=[], structuredContent={"code": code}),
                    Mock(isError=False, content=[], structuredContent={"session_id": "new"}),
                    Mock(isError=False, content=[], structuredContent={"elements": []}),
                    Mock(isError=False, content=[], structuredContent={}),
                    Mock(isError=False, content=[], structuredContent={"reviews": ["手感舒适"]}),
                ]
                result = asyncio.run(local_browser._read_page(session, "https://item.jd.com/123.html", True))
                self.assertTrue(result["ok"])
                calls = [c.args for c in session.call_tool.await_args_list]
                self.assertEqual([name for name, _ in calls], ["navigate", "navigate", "observe", "scroll", "extract"])
                self.assertEqual(calls[0][1]["session_id"], "old")
                self.assertNotIn("session_id", calls[1][1])
                self.assertEqual(local_browser._SHARED_SESSION_ID, "new")

    def test_same_stage_reviews_and_compare_wait_for_product_list(self):
        self.connect_browser()
        client, headers = self._make_client()
        url = "https://item.jd.com/123.html"
        plan = {"id": "same-stage", "target": {"keyword": "旅行杯", "platform": "jd"},
                "blocks": [{"id": "prior", "type": "fetch", "stage": 1},
                           {"id": "reviews", "type": "review", "stage": 2},
                           {"id": "compare", "type": "compare", "stage": 2},
                           {"id": "items", "type": "product_list", "stage": 2}]}
        model = Mock()
        model.generate.return_value = "{}"
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch("app.services.workbench._search_range", return_value=[
                {"name": "旅行杯", "platform": "jd", "url": url, "price": 35},
            ]),
            patch.object(local_browser, "fetch_product_reviews",
                         return_value={"ok": True, "reviews": ["杯盖容易漏水"]}) as fetch,
            patch("app.services.workbench._discussion") as social,
        ):
            response = client.post("/api/workbench/run-stream", headers=headers, json={
                "playbook": plan, "block_ids": ["reviews", "compare", "items"],
                "allow_live_mcp": True, "allow_browser_reviews": True, "allow_browser_detail": False,
            })
            events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        self.assertEqual([(e["stage"], e["block_id"]) for e in events if e["type"] == "block_done"],
                         [(2, "items"), (2, "reviews"), (2, "compare")])
        fetch.assert_awaited_once_with(url)
        social.assert_not_called()
        outputs = events[-1]["outputs"]
        self.assertFalse(outputs["reviews"]["data"]["inferred"])
        self.assertEqual(outputs["compare"]["data"]["rows"][0]["price"], 35)
        self.assertEqual(model.generate.call_args.args[1], "杯盖容易漏水")

    def test_browser_enriches_product_before_paid_detail_and_analyzes_image(self):
        self.connect_browser()
        client, headers = self._make_client()
        boot = client.get("/api/workbench/bootstrap", headers=headers).json()
        self.assertTrue(boot["browser_connector_running"])
        self.assertTrue(boot["browser_extension_connected"])
        url = "https://item.jd.com/123.html"
        image = "https://example.org/main.jpg"
        page = {"ok": True, "price": 39.9, "image_url": image, "shop_name": "茶具店", "promo": "满两件减五元"}
        rows = [{"name": "旅行杯", "platform": "jd", "url": url}]
        with (
            patch("app.services.workbench._search_range", return_value=rows),
            patch("app.integrations.local_browser.fetch_product_page", return_value=page) as fetch,
            patch("app.services.workbench.run_detail_with_escalation") as paid,
            patch("app.services.workbench.vision_analyze", return_value={
                "status": "done", "data": {"silhouette": "直筒"},
            }) as vision,
        ):
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "block": {"type": "product_list"}, "allow_live_mcp": True,
                "target": {"keyword": "旅行杯", "platform": "jd", "auto_enrich_top": 1},
            }).json()
        fetch.assert_awaited_once_with(url)
        paid.assert_not_called()
        item = result["data"]["items"][0]
        self.assertEqual((item["price"], item["image_url"], item["detail_source"]), (39.9, image, "本机浏览器"))
        self.assertEqual((item["shop_name"], item["promo"]), ("茶具店", "满两件减五元"))
        self.assertEqual(vision.await_args.args[1:], ("旅行杯", image, "jd", 39.9))
        self.assertEqual(item["vision"]["silhouette"], "直筒")

    def test_browser_login_wall_stops_detail_without_spending(self):
        self.connect_browser()
        client, headers = self._make_client()
        with (
            patch("app.integrations.local_browser.fetch_product_page", return_value={
                "ok": False, "needs_login": True,
            }),
            patch("app.services.workbench.run_detail_with_escalation") as paid,
        ):
            response = client.post("/api/workbench/item-detail", headers=headers, json={
                "platform": "jd", "url": "https://item.jd.com/123.html",
            })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["needs_login"])
        self.assertEqual(response.json()["message"], "该页面需要你在 Chrome 中完成登录或验证，完成后再点重跑")
        paid.assert_not_called()

    def test_browser_reviews_precede_social_and_title_inference(self):
        self.connect_browser()
        client, headers = self._make_client()
        model = Mock()
        model.generate.return_value = "{}"
        urls = [f"https://item.jd.com/{n}.html" for n in range(3)]
        products = {"keyword": "旅行杯", "items": [{"name": "旅行杯", "url": url} for url in urls]}
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch("app.integrations.local_browser.fetch_product_reviews", side_effect=[
                {"ok": True, "reviews": ["杯盖容易漏水"]}, {"ok": True, "reviews": ["手柄握着舒服"]},
            ]) as fetch,
            patch("app.services.workbench._discussion") as social,
        ):
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "block": {"type": "review"}, "target": {"keyword": "旅行杯"}, "allow_live_mcp": True,
                "context_outputs": {"product_list": {"data": products}},
            }).json()
        self.assertEqual([call.args[0] for call in fetch.await_args_list], urls[:2])
        social.assert_not_called()
        self.assertEqual(result["source_detail"]["数据来源"], "本机浏览器提取真实商品评价")
        self.assertFalse(result["data"]["inferred"])
        self.assertEqual(model.generate.call_args.args[1], "杯盖容易漏水\n手柄握着舒服")

    def _make_client(self):
        settings = Settings(
            database_url="sqlite+pysqlite:///:memory:",
            scheduler_enabled=False,
            investigations_enabled=True,
            ad_reports_enabled=True,
            llm_provider="missing",
            deepseek_key="",
            redis_url="",
        )
        app = create_app(settings=settings)
        client = TestClient(app)
        resp = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(resp.status_code, 200, resp.text)
        token = resp.json()["access_token"]
        return client, {"Authorization": f"Bearer {token}"}

    def test_run_stream_orders_events_and_persists_outputs(self):
        client, headers = self._make_client()
        plan = {"id": "stream", "target": {"keyword": "旅行杯"},
                "blocks": [{"id": "list", "type": "product_list", "stage": 1}]}
        response = client.post("/api/workbench/run-stream", headers=headers, json={"playbook": plan})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        self.assertEqual([e["type"] for e in events],
                         ["thinking", "tool_start", "tool_done", "block_done", "done"])
        self.assertEqual(events[-1]["playbook_id"], plan["id"])
        self.assertEqual(events[-1]["outputs"]["list"], events[-2]["output"])
        saved = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        self.assertEqual(next(p for p in saved if p["id"] == plan["id"])["last_outputs"], events[-1]["outputs"])

    def test_stream_permissions_are_independent(self):
        self.connect_browser()
        client, headers = self._make_client()
        plan = {"id": "permissions", "target": {"keyword": "旅行杯", "platform": "jd", "auto_enrich_top": 2},
                "blocks": [{"id": "items", "type": "product_list", "stage": 1},
                           {"id": "reviews", "type": "review", "stage": 2}]}
        for detail, vision, reviews in [(False, True, True), (True, False, True),
                                        (True, True, False), (False, False, False)]:
            rows = [{"name": "旅行杯", "platform": "jd", "url": "https://item.jd.com/123.html",
                     "image": "https://example.org/main.jpg"}]
            with (
                self.subTest(detail=detail, vision=vision, reviews=reviews),
                patch("app.services.workbench._search_range", return_value=rows),
                patch("app.integrations.local_browser.fetch_product_page",
                      return_value={"ok": True, "price": 30}) as page,
                patch("app.services.workbench.vision_analyze",
                      return_value={"status": "done", "data": {}}) as analyze,
                patch("app.integrations.local_browser.fetch_product_reviews",
                      return_value={"ok": True, "reviews": ["容量足够"]}) as fetch,
                patch("app.services.workbench._discussion", return_value=([], "无讨论")),
                patch("app.services.workbench.run_detail_with_escalation") as paid,
            ):
                response = client.post("/api/workbench/run-stream", headers=headers, json={
                    "playbook": plan, "allow_live_mcp": True, "allow_browser_detail": detail,
                    "allow_vision": vision, "allow_browser_reviews": reviews,
                })
                events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual([page.call_count, analyze.call_count, fetch.call_count],
                                 [int(detail), int(vision), int(reviews)])
                paid.assert_not_called()

    def test_bootstrap_restores_outputs_and_chat_for_each_plan(self):
        client, headers = self._make_client()
        path = "/api/workbench/"
        preset = client.get(path + "bootstrap", headers=headers).json()["presets"][0]
        expected = {}
        for plan_id in (preset["id"], uuid4().hex):
            outputs = {preset["blocks"][0]["id"]: {
                "status": "done", "data": {"items": [{"vision": {"silhouette": "直筒"}}]},
            }}
            chat = [{"id": "1", "role": "user", "text": plan_id},
                    {"id": "2", "role": "assistant", "text": "已分析"}]
            plan = {**preset, "id": plan_id, "last_outputs": outputs, "chat_history": chat}
            response = client.put(path + "playbooks/" + plan_id, headers=headers, json={"playbook": plan})
            self.assertEqual(response.status_code, 200)
            expected[plan_id] = (outputs, chat)
        saved = client.get(path + "bootstrap", headers=headers).json()["saved_playbooks"]
        self.assertEqual({p["id"]: (p["last_outputs"], p["chat_history"]) for p in saved}, expected)

    def test_product_enrichment_requires_live_and_explicit_choice(self):
        client, headers = self._make_client()
        rows = [{"platform": "jd", "name": str(i), "product_id": str(i), "price": 10,
                 "image": "https://example.org/photo.jpg"} for i in range(3)]
        payload = {"block": {"type": "product_list"}, "target": {"keyword": "杯", "platform": "jd"}}
        path = "/api/workbench/run-block"
        with patch("app.services.workbench._search_range", return_value=rows), \
             patch("app.services.workbench._match_watches", return_value=rows), \
             patch("app.services.workbench.item_detail", side_effect=[
                 ValueError(), {"status": "done", "data": {"price": 12}},
             ]) as detail, \
             patch("app.services.workbench.vision_analyze", return_value={
                 "status": "done", "data": {"silhouette": "直筒"},
             }) as vision:
            client.post(path, headers=headers, json={**payload, "allow_live_mcp": True})
            payload["target"]["auto_enrich_top"] = 2
            client.post(path, headers=headers, json=payload)
            detail.assert_not_called()
            vision.assert_not_called()
            response = client.post(path, headers=headers, json={**payload, "allow_live_mcp": True})
            items = response.json()["data"]["items"]
            self.assertEqual([call.args[2] for call in detail.await_args_list], ["0", "1"])
            self.assertEqual(vision.await_count, 2)
            self.assertEqual(items[0]["vision"]["silhouette"], "直筒")
            self.assertEqual(items[1]["price"], 12)
            self.assertNotIn("vision", items[2])

    def test_clarify_and_save_confirmed_plan(self):
        client, headers = self._make_client()
        path = "/api/workbench/"
        preset = client.get(path + "bootstrap", headers=headers).json()["presets"][0]
        self.assertIs(preset["is_new"], False)
        plan = client.post(path + "compose", headers=headers, json={
            "message": "新建方案，研究新中式女装在哪个市场热度最高", "playbook": preset,
        }).json()["playbook"]
        self.assertTrue(plan["is_new"])
        self.assertNotEqual(plan["id"], preset["id"])
        save = path + "playbooks/" + plan["id"]
        self.assertTrue(client.put(save, headers=headers, json={"playbook": plan}).json()["is_new"])
        questions = client.post(path + "clarify", headers=headers, json={"playbook": plan}).json()["questions"]
        self.assertEqual(questions[2]["title"], "单品详情与识图")
        self.assertEqual([o["auto_enrich_top"] for o in questions[2]["options"]], [0, 10])
        self.assertIn("额度", questions[0]["title"])
        self.assertEqual(questions[0]["options"][0]["sub_keywords"], [])
        terms = questions[0]["options"][1]["sub_keywords"]
        self.assertIn("改良旗袍", terms)
        plan["target"].update(sub_keywords=terms, preferences=[questions[1]["options"][0]["label"]],
                              auto_enrich_top=questions[2]["options"][1]["auto_enrich_top"])
        plan["is_new"] = False
        self.assertEqual(client.put(save, headers=headers, json={"playbook": plan}).status_code, 200)
        saved = client.get(path + "bootstrap", headers=headers).json()["saved_playbooks"]
        self.assertEqual(saved, [plan])
        client.app.state.llm = Mock()
        self.assertEqual(client.post(path + "clarify", headers=headers,
                                     json={"playbook": saved[0]}).json()["questions"], [])
        client.app.state.llm.generate.assert_not_called()
        self.assertTrue(client.delete(save, headers=headers).json()["ok"])

    def test_clarification_model_and_expanded_search(self):
        client, headers = self._make_client()
        model = Mock()
        model.generate.return_value = json.dumps({
            "sub_keywords": ["旅行杯", "陶瓷杯", "陶瓷杯"], "focus": ["价格", "容量"],
        })
        client.app.state.llm = model
        target = {"keyword": "杯子", "platform": "jd"}
        questions = client.post("/api/workbench/clarify", headers=headers, json={
            "playbook": {"is_new": True, "target": target},
        }).json()["questions"]
        model.generate.assert_called_once()
        target["sub_keywords"] = questions[0]["options"][1]["sub_keywords"]
        self.assertEqual(target["sub_keywords"], ["旅行杯", "陶瓷杯"])
        for kind in ("market_trend", "product_list"):
            with self.subTest(kind=kind), patch("app.services.workbench._monthly", return_value=({}, "无")), \
                    patch("app.services.workbench._kleardata_search_products", return_value=[
                        {"product_id": "1", "name": "杯子", "price": 18},
                    ]) as search:
                result = client.post("/api/workbench/run-block", headers=headers, json={
                    "target": target, "block": {"type": kind}, "allow_live_mcp": True,
                }).json()
                self.assertEqual([call.args[1] for call in search.await_args_list], ["杯子", "旅行杯", "陶瓷杯"])
                self.assertEqual(result["source_detail"]["京东扩词范围"], "旅行杯、陶瓷杯")
                if kind == "product_list":
                    self.assertEqual(len(result["data"]["items"]), 1)

    def test_vision_and_design_context(self):
        client, headers = self._make_client()
        path = "/api/workbench/vision-analyze"
        payload = {"name": "马甲", "platform": "jd", "price": 110}
        expected = {"silhouette": "直筒", "craft_details": "盘扣", "fabric_guess": "疑似绸缎",
                    "color_palette": "青灰", "visual_pros_cons": "轮廓清晰，缺少背面"}
        with patch("app.services.workbench.httpx.AsyncClient") as factory:
            self.assertIn("图片", client.post(path, headers=headers, json=payload).json()["message"])
            payload["image_url"] = "https://example.org/product.jpg"
            self.assertIn("识图服务", client.post(path, headers=headers, json=payload).json()["message"])
            factory.assert_not_called()
            client.app.state.settings = Settings(qwen_api_key=uuid4().hex)
            post = factory.return_value.__aenter__.return_value.post
            response = Mock()
            post.return_value = response
            response.json.return_value = {"choices": [{"message": {"content": json.dumps(expected)}}]}
            result = client.post(path, headers=headers, json=payload).json()
            self.assertEqual(result["data"], expected)
            self.assertTrue(post.await_args.args[0].endswith("/chat/completions"))
            body = post.await_args.kwargs["json"]
            self.assertEqual(body["model"], "qwen4-max")
            parts = body["messages"][0]["content"]
            self.assertEqual([part["type"] for part in parts], ["text", "image_url"])
            self.assertEqual(parts[1]["image_url"]["url"], payload["image_url"])
            response.json.return_value = {"choices": []}
            self.assertEqual(client.post(path, headers=headers, json=payload).json()["status"], "error")
        model = Mock()
        model.generate.return_value = "{}"
        client.app.state.llm = model
        client.post("/api/workbench/run-block", headers=headers, json={
            "block": {"type": "product_design"}, "target": {"keyword": "马甲"},
            "context_outputs": {"product_list": {"data": {"items": [{"vision": result["data"]}]}}},
        })
        self.assertIn("疑似绸缎", model.generate.call_args.args[1])

    def test_detail_resumes_same_task(self):
        client, headers = self._make_client()
        path = "/api/workbench/item-detail"
        params = {"platform": "jd", "product_id": "123"}
        provider = Mock(reference={"id": 1, "revision": 1})
        provider.refresh = AsyncMock(return_value={"state": "finished", "rows": [{"price": 13}]})
        task = {"state": "running", "task_ref": "original"}
        with patch("app.services.workbench.market_providers", return_value=[provider]), \
                patch("app.services.workbench.run_detail_with_escalation", return_value=(
                    provider, task, "detail")) as start:
            first = client.post(path, headers=headers, json=params).json()
            self.assertEqual(start.await_args.kwargs["poll_attempts"], 8)
            self.assertEqual(start.await_args.kwargs["poll_interval"], 2.5)
            params["pending_task"] = first["pending_task"]
            wrong = client.post(path, headers=headers, json={**params, "product_id": "456"}).json()
            self.assertEqual(wrong["status"], "error")
            result = client.post(path, headers=headers, json=params).json()
            self.assertEqual(result["data"]["price"], 13)
            provider.refresh.assert_awaited_once_with({"task_ref": "original"})
            start.assert_awaited_once()

    def test_market_search_contract_and_serial_collection(self):
        client, headers = self._make_client()
        calls = []
        active = peak = 0

        async def run(providers, operation, inputs, **kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            calls.append((operation, inputs))
            await asyncio.sleep(0)
            active -= 1
            if operation == "query_metrics":
                return providers[0], {"rows": []}
            if inputs["dataset"] == "tmall":
                return providers[0], {"error": {"code": "capability_not_found", "message": "private detail"}}
            if inputs["dataset"] == "jd":
                return providers[0], {"result_pages": [{"results": [
                    {"source_data": {"resultList": [{"itemName": "上衣", "priceFen": 12990, "units": 3}]}}
                ]}]}
            return providers[0], {"read_error": {"code": "concurrency_limited"}}

        with patch("app.services.workbench.market_providers", return_value=[object()]), \
                patch("app.services.workbench.run_with_failover", side_effect=run):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": "新中式女装", "platform": "all"},
                "block": {"type": "market_trend"}, "allow_live_mcp": True,
            })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(peak, 1)
        self.assertEqual([(op, args["dataset"]) for op, args in calls], [
            (op, p) for p in ("tmall", "jd", "douyin") for op in ("search_products", "query_metrics")
        ])
        for _, args in calls[1::2]:
            self.assertEqual(args["metrics"], ["units", "gmv", "asp"])
            self.assertEqual(args["time"], {"last_complete_months": 1})
            self.assertEqual(args["filters"], [{"field": "category_l3", "op": "eq", "value": "新中式女装"}])
        detail = result["source_detail"]
        self.assertEqual(detail["天猫采集"], "接口不可用")
        self.assertEqual(detail["抖音采集"], "并发受限")
        self.assertNotIn("private detail", response.text)
        self.assertEqual(detail["实时取数平台"], "京东")
        self.assertEqual(result["data"]["top_platform"], "jd")
        first = result["data"]["markets"][0]
        self.assertEqual((first["avg_price"], first["heat_score"]), (129.9, 3))

    def test_product_list_without_keyword_ranks_local_store_and_platform(self):
        client, headers = self._make_client()
        with client.app.state.sessions() as db:
            for i in range(1, 12):
                db.add(StoreDaily(day=date(2026, 12, 25), store="杯具店", platform="jd",
                                  sku=f"杯子{i}", units=i, sales=10 * i))
            db.add_all([
                StoreDaily(day=date(2026, 12, 26), store="杯具店", platform="jd", sku="杯子1", units=19, sales=390),
                StoreDaily(day=date(2026, 12, 26), store="杯具店", platform="tmall", sku="茶壶", units=30),
                StoreDaily(day=date(2026, 12, 26), store="分店", platform="jd", sku="杯子1", units=99),
            ])
            db.commit()
        target = {"keyword": "  ", "store": "杯具店", "platform": "jd"}
        payload = {"block": {"type": "product_list"}, "target": target, "allow_live_mcp": True}
        with patch("app.services.workbench._search_range") as search:
            response = client.post("/api/workbench/run-block", headers=headers, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["status"], "done")
            self.assertEqual(result["source_detail"]["数据来源"], "本地店铺经营表（全店商品销量排行）")
            items = result["data"]["items"]
            self.assertEqual([item["sales_volume"] for item in items], [20, 11, 10, 9, 8, 7, 6, 5, 4, 3])
            first = items[0]
            self.assertEqual((first["name"], first["platform"], first["shop_name"]), ("杯子1", "jd", "杯具店"))
            self.assertEqual((first["sales"], first["price"]), (400, 20))
            target["platform"] = "all"
            result = client.post("/api/workbench/run-block", headers=headers, json=payload).json()
            self.assertEqual(result["data"]["items"][0]["name"], "茶壶")
            search.assert_not_called()

    def test_compose_product_question_preserves_plan_without_model_or_on_failure(self):
        client, headers = self._make_client()
        with client.app.state.sessions() as db:
            for day in (24, 25):
                db.add(StoreDaily(day=date(2026, 12, day), store="天猫官方旗舰店", platform="tmall",
                                  sku="白瓷茶杯", units=3, sales=45))
            db.commit()
        plan = {"id": "draft", "name": "原方案", "target": {"store": "天猫官方旗舰店"},
                "blocks": [{"id": "one", "type": "fetch", "needs_approval": True}], "is_new": True}
        failed = Mock()
        failed.generate.side_effect = TimeoutError()
        for model in (None, failed):
            with patch.object(client.app.state, "llm", model, create=True):
                result = client.post("/api/workbench/compose", headers=headers, json={
                    "message": "你可以先列出来有哪些商品吗", "playbook": plan,
                }).json()
            self.assertEqual(result["mode"], "chat")
            self.assertEqual(result["playbook"], plan)
            self.assertFalse(result["needs_approval"])
            for text in ("天猫官方旗舰店", "白瓷茶杯", "6 件", "90.00 元"):
                self.assertIn(text, result["assistant_reply"])
        failed.generate.assert_called_once()

    def test_compose_chat_uses_summary_and_ignores_model_plan(self):
        client, headers = self._make_client()
        plan = {"id": "p", "name": "本店", "blocks": [{"id": "a", "type": "trend"}], "target": {},
                "last_outputs": {"a": {"meta": "近 7 天", "data": {"total_orders": 12, "series": []}}}}
        model = Mock()
        model.generate.return_value = json.dumps({"mode": "chat", "assistant_reply": "共 12 单。",
                                                  "playbook": {"blocks": []}})
        with patch.object(client.app.state, "llm", model, create=True):
            result = client.post("/api/workbench/compose", headers=headers, json={
                "message": "解释一下结果", "playbook": plan,
            }).json()
        self.assertEqual(result["mode"], "chat")
        self.assertEqual(result["assistant_reply"], "共 12 单。")
        self.assertEqual(result["playbook"], plan)
        context = json.loads(model.generate.call_args.args[1])["readonly_context"]
        self.assertEqual(context["last_outputs"]["a"], {"meta": "近 7 天", "total_orders": 12})

    def test_whole_store_without_keyword_aggregates_all_products_and_reviews(self):
        client, headers = self._make_client()
        with client.app.state.sessions() as db:
            for i in range(13):
                db.add(StoreDaily(day=date(2026, 12, 26), store="京东自营店", sku=f"杯子{i}",
                                  orders=1, review="杯盖好用" if i == 0 else ""))
            db.add(StoreDaily(day=date(2026, 12, 26), store="其他店", sku="茶壶", orders=50, review="壶嘴漏水"))
            db.commit()
        composed = client.post("/api/workbench/compose", headers=headers, json={
            "message": "对我的京东自营店所有商品进行分析",
            "playbook": {"id": "old", "target": {"keyword": "茶壶", "sku": "茶壶"}, "blocks": []},
        }).json()["playbook"]
        self.assertEqual(composed["target"]["store"], "京东自营店")
        self.assertFalse(composed["target"]["keyword"] or composed["target"]["sku"])
        self.assertEqual([b["type"] for b in composed["blocks"]], ["trend", "product_list", "review", "advice"])
        plan = {"id": "whole-store", "is_new": True, "target": {"store": "京东自营店", "keyword": ""},
                "blocks": [{"id": "sales", "type": "trend", "stage": 1, "params": {"days": 1}},
                           {"id": "reviews", "type": "review", "stage": 2}]}
        with patch("app.services.workbench.run_with_failover") as search:
            response = client.post("/api/workbench/run", headers=headers, json={"playbook": plan})
        search.assert_not_called()
        self.assertEqual(response.status_code, 200, response.text)
        outputs = response.json()["outputs"]
        self.assertEqual(outputs["sales"]["status"], "done")
        self.assertEqual(outputs["sales"]["data"]["total_orders"], 13)
        self.assertEqual(outputs["reviews"]["status"], "done")
        self.assertEqual(outputs["reviews"]["data"]["sample_count"], 1)
        self.assertIn("杯盖好用", outputs["reviews"]["data"]["suggestion"])

    def test_long_tail_search_distinguishes_empty_results_and_expansion(self):
        client, headers = self._make_client()
        for kind in ("market_trend", "product_list"):
            for expand in (False, True):
                with (
                    self.subTest(kind=kind, expand=expand),
                    patch("app.services.workbench.market_providers", return_value=[object()]),
                    patch("app.services.workbench._monthly", return_value=({}, "暂无月度数据")),
                    patch("app.services.workbench.run_with_failover", side_effect=[
                        (None, {"rows": []}), (None, {"rows": [{"title": "旅行杯"}]}),
                    ]),
                ):
                    response = client.post("/api/workbench/run-block", headers=headers, json={
                        "target": {"keyword": "带折叠提手的墨绿旅行杯", "platform": "jd",
                                   "sub_keywords": ["旅行杯"] if expand else []},
                        "block": {"type": kind}, "allow_live_mcp": True, "allow_browser_detail": False,
                    })
                    self.assertEqual(response.status_code, 200, response.text)
                    detail = response.json()["source_detail"]
                    self.assertIn("未匹配到商品", detail["京东采集"])
                    self.assertNotIn("采集异常", detail.values())
                    self.assertEqual("已通过扩词补齐" in detail["京东采集"], expand)

    def test_review_retries_model_once(self):
        client, headers = self._make_client()
        model = Mock()
        model.generate.side_effect = [TimeoutError(), '{"headline":"杯盖需要改进"}']
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch("app.services.workbench.asyncio.sleep", new_callable=AsyncMock) as delay,
        ):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": "旅行杯"}, "block": {"type": "review"},
                "context_outputs": {"product_list": {"items": [{"name": "防漏旅行杯"}]}},
            })
        self.assertEqual(response.json()["data"]["headline"], "杯盖需要改进")
        self.assertEqual(model.generate.call_count, 2)
        delay.assert_any_await(0.8)

    def test_market_search_no_samples(self):
        client, headers = self._make_client()
        with patch("app.services.workbench.market_providers", return_value=[object()]), \
                patch("app.services.workbench.run_with_failover", side_effect=[
                    (None, {"state": "running", "task_ref": "pending"}),
                    (None, {"rows": []}),
                    TimeoutError("private detail"),
                    (None, {"rows": []}),
                    (None, {"rows": []}),
                    (None, {"rows": []}),
                ]):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": "新中式女装", "platform": "all"},
                "block": {"type": "market_trend"}, "allow_live_mcp": True,
            })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertFalse(result["has_data"])
        self.assertFalse(result["data"]["live_hit"])
        detail = result["source_detail"]
        self.assertIn("任务未完成", detail["天猫采集"])
        self.assertIn("查询超时", detail["京东采集"])
        self.assertIn("未匹配到商品", detail["抖音采集"])
        self.assertNotIn("private detail", response.text)

    def test_fourth_stage_survives_reload(self):
        client, headers = self._make_client()
        plan = client.get("/api/workbench/bootstrap", headers=headers).json()["presets"][0]
        for block, stage in zip(plan["blocks"], [1, 2, 5, 4]):
            block["stage"] = stage
        saved = client.put("/api/workbench/playbooks/drag-test", headers=headers, json={"playbook": plan})
        self.assertEqual(saved.status_code, 200, saved.text)
        plans = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        restored = next(p for p in plans if p["id"] == "drag-test")
        self.assertEqual([b["stage"] for b in restored["blocks"]], [1, 2, 4, 3])
        restored["blocks"].pop(1)
        restored["blocks"].append({**restored["blocks"][-1], "id": "parallel"})
        saved = client.put("/api/workbench/playbooks/drag-test", headers=headers, json={"playbook": restored})
        self.assertEqual(saved.status_code, 200, saved.text)
        plans = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        restored = next(p for p in plans if p["id"] == "drag-test")
        self.assertEqual([b["stage"] for b in restored["blocks"]], [1, 3, 2, 2])

    def test_monthly_sales_tie_and_average(self):
        client, headers = self._make_client()

        async def run(providers, operation, inputs, **kwargs):
            if operation == "search_products":
                return None, {"rows": [{"title": "茶杯", "product_id": "42", "price": 17}]}
            return None, {"rows": [{"month": "2026-11", "units": 20, "gmv": 250}]}

        with patch("app.services.workbench.market_providers", return_value=[object()]), \
                patch("app.services.workbench.run_with_failover", side_effect=run) as query:
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": "茶杯"}, "block": {"type": "market_trend"}, "allow_live_mcp": True,
            }).json()
        self.assertEqual(query.await_args_list[1].args[2]["filters"],
                         [{"field": "product_id", "op": "in", "values": ["42"]}])
        self.assertTrue(result["has_data"])
        self.assertIsNone(result["data"]["top_platform"])
        for row in result["data"]["markets"]:
            self.assertEqual((row["monthly_sales"], row["gmv"], row["avg_price"]), (20, 250, 12.5))

    def test_product_fields_and_live_detail(self):
        client, headers = self._make_client()
        url = "https://item.jd.com/123.html"
        row = {"title": "茶杯", "product_id": 123, "item_url": url, "pic_url": "//example.org/a.jpg",
               "shop": "茶具店", "price": 14, "monthly_sales": 6}
        with patch("app.services.workbench.market_providers", return_value=[object()]), \
                patch("app.services.workbench.run_with_failover", return_value=(None, {"rows": [row]})), \
                patch("app.services.workbench.run_detail_with_escalation", return_value=(
                    None, {"rows": [{"price": 13, "sales_volume": 8, "main_image": "https://example.org/b.jpg",
                                     "promotion": "满减"}]}, "detail")) as detail:
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "block": {"type": "product_list"}, "target": {"platform": "jd", "keyword": "茶杯"},
                "allow_live_mcp": True,
            }).json()
            item = result["data"]["items"][0]
            self.assertEqual((item["url"], item["image"], item["shop_name"], item["product_id"],
                              item["price"], item["sales_volume"]),
                             (url, "https://example.org/a.jpg", "茶具店", "123", 14, 6))
            detail.assert_not_called()
            path = "/api/workbench/item-detail"
            self.assertEqual(client.post(path, headers=headers, json={"platform": "jd"}).status_code, 422)
            response = client.post(path, headers=headers, json={k: item[k] for k in ("platform", "url", "name")})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(detail.await_args.args[1:], ("jd", "123"))
            fresh = response.json()["data"]
            self.assertEqual((fresh["price"], fresh["sales_volume"], fresh["image"], fresh["promo"]),
                             (13, 8, "https://example.org/b.jpg", "满减"))

    def test_social_review_fallback_to_douyin(self):
        client, headers = self._make_client()
        model = Mock()
        model.generate.return_value = "{}"
        with patch.object(client.app.state, "llm", model, create=True), \
                patch("app.services.workbench.market_providers", return_value=[object()]), \
                patch("app.services.workbench.run_with_failover", side_effect=[
                    (None, {"rows": []}), (None, {"rows": [{"aweme_id": "7", "desc": "杯盖容易漏水"}]}),
                ]) as query:
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "block": {"type": "review"}, "target": {"keyword": "旅行杯"}, "allow_live_mcp": True,
            }).json()
        self.assertEqual([call.args[1] for call in query.await_args_list],
                         ["social.xhs.note.search", "search_social_content"])
        self.assertIn("抖音公开讨论", result["meta"])
        self.assertTrue(result["has_data"])
        self.assertIn("杯盖容易漏水", model.generate.call_args.args[1])

    def test_source_details_in_chinese(self):
        client, headers = self._make_client()
        for kind in ("market_trend", "market_insight", "product_list", "product_design", "fetch",
                     "compare", "review", "trend", "advice", "custom"):
            with self.subTest(kind=kind):
                result = client.post("/api/workbench/run-block", headers=headers, json={
                    "block": {"type": kind}, "target": {"platform": "jd", "keyword": "旅行杯"},
                    "context_outputs": {"product_list": {"has_data": True, "data": {"items": [{"name": "旅行杯"}]}},
                                        "market_insight": {"headline": "测试"}},
                }).json()
                self.assertTrue(result["source_detail"])
                self.assertNotRegex(str(result["source_detail"]), "[a-zA-Z_]")

    def test_compare_prefers_matching_watches_then_product_list(self):
        client, headers = self._make_client()
        keyword = "新中式女装"
        with client.app.state.sessions() as db:
            db.add(WatchProductSearch(id="prior", keyword=keyword, connection={}, credits=0, items=[]))
            db.add(Watch(platform="jd", product_id="fan", name="便携制冷小风扇-Pro", product_type="风扇"))
            db.commit()

        def compare(ctx):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": keyword}, "block": {"type": "compare"}, "context_outputs": ctx,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        empty = compare({})
        self.assertFalse(empty["has_data"])
        self.assertEqual(empty["data"]["rows"], [])
        ctx = {"product_list": {"status": "done", "has_data": True, "data": {
            "keyword": keyword, "platform": "jd", "items": [{"name": "盘扣短衫", "price": 129}],
        }}}
        result = compare(ctx)
        self.assertTrue(result["has_data"])
        self.assertEqual([(r["name"], r["price"]) for r in result["data"]["rows"]], [("盘扣短衫", 129)])
        with client.app.state.sessions() as db:
            db.add(Watch(platform="jd", product_id="dress", name="真丝裙", product_type=keyword))
            db.commit()
        self.assertEqual([r["name"] for r in compare(ctx)["data"]["rows"]], ["真丝裙"])

    def test_review_is_scoped_to_keyword_or_explicit_sku(self):
        client, headers = self._make_client()
        keyword = "新中式女装"
        fan = "便携制冷小风扇-Pro"
        with client.app.state.sessions() as db:
            db.add(StoreDaily(day=date(2026, 12, 26), store="测试店", sku=fan, review="风力太弱"))
            db.commit()

        def review(sku="", draft=False, with_items=False):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": keyword, "sku": sku}, "block": {"type": "review"},
                "context_outputs": {"product_list": {"items": [{"name": "盘扣短衫"}]}} if with_items else {},
                "allow_concept_draft": draft,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        inferred = review(with_items=True)
        self.assertTrue(inferred["has_data"])
        self.assertIn("基于前序热销商品标题与卖点反推", inferred["meta"])
        self.assertIn("盘扣", inferred["data"]["suggestion"])
        blocked = review()
        self.assertEqual(blocked["status"], "blocked_no_data")
        self.assertFalse(blocked["has_data"])
        self.assertEqual(blocked["message"], "本地暂无「新中式女装」的评价样本")
        draft = review(draft=True)
        self.assertTrue(draft["concept_draft"])
        self.assertFalse(draft["has_data"])
        with client.app.state.sessions() as db:
            db.add(StoreDaily(day=date(2026, 12, 25), store="测试店", sku=keyword + "短衫", review="袖口偏紧"))
            db.commit()
        matched = review()
        self.assertIn("袖口偏紧", matched["data"]["suggestion"])
        for result in (blocked, draft, matched):
            self.assertNotIn(fan, str(result))
            self.assertNotIn("风力太弱", str(result))
        self.assertIn("风力太弱", review(fan)["data"]["suggestion"])

    def test_empty_data_gate_and_explicit_draft(self):
        client, headers = self._make_client()
        target = {"keyword": "折叠水杯", "platform": "jd", "metric": "销量"}

        def execute(kind, ctx, **opts):
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": target, "block": {"type": kind}, "context_outputs": ctx, **opts,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        empty = execute("market_trend", {})
        self.assertFalse(empty["has_data"])
        self.assertIsNone(empty["data"]["top_platform"])
        self.assertEqual(empty["data"]["keyword"], target["keyword"])
        self.assertEqual(empty["data"]["metric"], "销量")
        self.assertEqual([m["platform"] for m in empty["data"]["markets"]], ["jd"])
        ctx = {"market_trend": empty, "product_list": {"has_data": False}}
        model = Mock()
        model.generate.return_value = "{}"
        with patch.object(client.app.state, "llm", model, create=True):
            for kind in ("market_insight", "product_design", "review", "advice"):
                model.reset_mock()
                result = execute(kind, ctx)
                self.assertEqual(result["status"], "blocked_no_data")
                model.generate.assert_not_called()
                draft = execute(kind, ctx, allow_concept_draft=True)
                self.assertEqual(draft["status"], "done")
                self.assertTrue(draft["concept_draft"])
                self.assertFalse(draft["has_data"])
                model.generate.assert_called_once()
        with patch("app.services.workbench._kleardata_search_products",
                   return_value=[{"price": 10, "sales_volume": 2}]):
            live = execute("market_trend", {}, allow_live_mcp=True)
        self.assertTrue(live["has_data"])
        self.assertEqual(live["data"]["top_platform"], "jd")
        ctx["market_trend"] = live
        self.assertEqual(execute("product_design", ctx)["status"], "done")

    def test_new_chinese_dress_pipeline_and_custom_module_feasibility(self):
        client, headers = self._make_client()

        boot = client.get("/api/workbench/bootstrap", headers=headers)
        self.assertEqual(boot.status_code, 200, boot.text)
        body = boot.json()
        self.assertEqual(len(body["presets"]), 3)
        self.assertEqual(len(body["registry"]), 9)

        # 1. 模拟用户原话：新中式女装 + 搜索量 + 不限市场 -> 解析 -> 商品列表 -> 新品开发
        pb = body["presets"][0]
        self.assertEqual([b["stage"] for b in pb["blocks"]], [1, 2, 2, 3])
        self.assertEqual(pb["blocks"][0]["params"], {"days": 30})
        comp = client.post(
            "/api/workbench/compose",
            headers=headers,
            json={
                "message": "首先抓取新中式女装在哪个市场搜索量最高（不限市场），然后让AI给出解析评价，分析对应商品列表，再根据消费者喜好设计开发新品",
                "playbook": pb,
            },
        )
        self.assertEqual(comp.status_code, 200, comp.text)
        self.assertEqual(comp.json()["mode"], "plan")
        pb2 = comp.json()["playbook"]
        self.assertEqual([b["stage"] for b in pb2["blocks"]], [1, 2, 2, 3])
        types = [b["type"] for b in pb2["blocks"]]
        self.assertEqual(types, ["market_trend", "market_insight", "product_list", "product_design"])
        self.assertEqual(pb2["target"]["platform"], "all")

        # 2. 按顺序运行全链路并传递 context_outputs
        ctx = {}
        for blk in pb2["blocks"]:
            run = client.post(
                "/api/workbench/run-block",
                headers=headers,
                json={
                    "block": blk,
                    "target": pb2["target"],
                    "allow_live_mcp": False,
                    "context_outputs": ctx,
                },
            )
            self.assertEqual(run.status_code, 200, run.text)
            data = run.json()
            self.assertIsInstance(data["has_data"], bool)
            expected = "blocked_no_data" if blk["type"] in ("market_insight", "product_design") else "done"
            self.assertEqual(data["status"], expected)
            ctx[blk["type"]] = data

        # 3. 可行性预检：明显不可行的“自动下单采购打款”应被拦截
        infeasible = client.post(
            "/api/workbench/custom-modules/check",
            headers=headers,
            json={
                "name": "自动下单采购面料",
                "description": "自动去1688下单并给供应商打款",
                "params_schema": [],
                "prompt_template": "帮我自动下单采购500件并打款",
                "allow_network": True,
            },
        )
        self.assertEqual(infeasible.status_code, 200, infeasible.text)
        self.assertEqual(infeasible.json()["verdict"], "infeasible")

        # 4. 可行性预检 + 保存 + 运行自定义模块
        feasible = client.post(
            "/api/workbench/custom-modules/check",
            headers=headers,
            json={
                "name": "新中式面料卖点提炼",
                "description": "提炼醋酸与提花面料卖点",
                "params_schema": [{"key": "style", "label": "风格", "default_value": "日常通勤"}],
                "prompt_template": "结合前序热销列表提炼面料卖点",
                "allow_network": False,
            },
        )
        self.assertEqual(feasible.status_code, 200, feasible.text)
        self.assertEqual(feasible.json()["verdict"], "feasible")

        saved_mod = client.post(
            "/api/workbench/custom-modules",
            headers=headers,
            json={
                "name": "新中式面料卖点提炼",
                "description": "提炼醋酸与提花面料卖点",
                "params_schema": [{"key": "style", "label": "风格", "default_value": "日常通勤"}],
                "prompt_template": "结合前序热销列表提炼面料卖点",
                "allow_network": False,
                "feasibility": feasible.json(),
            },
        )
        self.assertEqual(saved_mod.status_code, 200, saved_mod.text)
        mod_id = saved_mod.json()["id"]

        run_custom = client.post(
            "/api/workbench/run-block",
            headers=headers,
            json={
                "block": {
                    "id": "b_custom",
                    "type": "custom",
                    "custom_module_id": mod_id,
                    "title": "新中式面料卖点提炼",
                    "params": {"style": "日常通勤"},
                    "prompt_template": "结合前序热销列表提炼面料卖点",
                },
                "target": pb2["target"],
                "allow_live_mcp": False,
                "context_outputs": ctx,
            },
        )
        self.assertEqual(run_custom.status_code, 200, run_custom.text)
        self.assertEqual(run_custom.json()["card_type"], "custom_card")


if __name__ == "__main__":
    unittest.main()
