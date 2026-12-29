"""Independent QA test suite for Phase 1: Module I/O Contracts & Coupling Fixes.

Authored independently by QA Supervisor (Antigravity) to verify Codex's Phase 1
implementation on branch `feat/v2-module-contracts`.
"""
import asyncio
import os
import subprocess
import sys
import unittest
from datetime import date, timedelta
from unittest.mock import AsyncMock, Mock, patch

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

from app.db.models import Base, CopyDraft, StoreDaily, StoreMembership, User, Watch, WatchSnapshot, utc_now
from app.main import create_app
from app.services import workbench


def _make_memory_db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    workbench.ensure_workbench_tables(engine)
    return Session(engine)


class WorkbenchContractValidationTests(unittest.TestCase):
    """Verify declarative I/O contracts and pre-run composition validation."""

    def test_all_ten_standard_modules_declare_io_contracts(self):
        expected = {
            "market_trend": (["market"], [], []),
            "fetch": (["snapshot"], [], []),
            "trend": (["store_series"], [], []),
            "product_list": (["products"], [], ["market"]),
            "compare": (["comparison"], [], ["products", "snapshot"]),
            "review": (["feedback"], [], ["products"]),
            "market_insight": (["insight"], ["market"], []),
            "product_design": (["design"], ["market", "products"], ["feedback", "insight", "comparison"]),
            "advice": (["advice"], [], ["store_series", "market", "products", "comparison", "feedback"]),
            "watch_monitor": (["watch_history", "snapshot"], [], ["products"]),
        }
        self.assertEqual(set(workbench.REGISTRY_MAP.keys()), set(expected.keys()))
        for mod_type, (produces, requires_any, enhances_with) in expected.items():
            entry = workbench.REGISTRY_MAP[mod_type]
            self.assertEqual(entry.get("produces"), produces, f"{mod_type}.produces mismatch")
            self.assertEqual(entry.get("requires_any"), requires_any, f"{mod_type}.requires_any mismatch")
            self.assertEqual(entry.get("enhances_with"), enhances_with, f"{mod_type}.enhances_with mismatch")

    def test_all_builtin_presets_pass_validation_cleanly(self):
        for preset in workbench.PRESET_PLAYBOOKS:
            with self.subTest(preset=preset["id"]):
                res = workbench.validate_playbook_composition(preset)
                self.assertTrue(res["ok"], f"Preset {preset['id']} failed validation: {res}")
                self.assertEqual(res["issues"], [])

    def test_solo_market_insight_flagged_as_missing_prerequisite(self):
        playbook = {
            "id": "solo-insight",
            "name": "仅市场解析",
            "target": {"keyword": "护眼台灯", "platform": "all"},
            "blocks": [{"id": "b1", "type": "market_insight", "stage": 1, "title": "市场解析与评价", "params": {}}],
        }
        res = workbench.validate_playbook_composition(playbook)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["issues"]), 1)
        issue = res["issues"][0]
        self.assertEqual(issue["code"], "missing_prerequisite")
        self.assertEqual(issue["severity"], "error")
        self.assertEqual(issue["suggested_modules"], ["market_trend"])
        self.assertEqual(issue["suggested_stage"], 1)

    def test_solo_product_design_flagged_as_missing_prerequisite(self):
        playbook = {
            "id": "solo-design",
            "name": "仅新品设计",
            "target": {"keyword": "护眼台灯", "platform": "all"},
            "blocks": [{"id": "b1", "type": "product_design", "stage": 1, "title": "新品设计与开发方案", "params": {}}],
        }
        res = workbench.validate_playbook_composition(playbook)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["issues"]), 1)
        issue = res["issues"][0]
        self.assertEqual(issue["code"], "missing_prerequisite")
        self.assertIn("market_trend", issue["suggested_modules"])
        self.assertIn("product_list", issue["suggested_modules"])

    def test_wrong_stage_order_when_prerequisite_is_same_or_later_stage(self):
        for trend_stage in (1, 2):
            with self.subTest(trend_stage=trend_stage):
                playbook = {
                    "id": "bad-order",
                    "name": "顺序错位",
                    "target": {"keyword": "护眼台灯", "platform": "all"},
                    "blocks": [
                        {"id": "b1", "type": "market_insight", "stage": 1, "title": "市场解析与评价", "params": {}},
                        {"id": "b2", "type": "market_trend", "stage": trend_stage, "title": "跨市场热度与搜索量", "params": {}},
                    ],
                }
                res = workbench.validate_playbook_composition(playbook)
                self.assertFalse(res["ok"])
                self.assertEqual(res["issues"][0]["code"], "wrong_stage_order")
                self.assertEqual(res["issues"][0]["suggested_modules"], ["market_trend"])

    def test_unrelated_upstream_still_fails_validation(self):
        # trend (store_series) before market_insight (requires market) must fail
        playbook = {
            "id": "wrong-upstream",
            "name": "错配上游",
            "target": {"keyword": "护眼台灯", "platform": "all"},
            "blocks": [
                {"id": "b1", "type": "trend", "stage": 1, "title": "店内销量与转化走势", "params": {}},
                {"id": "b2", "type": "market_insight", "stage": 2, "title": "市场解析与评价", "params": {}},
            ],
        }
        res = workbench.validate_playbook_composition(playbook)
        self.assertFalse(res["ok"])
        self.assertEqual(res["issues"][0]["code"], "missing_prerequisite")
        self.assertEqual(res["issues"][0]["suggested_modules"], ["market_trend"])

    def test_validate_endpoint_requires_auth_and_returns_validation_result(self):
        app = create_app()
        with TestClient(app) as client:
            unauth = client.post("/api/workbench/validate", json={"playbook": {}})
            self.assertEqual(unauth.status_code, 401)
            login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            self.assertEqual(login.status_code, 200)
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            boot = client.get("/api/workbench/bootstrap", headers=headers)
            self.assertEqual(boot.status_code, 200)
            body = boot.json()
            self.assertIn("modules", body)
            self.assertEqual(len(body["modules"]), 10)
            self.assertIn("produces", body["modules"][0])

            bad = client.post(
                "/api/workbench/validate",
                headers=headers,
                json={
                    "playbook": {
                        "id": "p1",
                        "name": "空心方案",
                        "target": {"keyword": "台灯"},
                        "blocks": [{"id": "b1", "type": "market_insight", "stage": 1, "title": "市场解析与评价", "params": {}}],
                    }
                },
            )
            self.assertEqual(bad.status_code, 200)
            self.assertFalse(bad.json()["ok"])
            self.assertEqual(bad.json()["issues"][0]["code"], "missing_prerequisite")


class WorkbenchCouplingRuntimeTests(unittest.TestCase):
    """Adversarial runtime tests for the 4 fixed coupling bugs."""

    def setUp(self):
        self.db = _make_memory_db()
        self.llm = Mock()
        self.llm.chat = Mock(side_effect=AssertionError("LLM must NOT be invoked when blocked_no_data"))

    def tearDown(self):
        self.db.close()

    def test_bug1_solo_market_insight_blocks_without_calling_llm(self):
        block = {"id": "b1", "type": "market_insight", "stage": 1, "title": "市场解析与评价", "params": {}}
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs={}, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "blocked_no_data")
        self.assertFalse(res["has_data"])
        self.llm.chat.assert_not_called()

    def test_bug1_solo_product_design_blocks_without_calling_llm(self):
        block = {"id": "b1", "type": "product_design", "stage": 1, "title": "新品设计与开发方案", "params": {}}
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs={}, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "blocked_no_data")
        self.assertFalse(res["has_data"])
        self.llm.chat.assert_not_called()

    def test_bug2_market_insight_blocks_when_only_unrelated_trend_has_data(self):
        block = {"id": "b2", "type": "market_insight", "stage": 2, "title": "市场解析与评价", "params": {}}
        unrelated_ctx = {
            "trend": {
                "status": "done",
                "card_type": "store_trend",
                "has_data": True,
                "data": {"series": [{"date": "2026-12-27", "units": 12, "sales": 600.0}]},
            }
        }
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs=unrelated_ctx, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "blocked_no_data")
        self.assertFalse(res["has_data"])
        self.llm.chat.assert_not_called()

    def test_bug2_product_design_blocks_when_only_unrelated_trend_has_data(self):
        block = {"id": "b2", "type": "product_design", "stage": 2, "title": "新品设计与开发方案", "params": {}}
        unrelated_ctx = {
            "trend": {
                "status": "done",
                "card_type": "store_trend",
                "has_data": True,
                "data": {"series": [{"date": "2026-12-27", "units": 12, "sales": 600.0}]},
            }
        }
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs=unrelated_ctx, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "blocked_no_data")
        self.assertFalse(res["has_data"])
        self.llm.chat.assert_not_called()

    def test_legacy_client_without_has_data_key_still_satisfies_market_insight(self):
        """Regression guard: legacy run-block callers that omit `has_data` but pass valid `markets` data."""
        block = {"id": "b2", "type": "market_insight", "stage": 2, "title": "市场解析与评价", "params": {}}
        legacy_ctx = {
            "market_trend": {
                "markets": [{"platform": "tmall", "platform_label": "天猫", "sample_count": 5, "monthly_sales": 800}],
            }
        }
        llm_ok = Mock()
        llm_ok.chat = Mock(return_value='{"headline": "天猫领先", "points": ["样本充足"]}')
        res = asyncio.run(
            workbench.execute_block(
                self.db, llm_ok, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs=legacy_ctx, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "done", f"Legacy client without has_data was wrongly blocked: {res}")
        self.assertTrue(res["has_data"])

    def test_bug3_compare_consumes_upstream_fetch_live_items(self):
        block = {"id": "b2", "type": "compare", "stage": 2, "title": "竞品横向对比", "params": {"top_k": 5}}
        fetch_ctx = {
            "fetch": {
                "status": "done",
                "card_type": "price_trend",
                "has_data": True,
                "data": {
                    "keyword": "护眼台灯",
                    "platform": "tmall",
                    "live_items": [
                        {"name": "振牛护眼台灯", "platform": "tmall", "price": 33.8, "promo": "满减", "updated_at": "刚刚采集"},
                        {"name": "飞利浦护眼台灯", "platform": "jd", "price": 129.0, "promo": "", "updated_at": "刚刚采集"},
                    ],
                },
            }
        }
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs=fetch_ctx,
            )
        )
        self.assertEqual(res["status"], "done")
        self.assertTrue(res["has_data"])
        rows = res["data"]["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "振牛护眼台灯")
        self.assertEqual(rows[0]["price"], 33.8)

    def test_bug3_compare_consumes_keyed_fetch_context(self):
        block = {"id": "b2", "type": "compare", "stage": 2, "title": "竞品横向对比", "params": {"top_k": 5}}
        fetch_ctx = {
            "fetch:b1": {
                "status": "done",
                "card_type": "price_trend",
                "has_data": True,
                "data": {
                    "keyword": "护眼台灯",
                    "platform": "tmall",
                    "live_items": [
                        {"name": "振牛护眼台灯", "platform": "tmall", "price": 33.8, "promo": "满减", "updated_at": "刚刚采集"},
                    ],
                },
            }
        }
        res = asyncio.run(
            workbench.execute_block(
                self.db, self.llm, block, {"keyword": "护眼台灯", "platform": "all"},
                context_outputs=fetch_ctx,
            )
        )
        self.assertEqual(res["status"], "done")
        self.assertTrue(res["has_data"])
        self.assertEqual(res["data"]["rows"][0]["name"], "振牛护眼台灯")

    def test_bug4_advice_uses_own_store_series_even_without_upstream(self):
        today = date.today()
        self.db.add(
            StoreDaily(
                day=today - timedelta(days=1),
                store="测试旗舰店",
                platform="tmall",
                sku="护眼台灯标准版",
                units=20,
                sales=2000.0,
                product_cost=1200.0,
                visitors=500,
                orders=20,
                refunds=0,
            )
        )
        self.db.commit()
        block = {"id": "b1", "type": "advice", "stage": 1, "title": "应对建议与毛利测算", "params": {}}
        llm_ok = Mock()
        llm_ok.chat = Mock(return_value='{"headline": "稳价保毛利", "detail": "当前毛利率约 40%。"}')
        res = asyncio.run(
            workbench.execute_block(
                self.db, llm_ok, block, {"keyword": "护眼台灯", "store": "测试旗舰店", "platform": "all"},
                context_outputs={}, allow_concept_draft=False,
            )
        )
        self.assertEqual(res["status"], "done")
        self.assertTrue(res["has_data"])
        self.assertAlmostEqual(res["data"]["margin_pct"], 40.0, places=1)


class WorkbenchPhase2IntegrationTests(unittest.TestCase):
    """Independent QA tests for Phase 2: Watch reuse, Copy reuse, and XHS deep params."""

    def _authed_client(self):
        app = create_app()
        client = TestClient(app)
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        return client, headers

    def test_add_watch_idempotent_by_product_id_and_url(self):
        client, headers = self._authed_client()
        with client:
            payload = {
                "name": "联想ThinkPad双肩包",
                "platform": "jd",
                "product_id": "100008770668",
                "url": "https://item.jd.com/100008770668.html",
                "product_type": "笔记本配件",
            }
            r1 = client.post("/api/workbench/watches", headers=headers, json=payload)
            self.assertEqual(r1.status_code, 200, r1.text)
            body1 = r1.json()
            self.assertFalse(body1["already_watched"])
            wid = body1["watch_id"]

            # Second call with same platform + product_id must be idempotent
            r2 = client.post("/api/workbench/watches", headers=headers, json=payload)
            self.assertEqual(r2.status_code, 200, r2.text)
            body2 = r2.json()
            self.assertTrue(body2["already_watched"])
            self.assertEqual(body2["watch_id"], wid)

            # Verify only 1 Watch row exists in old Watch table
            with client.app.state.sessions() as db:
                count = db.query(Watch).filter_by(platform="jd", product_id="100008770668").count()
                self.assertEqual(count, 1)

    def test_watch_monitor_returns_latest_10_snapshots_and_fallback(self):
        db = _make_memory_db()
        try:
            watch = Watch(
                name="振牛护眼台灯",
                platform="tmall",
                product_id="1016180378820",
                url="https://detail.tmall.com/item.htm?id=1016180378820",
                product_type="照明",
                active=True,
            )
            db.add(watch)
            db.flush()
            base_time = utc_now()
            for i in range(12):
                db.add(
                    WatchSnapshot(
                        watch_id=watch.id,
                        captured_at=base_time - timedelta(hours=12 - i),
                        source="kleardata",
                        source_ref=f"snap-{i}",
                        data={"price": 30.0 + i, "promo": f"活动{i}", "shop_name": "振牛照明旗舰店"},
                    )
                )
            db.commit()

            block = {"id": "b1", "type": "watch_monitor", "stage": 1, "title": "单品监控与变动报告", "params": {"limit": 10}}
            res = asyncio.run(
                workbench.execute_block(db, None, block, {"keyword": "护眼台灯", "platform": "all"})
            )
            self.assertEqual(res["status"], "done")
            self.assertEqual(res["card_type"], "watch_monitor")
            self.assertTrue(res["has_data"])
            items = res["data"]["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(len(items[0]["history"]), 10)
            self.assertEqual(res["data"]["note"], "")

            # Unmatched keyword falls back to recent watches with explanatory note
            res_fb = asyncio.run(
                workbench.execute_block(db, None, block, {"keyword": "完全不匹配的词", "platform": "all"})
            )
            self.assertEqual(len(res_fb["data"]["items"]), 1)
            self.assertIn("最近关注", res_fb["data"]["note"])
        finally:
            db.close()

    def test_collect_and_report_delegate_to_old_competitors_service(self):
        client, headers = self._authed_client()
        with client:
            w = client.post(
                "/api/workbench/watches",
                headers=headers,
                json={"name": "测试台灯", "platform": "jd", "product_id": "99887766", "product_type": "照明"},
            ).json()
            wid = w["watch_id"]

            with patch("app.routes.competitors.collect_watch_now", new=AsyncMock(return_value={"status": "completed", "watch_id": wid})) as mock_collect:
                rc = client.post(f"/api/workbench/watches/{wid}/collect", headers=headers)
                self.assertEqual(rc.status_code, 200, rc.text)
                self.assertEqual(rc.json()["status"], "completed")
                self.assertIn("history", rc.json())
                mock_collect.assert_awaited_once()

            with patch("app.routes.competitors.watch_report", return_value={"watch_id": wid, "report": "单品价格稳定"}) as mock_report:
                rr = client.post(f"/api/workbench/watches/{wid}/report", headers=headers)
                self.assertEqual(rr.status_code, 200, rr.text)
                self.assertEqual(rr.json()["report"], "单品价格稳定")
                mock_report.assert_called_once()

    def test_generate_copy_delegates_to_old_copy_service_and_persists_draft(self):
        client, headers = self._authed_client()
        with client:
            fake_result = {"id": 1, "titles": ["护眼台灯磁吸充插两用"], "bullets": ["无频闪护眼"], "detail": "详情文案"}
            with patch("app.routes.chat.generate_copy", return_value=fake_result) as mock_copy:
                r = client.post(
                    "/api/workbench/generate-copy",
                    headers=headers,
                    json={
                        "product_name": "桌面护眼氛围台灯",
                        "platform": "tmall",
                        "highlights": ["无频闪", "磁吸安装"],
                        "target_audience": "学生宿舍",
                    },
                )
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.json()["titles"], ["护眼台灯磁吸充插两用"])
                mock_copy.assert_called_once()
                call_payload = mock_copy.call_args.args[0]
                self.assertEqual(call_payload.platform, "天猫")
                self.assertIn("桌面护眼氛围台灯", call_payload.product)

    def test_review_xhs_include_details_passes_extra_run_args_only_when_opted_in(self):
        db = _make_memory_db()
        try:
            with patch.object(workbench, "market_providers", return_value=[object()]), patch.object(
                workbench, "run_with_failover", new=AsyncMock(return_value=(None, {"results": []}))
            ) as mock_run:
                asyncio.run(workbench._discussion(db, "护眼台灯", include_details=False))
                self.assertIsNone(mock_run.await_args.kwargs.get("extra_run_args"))

                asyncio.run(workbench._discussion(db, "护眼台灯", include_details=True))
                extra = mock_run.await_args.kwargs.get("extra_run_args")
                self.assertIsInstance(extra, dict)
                self.assertTrue(extra.get("include_details"))
                self.assertTrue(extra.get("include_comments"))
                self.assertEqual(extra.get("max_comment_items"), 5)
        finally:
            db.close()


class WorkbenchPhase3IntegrationTests(unittest.TestCase):
    """Independent QA tests for Phase 3: RAG reuse, Task Center reuse, and graceful fallback."""

    def _authed_client(self):
        app = create_app()
        client = TestClient(app)
        login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        return client, headers

    def test_create_task_reuses_business_plans_idempotently(self):
        client, headers = self._authed_client()
        with client:
            with client.app.state.sessions() as db:
                db.add(
                    StoreDaily(
                        day=date.today() - timedelta(days=1),
                        store="旗舰店",
                        platform="tmall",
                        sku="护眼台灯标准版",
                        units=15,
                        sales=1500.0,
                        product_cost=800.0,
                        visitors=300,
                        orders=15,
                        refunds=0,
                    )
                )
                db.commit()

            payload = {
                "title": "限时券对冲竞品降价",
                "summary": "保持标价不降，发放 10 元限时券稳住转化率",
                "store": "旗舰店",
                "sku": "护眼台灯标准版",
                "platform": "tmall",
                "action_type": "advice",
            }
            r1 = client.post("/api/workbench/create-task", headers=headers, json=payload)
            self.assertEqual(r1.status_code, 200, r1.text)
            body1 = r1.json()
            self.assertTrue(body1["task_id"])
            self.assertEqual(body1["path"], "/tasks")

            # Repeating the same advice must reuse the exact same task_id
            r2 = client.post("/api/workbench/create-task", headers=headers, json=payload)
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertEqual(r2.json()["task_id"], body1["task_id"])

            # Invalid SKU must fail cleanly with 422
            bad = client.post(
                "/api/workbench/create-task",
                headers=headers,
                json={**payload, "sku": "不存在的商品SKU"},
            )
            self.assertEqual(bad.status_code, 422)

    def test_knowledge_base_injection_cap_and_opt_in(self):
        db = _make_memory_db()
        try:
            fake_rag = Mock()
            fake_rag.enabled = True
            fake_rag.search = Mock(return_value=[
                {"content": "知识片段1：护眼台灯国AA级照度标准"},
                {"content": "知识片段2：宿舍磁吸款复购率高"},
                {"content": "知识片段3：高显色指数Ra98是核心卖点"},
                {"content": "知识片段4：超出上限不应被注入"},
            ])
            llm_ok = Mock()
            llm_ok.chat = Mock(return_value='{"headline": "国AA级磁吸护眼台灯", "points": ["符合国AA级标准"]}')
            block = {"id": "b2", "type": "market_insight", "stage": 2, "title": "市场解析与评价", "params": {}}
            ctx = {"market_trend": {"has_data": True, "data": {"markets": [{"platform": "tmall", "sample_count": 5}]}}}

            # Off by default -> rag_engine must not be called
            res_off = asyncio.run(
                workbench.execute_block(
                    db, llm_ok, block, {"keyword": "护眼台灯", "platform": "all"},
                    context_outputs=ctx, use_knowledge_base=False, rag_engine=fake_rag,
                )
            )
            self.assertEqual(res_off["status"], "done")
            fake_rag.search.assert_not_called()
            self.assertNotIn("业务知识库", res_off["source_detail"])

            # Opted-in -> capped at 3 snippets and reflected in source_detail
            res_on = asyncio.run(
                workbench.execute_block(
                    db, llm_ok, block, {"keyword": "护眼台灯", "platform": "all"},
                    context_outputs=ctx, use_knowledge_base=True, rag_engine=fake_rag,
                )
            )
            self.assertEqual(res_on["status"], "done")
            fake_rag.search.assert_called_once()
            self.assertEqual(res_on["source_detail"].get("业务知识库"), "已引用 3 条")
        finally:
            db.close()

    def test_knowledge_base_failure_falls_back_gracefully(self):
        db = _make_memory_db()
        try:
            broken_rag = Mock()
            broken_rag.enabled = True
            broken_rag.search = Mock(side_effect=RuntimeError("vector store offline"))
            llm_ok = Mock()
            llm_ok.chat = Mock(return_value='{"headline": "天猫样本领先", "points": ["可继续推进"]}')
            block = {"id": "b2", "type": "market_insight", "stage": 2, "title": "市场解析与评价", "params": {}}
            ctx = {"market_trend": {"has_data": True, "data": {"markets": [{"platform": "tmall", "sample_count": 5}]}}}

            res = asyncio.run(
                workbench.execute_block(
                    db, llm_ok, block, {"keyword": "护眼台灯", "platform": "all"},
                    context_outputs=ctx, use_knowledge_base=True, rag_engine=broken_rag,
                )
            )
            self.assertEqual(res["status"], "done")
            self.assertTrue(res["has_data"])
            self.assertNotIn("业务知识库", res["source_detail"])
        finally:
            db.close()

    def test_to_float_rejects_masked_douyin_prices_and_keeps_valid_prices(self):
        for masked in ("1??", "¥1??", "1？？", "¥2**", "1??.9", "?99", "¥1??-2??", "券后1**元"):
            with self.subTest(masked=masked):
                self.assertIsNone(workbench._to_float(masked))
        for raw, expected in (("¥33.80", 33.8), ("1,280.5", 1280.5), (179, 179.0), ("0", 0.0)):
            with self.subTest(raw=raw):
                self.assertAlmostEqual(workbench._to_float(raw), expected, places=2)

    def test_vision_prompt_warns_against_masked_price_misread(self):
        captured_prompts = []

        async def fake_vision(settings, prompt, url):
            captured_prompts.append(prompt)
            return {k: "测试描述" for k in workbench.VISION_FIELDS}

        settings = Mock(qwen_api_key="test-key")
        with patch.object(workbench, "_vision_json", side_effect=fake_vision):
            res = asyncio.run(
                workbench.vision_analyze(
                    settings, "抖音防晒衣", "https://example.com/a.jpg", "douyin", None
                )
            )
        self.assertEqual(res["status"], "done")
        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("1??", captured_prompts[0])
        self.assertIn("脱敏", captured_prompts[0])


class WorkbenchTechDebtTests(unittest.TestCase):
    """Independent QA tests for tech-debt fixes: circular import, double-checked cache, atomic save, store RBAC."""

    def test_standalone_import_order_has_no_circular_import(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import app.services.workbench; from app.agents import ChatGraph, ModelError, OrchestratorGraph; print('IMPORT_OK')",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, f"Circular import failed:\n{proc.stderr}")
        self.assertIn("IMPORT_OK", proc.stdout)

    def test_concurrent_official_reviews_double_check_prevents_duplicate_billing(self):
        db = _make_memory_db()
        try:
            async def fake_failover(*args, **kwargs):
                await asyncio.sleep(0.05)
                return None, {
                    "billing": {"settled_credits": 48},
                    "results": [{"data": {"source_data": {"comments": [
                        {"content": "背带很软容量超大，通勤非常舒服"}
                    ]}}}],
                }

            with patch.object(workbench, "market_providers", return_value=[object()]), patch.object(
                workbench, "run_with_failover", new=AsyncMock(side_effect=fake_failover)
            ) as mock_run:
                async def run_two():
                    return await asyncio.gather(
                        workbench.fetch_official_reviews(db, "tmall", "999888777"),
                        workbench.fetch_official_reviews(db, "tmall", "999888777"),
                    )

                r1, r2 = asyncio.run(run_two())
            self.assertEqual(mock_run.await_count, 1, "Concurrent calls should only bill KlearData once")
            self.assertTrue(r1["ok"] and r2["ok"])
            self.assertEqual({r1["from_cache"], r2["from_cache"]}, {False, True})
            self.assertEqual(min(r1["credits_used"] or 0, r2["credits_used"] or 0), 0)
        finally:
            db.close()

    def test_save_playbook_atomic_upsert_and_update(self):
        db = _make_memory_db()
        try:
            p1 = workbench.save_playbook(db, "alice", "pb-atomic", {"name": "初始名", "blocks": []})
            self.assertEqual(p1["name"], "初始名")
            p2 = workbench.save_playbook(db, "alice", "pb-atomic", {"name": "更新名", "blocks": []})
            self.assertEqual(p2["name"], "更新名")
            rows = workbench.list_saved_playbooks(db, "alice")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "更新名")
        finally:
            db.close()

    def test_non_admin_store_list_and_delete_enforces_membership_scope(self):
        from app.auth.security import hash_password

        app = create_app()
        with TestClient(app) as client:
            with client.app.state.sessions() as db:
                member = User(
                    username="operator1",
                    display_name="运营一号",
                    hashed_password=hash_password("op123456"),
                    role="user",
                    is_active=True,
                )
                db.add(member)
                db.flush()
                db.add(StoreMembership(user_id=member.id, store="授权店", platform="tmall"))
                for store_name in ("授权店", "未授权店"):
                    db.add(
                        StoreDaily(
                            day=date.today() - timedelta(days=1),
                            store=store_name,
                            platform="tmall",
                            sku="测试SKU",
                            units=5,
                            sales=500.0,
                        )
                    )
                db.commit()

            op_login = client.post("/api/auth/login", json={"username": "operator1", "password": "op123456"})
            self.assertEqual(op_login.status_code, 200, op_login.text)
            op_headers = {"Authorization": f"Bearer {op_login.json()['access_token']}"}

            # Non-admin only sees authorized store
            stores_resp = client.get("/api/workbench/stores", headers=op_headers)
            self.assertEqual(stores_resp.status_code, 200, stores_resp.text)
            names = [s["store"] for s in stores_resp.json()]
            self.assertEqual(names, ["授权店"])

            # Non-admin attempting to delete unauthorized store gets 403
            forbidden = client.delete("/api/workbench/stores/未授权店", headers=op_headers)
            self.assertEqual(forbidden.status_code, 403)

            # Admin still sees and can delete unauthorized store
            admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
            admin_stores = [s["store"] for s in client.get("/api/workbench/stores", headers=admin_headers).json()]
            self.assertIn("未授权店", admin_stores)
            ok_del = client.delete("/api/workbench/stores/未授权店", headers=admin_headers)
            self.assertEqual(ok_del.status_code, 200)


if __name__ == "__main__":
    unittest.main()
