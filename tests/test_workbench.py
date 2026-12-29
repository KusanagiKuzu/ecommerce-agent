import asyncio
import json
import os
import sqlite3
import unittest
from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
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

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import StoreDaily, Watch, WatchProductSearch, WorkbenchItemCache, utc_now
from app.env import Settings
from app.integrations import kleardata
from app.main import create_app
from app.services import workbench
from app.services.workbench import _strip_model_suffix


class WorkbenchMcpTests(unittest.TestCase):
    def test_empty_survives_backup_timeout_and_skips_next_probe(self):
        first = Mock(reference={"id": 1}, run=AsyncMock(return_value={"rows": []}))
        backup = kleardata.KlearData(Mock(id=2, revision="test", endpoint="https://backup.invalid",
                                         transport="http", headers={}, args=[], api_key="", env={}))
        error = kleardata.McpError("握手失败", error_code="mcp_connect_timeout")
        with patch.dict(kleardata._MARKET_RUN_CAPABILITY_CACHE, clear=True), patch.object(
            backup.client, "session", side_effect=error
        ) as session:
            for _ in range(2):
                result = asyncio.run(kleardata.run_with_failover([first, backup], "search_products", {}, "key"))
                self.assertEqual(result, (first, {"rows": []}))
            session.assert_called_once()

    def test_backup_timeout_keeps_service_error_but_primary_timeout_propagates(self):
        error = kleardata.McpError("响应超时", error_code="mcp_read_timeout")
        failed = Mock(reference={"id": 1}, run=AsyncMock(return_value={"error": {"code": "unavailable"}}))
        slow = Mock(reference={"id": 2}, run=AsyncMock(side_effect=error))
        result = asyncio.run(kleardata.run_with_failover([failed, slow], "search_products", {}, "key"))
        self.assertEqual(result, (failed, failed.run.return_value))
        with self.assertRaises(kleardata.McpError):
            asyncio.run(kleardata.run_with_failover([slow, failed], "search_products", {}, "key"))
        failed.run.assert_awaited_once()

    def test_collection_timeouts(self):
        for code, message in (("mcp_connect_timeout", "数据源连接超时"), ("mcp_read_timeout", "数据源响应超时")):
            error = kleardata.McpError("超时", error_code=code)
            with self.assertLogs(workbench.logger, "WARNING") as logs:
                self.assertEqual(workbench._collection_error(error, "search_products"), message)
            self.assertIn("search_products", logs.output[0])

    def test_relaxation_budget_and_error_stop(self):
        for word, payload, count in (("桌面护眼氛围台灯", {"rows": []}, 3),
                                     ("桌面护眼氛围台灯", {"state": "running"}, 1),
                                     ("护眼台灯", {"rows": []}, 1), ("ABC123", {"rows": []}, 1)):
            with self.subTest(word=word), patch.object(workbench, "market_providers", return_value=[object()]), patch.object(
                workbench, "run_with_failover", return_value=(None, payload)
            ) as query:
                asyncio.run(workbench._search_range(None, word, "jd", 5, [], {}))
                self.assertEqual(query.await_count, count)

    def test_shorter_query_after_selected_terms(self):
        detail = {}
        responses = [(None, {"rows": []}), (None, {"rows": []}), (None, {"rows": [{"title": "氛围台灯"}]})]
        with patch.object(workbench, "market_providers", return_value=[object()]), patch.object(
            workbench, "run_with_failover", side_effect=responses
        ) as query:
            rows = asyncio.run(workbench._search_range(None, "桌面护眼氛围台灯", "jd", 5, ["阅读灯"], detail))
        self.assertEqual([c.args[2]["query"] for c in query.await_args_list], ["桌面护眼氛围台灯", "阅读灯", "氛围台灯"])
        self.assertEqual(rows[0]["name"], "氛围台灯")
        self.assertEqual(detail["京东检索说明"], "原词无匹配，已自动放宽至「氛围台灯」")


class WorkbenchCacheTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        workbench.ensure_workbench_tables(engine)
        self.addCleanup(engine.dispose)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        providers = patch.object(workbench, "market_providers", return_value=[object()])
        providers.start()
        self.addCleanup(providers.stop)
        remote = patch.object(workbench, "run_detail_with_escalation",
                              return_value=(None, {"rows": [{"price": 59}]}, "detail"))
        self.remote = remote.start()
        self.addCleanup(remote.stop)

    def detail(self, title="茶杯", price=59, force=False):
        return asyncio.run(workbench.item_detail(
            self.db, " JD ", " 123 ", None, title, prefer_official=True,
            list_title=title, list_price=price, force_refresh=force))

    def row(self):
        return self.db.query(WorkbenchItemCache).one()

    def test_hit_and_expiry(self):
        self.assertFalse(self.detail()["from_cache"])
        self.db.close()
        hit = self.detail()
        self.assertTrue(hit["from_cache"])
        self.assertEqual(hit["cache_age_label"], "刚刚")
        self.remote.assert_awaited_once()
        self.row().detail_updated_at -= timedelta(hours=25)
        self.db.commit()
        self.assertFalse(self.detail()["from_cache"])
        self.assertEqual(self.remote.await_count, 2)
        self.assertGreater(self.row().detail_updated_at, utc_now() - timedelta(minutes=1))

    def test_list_changes(self):
        self.detail()
        for price in (None, 0, 59.01):
            self.assertTrue(self.detail(" 茶杯 ", price)["from_cache"])
        for result in (self.detail(price=62), self.detail("新茶杯", 62)):
            self.assertFalse(result["from_cache"])
            self.assertIn("自动更新", result["cache_invalidated_reason"])
        self.assertEqual(self.remote.await_count, 3)
        self.assertTrue(self.detail("新茶杯", 62)["from_cache"])

    def test_force_and_failed_refresh(self):
        self.detail()
        self.remote.return_value = None, {"rows": [{"price": 70}]}, "detail"
        self.assertFalse(self.detail(force=True)["from_cache"])
        self.remote.return_value = None, {}, "detail"
        self.assertEqual(self.detail(force=True)["status"], "error")
        self.assertEqual(self.detail()["data"]["price"], 70)
        self.assertEqual(self.remote.await_count, 3)

    def test_reviews_ttl_and_force(self):
        def fetch(force=False):
            return asyncio.run(workbench.fetch_official_reviews(self.db, " taobao ", " 123 ", force_refresh=force))

        payload = {"results": [{"data": {"content": "杯身轻巧"}}], "billing": {"settled_credits": 48}}
        with patch.object(workbench, "run_with_failover", return_value=(None, payload)) as remote:
            self.assertEqual(fetch()["credits_used"], 48)
            self.row().reviews_updated_at -= timedelta(hours=71)
            self.db.commit()
            hit = fetch()
            self.assertTrue(hit["from_cache"])
            self.assertEqual(hit["credits_used"], 0)
            self.row().reviews_updated_at -= timedelta(hours=2)
            self.db.commit()
            self.assertFalse(fetch()["from_cache"])
            self.assertFalse(fetch(True)["from_cache"])
            self.assertEqual(remote.await_count, 3)

    def test_image_key_and_force(self):
        def analyze(image, force=False):
            return asyncio.run(workbench.vision_analyze(
                Mock(qwen_api_key="test"), "茶杯", "https://example.org/" + image, "jd", 59,
                db=self.db, product_id="123", force_refresh=force))

        self.detail()
        with patch.object(workbench, "_vision_json", return_value={k: "白色" for k in workbench.VISION_FIELDS}) as model:
            self.assertFalse(analyze("a")["from_cache"])
            self.assertTrue(analyze("a")["from_cache"])
            self.assertFalse(analyze("b")["from_cache"])
            self.assertFalse(analyze("b", True)["from_cache"])
            self.assertEqual(model.await_count, 3)
            self.assertTrue(self.detail()["from_cache"])


class WorkbenchApiTests(unittest.TestCase):
    def setUp(self):
        pass

    def test_official_review_formats_and_billing(self):
        comments = [
            {"content": "该用户觉得商品非常好。"}, {"feedback": "系统默认好评"},
            {"rateContent": "此用户没有填写评价", "append": {"content": "一周后杯盖松动"}},
            {"feedback": "杯身轻", "append": {"content": "背包里不漏水"}},
            {"content": "握感好"}, {"rateContent": "握感好"},
        ]
        jd = [{"commentData": "系统默认好评"}, {"commentData": "手柄防滑", "commentScore": 5,
                                          "productColor": "蓝色", "commentDate": "2026-12-26"}]
        jd.extend({"commentData": f"杯盖试用记录 {i}"} for i in range(20))
        with (
            patch.object(workbench, "market_providers", return_value=[object()]),
            patch.object(workbench, "run_with_failover", side_effect=[
                (None, {"results": [{"data": {"source_data": {"comments": comments}}},
                                    {"data": {"content": "外壁不烫手"}}], "billing": {"settled_credits": 48}}),
                (None, {"result_pages": [{"results": [{"data": {"source_data": {"data": jd}}}]}]}),
            ]) as remote,
        ):
            taobao = asyncio.run(workbench.fetch_official_reviews(None, "taobao", "123"))
            result = asyncio.run(workbench.fetch_official_reviews(None, "jd", "456"))
            unsupported = asyncio.run(workbench.fetch_official_reviews(None, "douyin", "789"))
        self.assertFalse(unsupported["ok"])
        self.assertEqual(taobao["credits_used"], 48)
        self.assertEqual(taobao["reviews"], ["追评：一周后杯盖松动", "杯身轻 追评：背包里不漏水", "握感好", "外壁不烫手"])
        self.assertEqual(len(result["reviews"]), 15)
        self.assertEqual(result["reviews"][0], "手柄防滑")
        self.assertIsNone(result["credits_used"])
        self.assertEqual([c.args[1:] for c in remote.await_args_list], [
            ("commerce.taobao.product.reviews", {"product_id": "123"}),
            ("commerce.jd.product.reviews", {"sku_id": "456"}),
        ])
        for call in remote.await_args_list:
            self.assertEqual(call.kwargs["pages"], 1)
            self.assertRegex(call.kwargs["key"], "^wb-rev-[a-f0-9]{10}$")

    def test_item_reviews_requires_login_and_returns_settlement(self):
        client, headers = self._make_client()
        path = "/api/workbench/item-reviews"
        params = {"platform": "jd", "product_id": "123", "title": "茶杯"}
        with patch.object(workbench, "fetch_official_reviews", return_value={
            "ok": True, "reviews": ["握柄太细"], "credits_used": 48, "message": "已获取评价",
        }) as fetch:
            self.assertIn(client.post(path, json=params).status_code, (401, 403))
            fetch.assert_not_called()
            response = client.post(path, headers=headers, json=params)
            self.assertEqual(response.json(), {"status": "done", "reviews": ["握柄太细"],
                                               "credits_used": 48, "message": "已获取评价"})
            self.assertEqual(fetch.await_args.args[1:], ("jd", "123"))
            fetch.return_value = {"ok": False, "reviews": [], "message": "额度不足"}
            self.assertEqual(client.post(path, headers=headers, json=params).json(),
                             {"status": "error", "reviews": [], "credits_used": None, "message": "额度不足"})

    def test_stream_official_detail_then_vision_only_with_permission(self):
        client, headers = self._make_client()
        rows = [{"name": "茶杯", "platform": "tmall", "product_id": str(i),
                 "url": f"https://detail.tmall.com/item.htm?id={i}"} for i in range(1, 4)]
        plan = {"id": "official-detail", "target": {"platform": "tmall", "keyword": "茶杯", "auto_enrich_top": 1},
                "blocks": [{"id": "list", "type": "product_list", "stage": 1}]}
        image = "https://img.alicdn.com/main.jpg"
        with (
            patch.object(workbench, "_search_range", return_value=rows),
            patch.object(workbench, "market_providers", return_value=[object()]),
            patch.object(workbench, "run_detail_with_escalation", return_value=(
                None, {"rows": [{"price": 59, "shop_name": "茶具店", "main_image": image}]}, "detail")) as paid,
            patch.object(workbench, "vision_analyze", return_value={
                "status": "done", "data": {"silhouette": "直筒"},
            }) as vision,
        ):
            params = {"playbook": plan, "allow_live_mcp": True, "allow_vision": True}
            unpaid = client.post("/api/workbench/run", headers=headers, json={**params, "allow_paid_detail": False})
            self.assertEqual(unpaid.json()["outputs"]["list"]["status"], "done")
            paid.assert_not_called()
            response = client.post("/api/workbench/run-stream", headers=headers,
                                   json={**params, "allow_paid_detail": True})
            events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
            progress = [e["text"] for e in events if e["type"] == "tool_start"]
            self.assertIn("正在调用官方详情接口获取第 1/2 款高清主图与价格…", progress)
            self.assertIn("正在对第 2/2 款高清主图进行识图分析…", progress)
            items = events[-1]["outputs"]["list"]["data"]["items"]
            self.assertEqual([c.args[2] for c in paid.await_args_list], ["1", "2"])
            self.assertEqual([c.args[2] for c in vision.await_args_list], [image, image])
            self.assertEqual(items[0]["detail_source"], "官方详情接口")
            self.assertEqual((items[0]["price"], items[0]["shop_name"], items[0]["image_url"]), (59, "茶具店", image))
            self.assertEqual(items[0]["vision"]["silhouette"], "直筒")
            self.assertNotIn("vision", items[2])
            params.update(allow_paid_detail=True, paid_item_limit=1)
            cached = client.post("/api/workbench/run", headers=headers, json=params).json()
            products = cached["outputs"]["list"]["data"]["items"]
            self.assertTrue(products[0]["from_cache"])
            self.assertNotIn("detail_source", products[1])
            self.assertEqual(paid.await_count, 2)
            client.post("/api/workbench/run", headers=headers, json={**params, "force_refresh": True})
            self.assertEqual(paid.await_count, 3)
            for limit in (0, 3):
                self.assertEqual(client.post("/api/workbench/run", headers=headers,
                                             json={**params, "paid_item_limit": limit}).status_code, 422)

    def test_official_reviews_precede_browser_and_reuse_on_rerun(self):
        client, headers = self._make_client()
        model = Mock()
        model.generate.return_value = "{}"
        rows = [{"name": "茶杯", "platform": platform, "product_id": str(i), "reviews": ["旧评价"]}
                for i, platform in enumerate(["tmall", "jd", "tmall"], 1)]
        plan = {"id": "official-reviews", "target": {"keyword": "茶杯"},
                "blocks": [{"id": "list", "type": "product_list", "stage": 1},
                           {"id": "review", "type": "review", "stage": 2}],
                "last_outputs": {"list": {"status": "done", "data": {"items": rows}}}}
        params = {"playbook": plan, "block_ids": ["review"]}
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch.object(workbench, "fetch_official_reviews", side_effect=[
                {"ok": True, "reviews": ["杯盖漏水"]}, {"ok": True, "reviews": ["手柄防滑"]},
            ]) as fetch,
        ):
            outputs = client.post("/api/workbench/run", headers=headers,
                                  json={**params, "allow_paid_reviews": True}).json()["outputs"]
            source = outputs["review"]["source_detail"]
            self.assertEqual(source["数据来源"], "KlearData 官方商品评论接口")
            self.assertEqual(source["样本数"], 2)
            self.assertEqual([c.args[1:] for c in fetch.await_args_list], [("tmall", "1"), ("jd", "2")])
            self.assertEqual(model.generate.call_args.args[1].splitlines(), ["杯盖漏水", "手柄防滑"])
            plan["last_outputs"] = outputs
            repeated = client.post("/api/workbench/run", headers=headers, json=params).json()["outputs"]
            self.assertEqual(repeated["review"]["source_detail"], source)
            self.assertEqual(fetch.await_count, 2)
            fetch.side_effect = [{"ok": True, "reviews": ["刷新后的评价"], "from_cache": False}]
            refreshed = client.post("/api/workbench/run", headers=headers, json={
                **params, "allow_paid_reviews": True, "paid_item_limit": 1, "force_refresh": True,
            }).json()["outputs"]
            self.assertEqual(fetch.await_count, 3)
            self.assertTrue(fetch.await_args.kwargs["force_refresh"])
            self.assertEqual(refreshed["review"]["data"]["items"][0]["reviews"], ["刷新后的评价"])
            self.assertFalse(refreshed["list"]["data"]["items"][0]["review_cache"]["from_cache"])

    def test_concurrent_searches_share_one_market_slot(self):
        active = peak = 0
        calls = []

        async def remote(providers, operation, inputs, **kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            calls.append(operation)
            await asyncio.sleep(0)
            active -= 1
            return providers[0], {"rows": []}

        async def run():
            await asyncio.gather(
                workbench._kleardata_search_products(None, "旅行杯", "tmall"),
                workbench._kleardata_search_products(None, "保温杯", "jd"),
                workbench._monthly(None, "jd", "保温杯", []),
            )

        with (
            patch.object(workbench, "market_providers", return_value=[object()]),
            patch.object(workbench, "run_with_failover", side_effect=remote),
        ):
            asyncio.run(run())
        self.assertEqual(calls, ["search_products", "search_products", "query_metrics"])
        self.assertEqual(peak, 1)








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






    def test_same_stage_reviews_and_compare_wait_for_product_list(self):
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
                {"name": "旅行杯", "platform": "jd", "url": url, "product_id": "123", "price": 35},
            ]),
            patch.object(workbench, "fetch_official_reviews",
                         return_value={"status": "done", "reviews": ["杯盖容易漏水"], "credits_used": 48}) as fetch,
            patch("app.services.workbench._discussion") as social,
        ):
            response = client.post("/api/workbench/run-stream", headers=headers, json={
                "playbook": plan, "block_ids": ["reviews", "compare", "items"],
                "allow_live_mcp": True, "allow_paid_reviews": True,
            })
            events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        self.assertEqual([(e["stage"], e["block_id"]) for e in events if e["type"] == "block_done"],
                         [(2, "items"), (2, "reviews"), (2, "compare")])
        fetch.assert_awaited_once()
        social.assert_not_called()
        outputs = events[-1]["outputs"]
        self.assertFalse(outputs["reviews"]["data"]["inferred"])
        self.assertEqual(outputs["compare"]["data"]["rows"][0]["price"], 35)
        self.assertEqual(model.generate.call_args.args[1], "杯盖容易漏水")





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

    def test_stream_disconnect_cancels_silent_producer(self):
        from app.routes.workbench import post_run_stream

        async def check():
            started = asyncio.Event()
            cancelled = asyncio.Event()

            async def run(emit):
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise

            request = Mock()
            request.is_disconnected = AsyncMock(side_effect=started.is_set)
            with patch("app.routes.workbench._runner", return_value=run):
                response = await post_run_stream(Mock(), request, Mock(), Mock())
                self.assertEqual([chunk async for chunk in response.body_iterator], [])
            self.assertTrue(cancelled.is_set())

        asyncio.run(asyncio.wait_for(check(), timeout=2))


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
            response = client.post(path, headers=headers, json={
                **payload, "allow_live_mcp": True, "allow_paid_detail": True, "allow_vision": True,
            })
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
        params = {"platform": "jd", "product_id": "123", "prefer_official": True}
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
                StoreDaily(day=date(2026, 12, 26), store="杯具店", platform="douyin", sku="水瓶", units=100),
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
            self.assertEqual([i["platform"] for i in result["data"]["items"]], ["tmall"] + ["jd"] * 5)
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

    def test_strip_model_suffix(self):
        for suffix in ("pro", "-PRO", " Max", "plus", "mini", "v2", "-ABC", " SKU-X12", "12瓦"):
            with self.subTest(suffix=suffix):
                self.assertEqual(_strip_model_suffix("制冷风扇" + suffix), "制冷风扇")
        self.assertEqual(_strip_model_suffix("SKU-制冷风扇pro"), "制冷风扇")
        for word in ("制冷风扇", "USB桌面风扇", "ABC-123"):
            self.assertEqual(_strip_model_suffix(word), word)

    def test_model_suffix_retry_on_empty_search(self):
        client, headers = self._make_client()
        for kind in ("market_trend", "product_list"):
            with (
                self.subTest(kind=kind),
                patch("app.services.workbench.market_providers", return_value=[object()]),
                patch("app.services.workbench.run_with_failover", side_effect=[
                    (None, {"rows": []}),
                    (None, {"rows": [{"title": "制冷风扇", "product_id": "42", "price": 39}]}),
                ]) as query,
                patch("app.services.workbench._monthly", return_value=({}, "无")) as monthly,
            ):
                response = client.post("/api/workbench/run-block", headers=headers, json={
                    "target": {"keyword": "制冷风扇pro", "platform": "jd"},
                    "block": {"type": kind}, "allow_live_mcp": True,
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertTrue(result["has_data"])
                self.assertEqual([c.args[2]["query"] for c in query.await_args_list], ["制冷风扇pro", "制冷风扇"])
                self.assertEqual(result["source_detail"]["京东检索说明"], "原词含型号后缀无直接匹配，已自动用核心品类词检索")
                if kind == "market_trend":
                    self.assertEqual(monthly.await_args.args[2], "制冷风扇")
                    self.assertEqual(result["data"]["markets"][0]["sample_count"], 1)

    def test_product_list_inherits_target_terms_for_long_tail_block_keyword(self):
        client, headers = self._make_client()
        keyword = "儿童书桌可折叠阅读灯"
        with patch.object(workbench, "_kleardata_search_products", side_effect=[
            [], [{"name": "护眼台灯", "product_id": "123", "platform": "jd"}],
        ]) as search:
            response = client.post("/api/workbench/run-block", headers=headers, json={
                "target": {"keyword": "儿童阅读灯", "platform": "jd", "sub_keywords": ["护眼台灯"]},
                "block": {"type": "product_list", "params": {"keyword": keyword}},
                "allow_live_mcp": True, "allow_browser_detail": False,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([call.args[1] for call in search.await_args_list], [keyword, "护眼台灯"])
        self.assertEqual(response.json()["data"]["items"][0]["product_id"], "123")

    def test_stream_product_list_reuses_only_matching_market_samples(self):
        client, headers = self._make_client()
        rows = [{"name": f"护眼台灯{i}", "product_id": str(i), "platform": "jd"} for i in range(5)]
        target = {"keyword": "护眼台灯", "platform": "jd"}
        plan = {"id": "market-list", "target": target, "blocks": [
            {"type": "market_trend", "id": "trend", "stage": 1},
            {"type": "product_list", "id": "list", "stage": 2},
        ]}
        with (
            patch.object(workbench, "_search_range", side_effect=[rows, []]),
            patch.object(workbench, "_monthly", return_value=({}, "暂无月度数据")),
        ):
            response = client.post("/api/workbench/run-stream", headers=headers, json={
                "playbook": plan, "allow_live_mcp": True, "allow_browser_detail": False,
            })
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        block_events = ["tool_start", "tool_done", "block_done"]
        self.assertEqual([event["type"] for event in events], [
            "thinking", *block_events, "thinking", "thinking", *block_events, "done",
        ])
        outputs = events[-1]["outputs"]
        self.assertEqual(outputs["list"], events[-2]["output"])
        self.assertEqual([item["product_id"] for item in outputs["list"]["data"]["items"]],
                         [row["product_id"] for row in rows])
        self.assertEqual(outputs["list"]["data"]["live_count"], 0)
        self.assertIn("前序行情样本", outputs["list"]["source_detail"]["京东样本来源"])
        for params in ({"keyword": "旅行杯"}, {"platform": "tmall"}, {"sub_keywords": ["落地灯"]}):
            with self.subTest(params=params), patch.object(workbench, "_search_range", return_value=[]):
                response = client.post("/api/workbench/run-block", headers=headers, json={
                    "target": target, "block": {"type": "product_list", "params": params},
                    "context_outputs": {"market_trend": outputs["trend"]},
                    "allow_live_mcp": True, "allow_browser_detail": False,
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["data"]["items"], [])

    def test_product_list_interleaves_markets_and_respects_single_platform(self):
        client, headers = self._make_client()
        platforms = ["tmall", "jd"]
        rows = [{"name": f"风扇{i}", "product_id": str(i)} for i in range(12)]
        for market in ["all", *platforms]:
            with self.subTest(market=market), patch("app.services.workbench._search_range", return_value=rows) as search:
                response = client.post("/api/workbench/run-block", headers=headers, json={
                    "target": {"keyword": "风扇", "platform": market},
                    "context_outputs": {"market_trend": {"data": {"top_platform": "tmall"}}},
                    "block": {"type": "product_list"}, "allow_live_mcp": True,
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                items = result["data"]["items"]
                self.assertEqual(len(items), 10)
                calls = [c.args[2:4] for c in search.await_args_list]
                if market == "all":
                    self.assertEqual(calls, [(source, 5) for source in platforms])
                    self.assertEqual([i["platform"] for i in items], platforms * 5)
                    self.assertEqual([i["product_id"] for i in items], [str(i // 2) for i in range(10)])
                    self.assertEqual(result["source_detail"]["覆盖平台"], "天猫、京东")
                else:
                    self.assertEqual(calls, [(market, 10)])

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

    def test_update_saved_permissions(self):
        client, headers = self._make_client()
        plan = client.get("/api/workbench/bootstrap", headers=headers).json()["presets"][0]
        url = "/api/workbench/playbooks/settings"
        plan["permissions"] = {"allow_browser_detail": True}
        self.assertEqual(client.put(url, headers=headers, json={"playbook": plan}).status_code, 200)
        plan["permissions"] = {"allow_browser_detail": False, "allow_browser_reviews": False,
                               "allow_paid_detail": True, "allow_paid_reviews": True, "paid_item_limit": 1}
        plan["target"]["sub_keywords"] = ["护眼台灯"]
        self.assertEqual(client.put(url, headers=headers, json={"playbook": plan}).status_code, 200)
        plans = client.get("/api/workbench/bootstrap", headers=headers).json()["saved_playbooks"]
        restored, = [p for p in plans if p["id"] == "settings"]
        self.assertEqual(restored["permissions"], plan["permissions"])
        self.assertEqual(restored["target"]["sub_keywords"], ["护眼台灯"])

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
            params = {k: item[k] for k in ("platform", "url", "name")}
            response = client.post(path, headers=headers, json=params)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(detail.await_args.args[1:], ("jd", "123"))
            fresh = response.json()["data"]
            self.assertEqual((fresh["price"], fresh["sales_volume"], fresh["image"], fresh["promo"]),
                             (13, 8, "https://example.org/b.jpg", "满减"))

    def test_review_skips_douyin_and_uses_remaining_titles_when_xhs_empty(self):
        client, headers = self._make_client()
        model = Mock()
        model.generate.return_value = "{}"
        products = {"keyword": "旅行杯", "items": [
            {"platform": "douyin", "name": "抖音旅行杯", "reviews": ["杯盖容易漏水"]},
            {"platform": "jd", "name": "便携旅行杯"},
        ]}
        with (
            patch.object(client.app.state, "llm", model, create=True),
            patch.object(workbench, "_market_read", return_value=({"rows": []}, None)) as query,
        ):
            result = client.post("/api/workbench/run-block", headers=headers, json={
                "block": {"type": "review"}, "target": {"keyword": "旅行杯"}, "allow_live_mcp": True,
                "context_outputs": {"product_list": {"data": products}},
            }).json()
        query.assert_awaited_once()
        self.assertEqual(query.await_args.args[1], "social.xhs.note.search")
        self.assertTrue(result["data"]["inferred"])
        self.assertEqual(model.generate.call_args.args[1], "便携旅行杯")

    def test_source_details_in_chinese(self):
        client, headers = self._make_client()
        for kind in ("market_trend", "market_insight", "product_list", "product_design", "fetch",
                     "compare", "review", "trend", "advice", "custom"):
            with self.subTest(kind=kind):
                result = client.post("/api/workbench/run-block", headers=headers, json={
                    "block": {"type": kind}, "target": {"platform": "jd", "keyword": "旅行杯"},
                    "context_outputs": {"market_trend": {"has_data": True, "data": {"markets": [{"platform": "jd", "platform_label": "京东", "sample_count": 3}]}},
                                        "product_list": {"has_data": True, "data": {"items": [{"name": "旅行杯"}]}},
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
        self.assertEqual(empty["data"]["metric"], "月销量")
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
        self.assertEqual(len(body["registry"]), 10)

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
