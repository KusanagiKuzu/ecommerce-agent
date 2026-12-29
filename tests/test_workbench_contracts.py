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

            # Unmatched keyword must return empty (strict match in watch list, no random fallback)
            res_unmatched = asyncio.run(
                workbench.execute_block(db, None, block, {"keyword": "完全不匹配的词", "platform": "all"})
            )
            self.assertEqual(res_unmatched["data"]["items"], [])
            self.assertFalse(res_unmatched["has_data"])
            self.assertIn("未找到", res_unmatched["data"]["note"])

            # Empty keyword must also return empty with prompt note
            res_empty = asyncio.run(
                workbench.execute_block(db, None, block, {"keyword": "", "platform": "all"})
            )
            self.assertEqual(res_empty["data"]["items"], [])
            self.assertFalse(res_empty["has_data"])
            self.assertIn("关键词", res_empty["data"]["note"])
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

            # Workbench task list & approval actions work directly under /api/workbench/tasks
            listed = client.get("/api/workbench/tasks", headers=headers)
            self.assertEqual(listed.status_code, 200, listed.text)
            items = listed.json()["items"]
            self.assertEqual(len(items), 1)
            task = items[0]
            self.assertEqual(task["status"], "waiting_approval")

            approved = client.post(
                f"/api/workbench/tasks/{task['case_id']}/action",
                headers=headers,
                json={"version": task["version"], "action": "approve"},
            )
            self.assertEqual(approved.status_code, 200, approved.text)
            self.assertEqual(approved.json()["status"], "ready")

            paused = client.post(
                f"/api/workbench/tasks/{task['case_id']}/action",
                headers=headers,
                json={"version": approved.json()["version"], "action": "pause"},
            )
            self.assertEqual(paused.status_code, 200, paused.text)
            self.assertEqual(paused.json()["status"], "paused")

            resumed = client.post(
                f"/api/workbench/tasks/{task['case_id']}/action",
                headers=headers,
                json={"version": paused.json()["version"], "action": "resume"},
            )
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertEqual(resumed.json()["status"], "ready")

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


class WorkbenchPhase4ContractsTests(unittest.TestCase):
    """Independent QA tests for Phase 4: param scoping, real metrics, missing_param, and AI follow-up."""

    def test_stray_llm_params_stripped_on_standard_blocks_but_preserved_on_custom(self):
        plan = {
            "id": "p4-strip",
            "name": "测试过滤多余参数",
            "target": {"keyword": "加湿器", "platform": "all", "metric": "搜索量"},
            "blocks": [
                {
                    "id": "b1",
                    "type": "market_trend",
                    "stage": 1,
                    "title": "跨市场热度与搜索量",
                    "params": {
                        "days": 30,
                        "metric": "搜索量",
                        "platforms": "tmall,jd,douyin",
                        "note": "无原生搜索量接口，以平台月销量替代",
                    },
                },
                {
                    "id": "c1",
                    "type": "custom",
                    "stage": 2,
                    "title": "自定义规则块",
                    "params": {"my_custom_key": "保留我", "threshold": 5},
                },
            ],
        }
        normalized = workbench._normalize_plan(plan)
        b1_params = normalized["blocks"][0]["params"]
        self.assertNotIn("platforms", b1_params)
        self.assertNotIn("note", b1_params)
        self.assertEqual(b1_params.get("days"), 30)
        self.assertEqual(b1_params.get("metric"), "月销量")
        c1_params = normalized["blocks"][1]["params"]
        self.assertEqual(c1_params, {"my_custom_key": "保留我", "threshold": 5})

    def test_validate_flags_missing_keyword_on_external_blocks_but_allows_store_only(self):
        missing_plan = {
            "id": "p4-missing-kw",
            "name": "空关键词外部方案",
            "target": {"keyword": "", "platform": "all", "store": ""},
            "blocks": [
                {"id": "b1", "type": "market_trend", "stage": 1, "title": "跨市场热度与搜索量", "params": {}},
                {"id": "b2", "type": "product_list", "stage": 2, "title": "热销商品列表分析", "params": {}},
            ],
        }
        res = workbench.validate_playbook_composition(missing_plan)
        self.assertFalse(res["ok"])
        missing_issues = [i for i in res["issues"] if i["code"] == "missing_param"]
        self.assertEqual(len(missing_issues), 2)
        self.assertTrue(all(i["param"] == "keyword" for i in missing_issues))

        # watch_monitor and compare also require keyword uniformly
        for mod_type, title in (("watch_monitor", "单品监控与变动报告"), ("compare", "竞品横向对比")):
            mod_res = workbench.validate_playbook_composition({
                "id": f"p4-missing-{mod_type}",
                "name": title,
                "target": {"keyword": "", "platform": "all", "store": ""},
                "blocks": [{"id": "b1", "type": mod_type, "stage": 1, "title": title, "params": {}}],
            })
            self.assertFalse(mod_res["ok"])
            self.assertEqual(mod_res["issues"][0]["code"], "missing_param")
            self.assertIn(title, mod_res["issues"][0]["message"])

        # Providing block-level keyword satisfies validation even if target.keyword is empty
        block_kw_plan = {
            "id": "p4-block-kw",
            "name": "模块级关键词",
            "target": {"keyword": "", "platform": "all", "store": ""},
            "blocks": [
                {"id": "b1", "type": "market_trend", "stage": 1, "title": "跨市场热度与搜索量", "params": {"keyword": "加湿器"}},
            ],
        }
        self.assertTrue(workbench.validate_playbook_composition(block_kw_plan)["ok"])

        # Store-only analysis without keyword passes cleanly
        store_only_plan = {
            "id": "p4-store-only",
            "name": "全店分析",
            "target": {"keyword": "", "platform": "all", "store": "旗舰店"},
            "blocks": [
                {"id": "b1", "type": "trend", "stage": 1, "title": "店内销量与转化走势", "params": {"days": 7}},
                {"id": "b2", "type": "product_list", "stage": 1, "title": "热销商品列表分析", "params": {}},
                {"id": "b3", "type": "review", "stage": 2, "title": "差评与消费者偏好提取", "params": {}},
                {"id": "b4", "type": "advice", "stage": 3, "title": "应对建议与毛利测算", "params": {}},
            ],
        }
        store_res = workbench.validate_playbook_composition(store_only_plan)
        self.assertTrue(store_res["ok"], f"Store-only plan should pass: {store_res}")

    def test_market_trend_ranks_by_real_metrics_units_gmv_asp(self):
        db = _make_memory_db()
        try:
            async def fake_failover(providers, operation, inputs, **kwargs):
                dataset = inputs["dataset"]
                if operation == "search_products":
                    return providers[0], {"result_pages": [{"results": []}]}
                # Tmall: highest ASP; Douyin: highest units; JD: highest GMV
                rows_by_platform = {
                    "tmall": [{"units": 100, "gmv": 50000.0, "asp": 500.0}],
                    "jd": [{"units": 400, "gmv": 120000.0, "asp": 300.0}],
                    "douyin": [{"units": 1000, "gmv": 80000.0, "asp": 80.0}],
                }
                return providers[0], {"rows": rows_by_platform[dataset]}

            with patch("app.services.workbench.market_providers", return_value=[object()]), \
                    patch("app.services.workbench.run_with_failover", side_effect=fake_failover):
                for metric_in, expected_metric, expected_top in [
                    ("月销量", "月销量", "douyin"),
                    ("搜索量", "月销量", "douyin"),
                    ("月销售额", "月销售额", "jd"),
                    ("平均成交价", "平均成交价", "tmall"),
                    ("价格", "平均成交价", "tmall"),
                ]:
                    with self.subTest(metric_in=metric_in):
                        out = asyncio.run(
                            workbench.execute_block(
                                db=db,
                                llm=None,
                                block={"id": "b1", "type": "market_trend", "params": {"metric": metric_in}},
                                target={"keyword": "加湿器", "platform": "all"},
                                context_outputs={},
                                allow_live_mcp=True,
                            )
                        )
                        self.assertEqual(out["status"], "done")
                        self.assertEqual(out["data"]["metric"], expected_metric)
                        self.assertEqual(out["data"]["top_platform"], expected_top)
                        self.assertEqual(out["data"]["markets"][0]["platform"], expected_top)
                        self.assertEqual(out["data"]["markets"][0]["progress"], 100)
        finally:
            db.close()

    def test_market_insight_inherits_upstream_metric_when_unspecified(self):
        db = _make_memory_db()
        try:
            captured_payload = {}

            class CapturingLLM:
                api_key = "test"

                def generate(self, system, user, structured=False):
                    captured_payload["user"] = user
                    return '{"headline": "京东销售额领先", "summary": "中高端需求强", "segments": ["办公人群"], "risks": ["同质化"]}'

            out = asyncio.run(
                workbench.execute_block(
                    db=db,
                    llm=CapturingLLM(),
                    block={"id": "b2", "type": "market_insight", "params": {"focus": "客单价与销售额"}},
                    target={"keyword": "加湿器", "platform": "all", "metric": "月销量"},
                    context_outputs={
                        "market_trend": {
                            "has_data": True,
                            "data": {
                                "metric": "月销售额",
                                "top_platform_label": "京东",
                                "markets": [{"platform": "jd", "gmv": 120000, "units": 400, "asp": 300}],
                            },
                        }
                    },
                    allow_live_mcp=False,
                )
            )
            self.assertEqual(out["status"], "done")
            self.assertIn("月销售额", captured_payload.get("user", ""))
        finally:
            db.close()

    def test_compose_passes_current_validation_and_asks_followup_when_underspecified(self):
        # 1. Heuristic mode: underspecified "帮我做个选品方案" without keyword -> asks follow-up question
        blank_plan = {
            "id": "p4-blank",
            "name": "新方案",
            "target": {"keyword": "", "platform": "all", "metric": "月销量"},
            "blocks": [{"id": "b1", "type": "market_trend", "stage": 1, "title": "跨市场热度与搜索量", "params": {}}],
        }
        res_chat = workbench.compose_playbook(None, "帮我做个选品方案", blank_plan, [])
        self.assertEqual(res_chat["mode"], "chat")
        self.assertIn("品类或商品", res_chat["assistant_reply"])

        # 2. LLM mode receives current_validation in user_payload
        seen_payload = {}

        class InspectLLM:
            api_key = "test"

            def generate(self, system, user, structured=False):
                seen_payload["user"] = user
                return '{"mode": "chat", "assistant_reply": "请告诉我你想分析哪个具体品类或商品？"}'

        res_llm = workbench.compose_playbook(InspectLLM(), "帮我看看哪里缺东西", blank_plan, [])
        self.assertEqual(res_llm["mode"], "chat")
        self.assertIn("current_validation", seen_payload["user"])
        self.assertIn("missing_param", seen_payload["user"])

    def test_compose_heuristic_repairs_missing_keyword_and_wrong_order(self):
        broken_plan = {
            "id": "p4-broken",
            "name": "缺损方案",
            "target": {"keyword": "", "platform": "all", "metric": "月销量"},
            "blocks": [
                {"id": "b1", "type": "market_insight", "stage": 1, "title": "市场解析与评价", "params": {}},
            ],
        }
        # User supplies keyword and asks to fix
        repaired = workbench.compose_playbook(None, "就查桌面加湿器，帮我补齐", broken_plan, [])
        self.assertEqual(repaired["mode"], "plan")
        plan = repaired["playbook"]
        self.assertEqual(plan["target"]["keyword"], "桌面加湿器")
        self.assertTrue(workbench.validate_playbook_composition(plan)["ok"], f"Repaired plan invalid: {plan}")

    def test_compose_blocks_llm_borrowing_unmentioned_store_sku_as_keyword(self):
        broken_plan = {
            "id": "p4-no-kw",
            "name": "新方案",
            "target": {"keyword": "", "platform": "all", "metric": "月销量"},
            "blocks": [
                {"id": "b1", "type": "product_design", "stage": 1, "title": "新品设计与开发方案", "params": {}},
            ],
        }

        class CheekyLLM:
            api_key = "test"

            def generate(self, system, user, structured=False):
                # Simulates DeepSeek borrowing "便携制冷小风扇" from readonly_context.products
                return (
                    '{"mode": "plan", "assistant_reply": "已用店内销量最高的便携制冷小风扇补齐。", '
                    '"playbook": {"id": "p4-no-kw", "name": "新方案", '
                    '"target": {"keyword": "便携制冷小风扇", "platform": "all", "metric": "月销量"}, '
                    '"blocks": ['
                    '{"id": "m1", "stage": 1, "type": "market_trend", "title": "跨市场热度与搜索量", "params": {"keyword": "便携制冷小风扇"}},'
                    '{"id": "b1", "stage": 2, "type": "product_design", "title": "新品设计与开发方案", "params": {}}'
                    ']}}'
                )

        res = workbench.compose_playbook(CheekyLLM(), "那帮我补全", broken_plan, [])
        # Structure is repaired, but unmentioned "便携制冷小风扇" is stripped and AI asks for keyword
        self.assertEqual(res["mode"], "plan")
        self.assertEqual(res["playbook"]["target"]["keyword"], "")
        self.assertEqual(res["playbook"]["blocks"][0]["params"].get("keyword", ""), "")
        self.assertEqual(len(res["playbook"]["blocks"]), 2)
        self.assertIn("关键词", res["assistant_reply"])


class WorkbenchPhase5RunInstancesTests(unittest.TestCase):
    """Independent QA tests for global Analysis Archive persistence, owner isolation, and survival after playbook deletion."""

    def test_global_archive_crud_owner_isolation_and_survives_playbook_delete(self):
        app = create_app()
        with TestClient(app) as client:
            from app.auth.security import hash_password

            admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            self.assertEqual(admin_login.status_code, 200, admin_login.text)
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

            with client.app.state.sessions() as db:
                db.add(
                    User(
                        username="operator2",
                        display_name="运营二号",
                        hashed_password=hash_password("op234567"),
                        role="user",
                        is_active=True,
                    )
                )
                db.commit()
            op_login = client.post("/api/auth/login", json={"username": "operator2", "password": "op234567"})
            self.assertEqual(op_login.status_code, 200, op_login.text)
            op_headers = {"Authorization": f"Bearer {op_login.json()['access_token']}"}

            # 1. Save a playbook blueprint and create 3 archives (plus 1 from an unsaved/other playbook id)
            pb_id = "p5-instance-plan"
            put_res = client.put(
                f"/api/workbench/playbooks/{pb_id}",
                headers=admin_headers,
                json={
                    "playbook": {
                        "id": pb_id,
                        "name": "无线充电器方案",
                        "target": {"keyword": "桌面无线充电器", "platform": "jd", "metric": "月销量"},
                        "blocks": [{"id": "b1", "type": "market_trend", "stage": 1, "title": "跨市场热度与搜索量", "params": {}}],
                    }
                },
            )
            self.assertEqual(put_res.status_code, 200, put_res.text)

            created_ids = []
            for idx in range(3):
                snap = {
                    "name": "无线充电器方案",
                    "target": {"keyword": f"充电器{idx}", "platform": "jd", "metric": "月销量"},
                    "blocks": [{"id": "b1", "type": "market_trend", "stage": 1, "title": "跨市场热度与搜索量", "params": {}}],
                    "permissions": {"allow_live_mcp": False},
                    "last_outputs": {"b1": {"status": "done", "card_type": "market_trend", "meta": f"run-{idx}"}},
                }
                r = client.post(
                    f"/api/workbench/playbooks/{pb_id}/runs",
                    headers=admin_headers,
                    json={"snapshot": snap},
                )
                self.assertEqual(r.status_code, 200, r.text)
                body = r.json()
                self.assertIn(f"充电器{idx}", body["summary"])
                self.assertIn("京东", body["summary"])
                created_ids.append(body["id"])

            # Also archive from a second unsaved playbook id -> must succeed without 404
            other_res = client.post(
                "/api/workbench/playbooks/unsaved-temp-id/runs",
                headers=admin_headers,
                json={"snapshot": {"name": "临时方案", "target": {"keyword": "台灯"}, "blocks": [], "last_outputs": {}}},
            )
            self.assertEqual(other_res.status_code, 200, other_res.text)
            other_id = other_res.json()["id"]

            # 2. Global GET /api/workbench/runs returns all 4 archives newest-first
            global_list = client.get("/api/workbench/runs", headers=admin_headers)
            self.assertEqual(global_list.status_code, 200, global_list.text)
            items = global_list.json()
            self.assertEqual(len(items), 4)
            self.assertEqual(items[0]["id"], other_id)

            # 3. Owner isolation: operator2 sees [] globally and cannot delete admin's archive
            self.assertEqual(client.get("/api/workbench/runs", headers=op_headers).json(), [])
            self.assertEqual(client.delete(f"/api/workbench/runs/{other_id}", headers=op_headers).status_code, 404)

            # 4. Deleting the parent playbook MUST KEEP all its archives intact in the global container
            del_pb = client.delete(f"/api/workbench/playbooks/{pb_id}", headers=admin_headers)
            self.assertEqual(del_pb.status_code, 200)
            after_pb_del = client.get("/api/workbench/runs", headers=admin_headers).json()
            self.assertEqual(len(after_pb_del), 4, "Archives must survive parent playbook deletion")

            # 5. User can still explicitly delete an archive manually
            del_one = client.delete(f"/api/workbench/runs/{created_ids[0]}", headers=admin_headers)
            self.assertEqual(del_one.status_code, 200)
            self.assertTrue(del_one.json()["deleted"])
            self.assertEqual(len(client.get("/api/workbench/runs", headers=admin_headers).json()), 3)


class WorkbenchSettingsCenterTests(unittest.TestCase):
    """Independent QA tests for 3-tab Settings Center: model settings, RBAC, cache stats/clear, and browser removal."""

    def test_model_settings_masked_admin_rbac_preserve_key_and_cache_clear(self):
        app = create_app()
        with TestClient(app) as client:
            from app.auth.security import hash_password
            from app.db.models import WorkbenchItemCache

            admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

            with client.app.state.sessions() as db:
                db.add(
                    User(
                        username="viewer1",
                        display_name="普通运营",
                        hashed_password=hash_password("view123456"),
                        role="user",
                        is_active=True,
                    )
                )
                db.add(
                    WorkbenchItemCache(
                        platform="tmall",
                        product_id="998877",
                        detail_json={"price": 99.0},
                    )
                )
                db.commit()
            user_login = client.post("/api/auth/login", json={"username": "viewer1", "password": "view123456"})
            user_headers = {"Authorization": f"Bearer {user_login.json()['access_token']}"}

            # 1. Removed browser endpoints return 404
            self.assertEqual(client.get("/api/workbench/browser/status", headers=admin_headers).status_code, 404)
            self.assertEqual(client.post("/api/workbench/browser/probe", headers=admin_headers, json={}).status_code, 404)

            # 2. Admin saves text_llm & vision_llm keys -> plaintext NEVER returned, masked returned
            secret_text = "sk-test-secret-deepseek-987654"
            save_res = client.put(
                "/api/workbench/settings/models",
                headers=admin_headers,
                json={
                    "role": "text_llm",
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-chat",
                    "api_key": secret_text,
                },
            )
            self.assertEqual(save_res.status_code, 200, save_res.text)
            self.assertNotIn(secret_text, save_res.text)
            body = save_res.json()
            self.assertTrue(body["can_edit"])
            self.assertTrue(body["text_llm"]["configured"])
            self.assertEqual(body["text_llm"]["source"], "settings")
            self.assertIn("7654", body["text_llm"]["api_key_masked"])

            # Updating only model name without api_key preserves stored key
            upd_res = client.put(
                "/api/workbench/settings/models",
                headers=admin_headers,
                json={
                    "role": "text_llm",
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-reasoner",
                },
            )
            self.assertEqual(upd_res.status_code, 200, upd_res.text)
            self.assertTrue(upd_res.json()["text_llm"]["configured"])
            self.assertEqual(upd_res.json()["text_llm"]["model"], "deepseek-reasoner")

            # 3. Non-admin can read masked status (can_edit=False) but gets 403 on PUT/test/cache-clear/MCP-write
            user_view = client.get("/api/workbench/settings/models", headers=user_headers)
            self.assertEqual(user_view.status_code, 200)
            self.assertFalse(user_view.json()["can_edit"])
            self.assertNotIn(secret_text, user_view.text)
            self.assertEqual(
                client.put(
                    "/api/workbench/settings/models",
                    headers=user_headers,
                    json={"role": "text_llm", "base_url": "https://evil.example", "model": "x", "api_key": "k"},
                ).status_code,
                403,
            )
            self.assertEqual(
                client.post(
                    "/api/workbench/settings/models/test",
                    headers=user_headers,
                    json={"role": "text_llm"},
                ).status_code,
                403,
            )
            self.assertEqual(client.delete("/api/workbench/cache", headers=user_headers).status_code, 403)

            # 4. Cache stats and admin clear work cleanly
            stats = client.get("/api/workbench/cache/stats", headers=admin_headers)
            self.assertEqual(stats.status_code, 200)
            self.assertEqual(stats.json()["count"], 1)
            cleared = client.delete("/api/workbench/cache", headers=admin_headers)
            self.assertEqual(cleared.status_code, 200)
            self.assertEqual(cleared.json()["cleared"], 1)
            self.assertEqual(client.get("/api/workbench/cache/stats", headers=admin_headers).json()["count"], 0)

    def test_legacy_unprefixed_preset_delete_and_chat_mode_never_mutates_plan(self):
        app = create_app()
        with TestClient(app) as client:
            admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

            # 1. Insert a legacy unprefixed preset row id='product_dev' owned by 'admin'
            with client.app.state.sessions() as db:
                db.execute(
                    workbench.workbench_playbooks.insert().values(
                        id="product_dev",
                        owner="admin",
                        name="全网选品与新品开发",
                        payload={"id": "product_dev", "name": "全网选品与新品开发", "blocks": [], "target": {}},
                    )
                )
                db.commit()
            del_res = client.delete("/api/workbench/playbooks/product_dev", headers=headers)
            self.assertEqual(del_res.status_code, 200, del_res.text)

            # 2. Explicit chat_mode='chat' NEVER mutates playbook even if LLM tries to return mode='plan'
            class PlanPushingLLM:
                api_key = "test"

                def generate(self, system, user, structured=False):
                    return (
                        '{"mode": "plan", "assistant_reply": "建议先分析全店热销榜，如需建方案请切到方案模式。", '
                        '"playbook": {"id": "mutated", "name": "不应被创建", "target": {"keyword": "连衣裙"}, "blocks": []}}'
                    )

            original = {"id": "keep-me", "name": "原方案", "target": {"keyword": ""}, "blocks": []}
            with patch.object(client.app.state, "llm", PlanPushingLLM(), create=True):
                res = client.post(
                    "/api/workbench/compose",
                    headers=headers,
                    json={"message": "帮我分析素雅女装天猫旗舰店的全部商品", "playbook": original, "chat_mode": "chat"},
                )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["mode"], "chat")
            self.assertEqual(body["playbook"]["id"], "keep-me")
            self.assertFalse(body["needs_approval"])


class WatchSnapshotMatchRegressionTests(unittest.TestCase):
    """Regression tests ensuring _match_watches reads price and promo from WatchSnapshot.data JSON."""

    def test_match_watches_compare_and_fetch_read_snapshot_json(self):
        app = create_app()
        with TestClient(app) as client:
            base_time = utc_now()
            with client.app.state.sessions() as db:
                watch = Watch(
                    name="无线鼠标静音办公款",
                    product_type="无线鼠标",
                    platform="tmall",
                    product_id="1001908842435",
                    url="https://item.taobao.com/item.htm?id=1001908842435",
                    active=True,
                )
                db.add(watch)
                db.flush()
                db.add(
                    WatchSnapshot(
                        watch_id=watch.id,
                        captured_at=base_time - timedelta(days=1),
                        source="kleardata",
                        source_ref="snap-prev",
                        data={"price": "20.00", "promotion": "满19减1"},
                    )
                )
                db.add(
                    WatchSnapshot(
                        watch_id=watch.id,
                        captured_at=base_time,
                        source="kleardata",
                        source_ref="snap-latest",
                        data={"price": "18.60", "promotion": "原价 ¥20.00，现价 ¥18.60"},
                    )
                )
                db.commit()

                matched = workbench._match_watches(db, {"keyword": "无线鼠标", "platform": "all"}, limit=5)
                self.assertEqual(len(matched), 1)
                self.assertAlmostEqual(matched[0]["price"], 18.6)
                self.assertAlmostEqual(matched[0]["prev_price"], 20.0)
                self.assertAlmostEqual(matched[0]["delta_pct"], -7.0)
                self.assertEqual(matched[0]["promo"], "原价 ¥20.00，现价 ¥18.60")

                compare_out = asyncio.run(
                    workbench.execute_block(
                        db,
                        None,
                        {"id": "b_cmp", "stage": 1, "type": "compare", "params": {"limit": 5}},
                        {"keyword": "无线鼠标", "platform": "all"},
                        allow_live_mcp=False,
                    )
                )
                self.assertEqual(compare_out["status"], "done")
                self.assertTrue(compare_out["has_data"])
                self.assertAlmostEqual(compare_out["data"]["rows"][0]["price"], 18.6)
                self.assertAlmostEqual(compare_out["data"]["rows"][0]["delta_pct"], -7.0)

                fetch_out = asyncio.run(
                    workbench.execute_block(
                        db,
                        None,
                        {"id": "b_fetch", "stage": 1, "type": "fetch", "params": {"days": 7, "limit": 5}},
                        {"keyword": "无线鼠标", "platform": "all"},
                        allow_live_mcp=False,
                    )
                )
                self.assertEqual(fetch_out["status"], "done")
                self.assertTrue(fetch_out["has_data"])
                self.assertEqual(fetch_out["data"]["data_source_type"], "watch")
                self.assertEqual(fetch_out["data"]["data_source_label"], "竞品监控快照")
                self.assertAlmostEqual(fetch_out["data"]["price"], 18.6)
                self.assertAlmostEqual(fetch_out["data"]["delta_pct"], -7.0)
                self.assertEqual(len(fetch_out["data"]["series"]), 2)

                # Adding matching StoreDaily triggers source choice when data_source=auto
                db.add(
                    StoreDaily(
                        day=date.today() - timedelta(days=2),
                        store="天猫官方旗舰店",
                        platform="tmall",
                        sku="无线鼠标静音办公款",
                        units=10,
                        sales=210.0,
                        product_cost=100.0,
                        visitors=200,
                        orders=10,
                        refunds=0,
                    )
                )
                db.add(
                    StoreDaily(
                        day=date.today() - timedelta(days=1),
                        store="天猫官方旗舰店",
                        platform="tmall",
                        sku="无线鼠标静音办公款",
                        units=12,
                        sales=240.0,
                        product_cost=120.0,
                        visitors=220,
                        orders=12,
                        refunds=0,
                    )
                )
                db.commit()

                ambiguous = asyncio.run(
                    workbench.execute_block(
                        db,
                        None,
                        {"id": "b_fetch", "stage": 1, "type": "fetch", "params": {"days": 7, "limit": 5, "data_source": "auto"}},
                        {"keyword": "无线鼠标", "platform": "all"},
                        allow_live_mcp=True,
                    )
                )
                self.assertTrue(ambiguous["data"]["needs_source_choice"])
                self.assertEqual(ambiguous["data"]["data_source_type"], "ambiguous")
                self.assertIn("watch", ambiguous["data"]["available_sources"])
                self.assertIn("store", ambiguous["data"]["available_sources"])

                store_chosen = asyncio.run(
                    workbench.execute_block(
                        db,
                        None,
                        {"id": "b_fetch", "stage": 1, "type": "fetch", "params": {"days": 7, "limit": 5, "data_source": "store"}},
                        {"keyword": "无线鼠标", "platform": "all"},
                        allow_live_mcp=True,
                    )
                )
                self.assertFalse(store_chosen["data"]["needs_source_choice"])
                self.assertEqual(store_chosen["data"]["data_source_type"], "store")
                self.assertEqual(store_chosen["data"]["data_source_label"], "店铺经营数据")
                self.assertEqual(len(store_chosen["data"]["series"]), 2)

                # Chat reply selects watch source without invoking LLM
                reply = workbench.compose_playbook(
                    None,
                    "用竞品监控快照",
                    {
                        "id": "p1",
                        "target": {"keyword": "无线鼠标", "platform": "all"},
                        "blocks": [{"id": "b_fetch", "stage": 1, "type": "fetch", "params": {"data_source": "auto"}}],
                        "last_outputs": {"b_fetch": ambiguous},
                    },
                    ["天猫官方旗舰店"],
                    db=db,
                )
                self.assertEqual(reply["mode"], "plan")
                self.assertEqual(reply["playbook"]["blocks"][0]["params"]["data_source"], "watch")

    def test_compare_full_snapshot_fields_external_backfill_and_add_watch_with_snapshot(self):
        app = create_app()
        with TestClient(app) as client:
            admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
            headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
            with client.app.state.sessions() as db:
                w = Watch(
                    name="无线鼠标静音办公款",
                    product_type="无线鼠标",
                    platform="tmall",
                    product_id="1001",
                    url="https://detail.tmall.com/item.htm?id=1001",
                    active=True,
                )
                db.add(w)
                db.flush()
                db.add(
                    WatchSnapshot(
                        watch_id=w.id,
                        captured_at=utc_now(),
                        source="kleardata",
                        source_ref="cmp-snap-1",
                        data={
                            "price": "18.60",
                            "promotion": "满19减1",
                            "main_image": "https://img.example.com/1001.jpg",
                            "shop_name": "柳弋数码专营店",
                            "selling_points": "静音双模、人体工学",
                            "sku_summary": "黑色充电款",
                            "stock": "88",
                            "delivery_from": "广东深圳",
                        },
                    )
                )
                db.commit()

                async def fake_search(_db, _kw, plat, _limit, _terms, _detail):
                    if plat != "jd":
                        return []
                    return [
                        {"name": "罗技M330静音无线鼠标", "platform": "jd", "product_id": "2002", "url": "https://item.jd.com/2002.html"},
                    ]

                async def fake_detail(_db, plat, pid, url, name, **_kw):
                    return {
                        "status": "done",
                        "data": {
                            "name": name,
                            "platform": plat,
                            "product_id": pid,
                            "url": url,
                            "price": 79.0,
                            "main_image": "https://img.example.com/2002.jpg",
                            "shop_name": "罗技京东自营旗舰店",
                            "promo": "限时直降 10 元",
                            "selling_points": "轻音按键、长续航",
                            "sku_summary": "静谧黑",
                            "stock": "500",
                            "delivery_from": "北京",
                        },
                    }

                with patch("app.services.workbench._search_range", side_effect=fake_search), \
                     patch("app.services.workbench.item_detail", side_effect=fake_detail):
                    out = asyncio.run(
                        workbench.execute_block(
                            db,
                            None,
                            {"id": "b_cmp", "stage": 1, "type": "compare", "params": {"top_k": 2}},
                            {"keyword": "无线鼠标", "platform": "all"},
                            allow_live_mcp=True,
                        )
                    )
                rows = out["data"]["rows"]
                self.assertEqual(len(rows), 2)
                local_row, ext_row = rows[0], rows[1]
                # Local watch row carries complete snapshot fields
                self.assertFalse(local_row["is_external"])
                self.assertEqual(local_row["main_image"], "https://img.example.com/1001.jpg")
                self.assertEqual(local_row["shop_name"], "柳弋数码专营店")
                self.assertEqual(local_row["selling_points"], "静音双模、人体工学")
                self.assertEqual(local_row["delivery_from"], "广东深圳")
                # External backfilled row is clearly tagged, enriched, and has clickable url + snapshot_fields
                self.assertTrue(ext_row["is_external"])
                self.assertEqual(ext_row["origin_type"], "external_mcp")
                self.assertEqual(ext_row["url"], "https://item.jd.com/2002.html")
                self.assertAlmostEqual(ext_row["price"], 79.0)
                self.assertEqual(ext_row["shop_name"], "罗技京东自营旗舰店")
                self.assertEqual(ext_row["selling_points"], "轻音按键、长续航")
                self.assertIn("selling_points", ext_row["snapshot_fields"])

            # Adding external item to watch with custom product_type + name also saves initial snapshot
            added = client.post(
                "/api/workbench/watches",
                headers=headers,
                json={
                    "product_type": "静音办公鼠标",
                    "name": "罗技M330主力竞品",
                    "platform": "jd",
                    "product_id": "2002",
                    "url": "https://item.jd.com/2002.html",
                    "initial_snapshot": ext_row["snapshot_fields"],
                },
            )
            self.assertEqual(added.status_code, 200, added.text)
            watch_id = added.json()["watch_id"]
            hist = client.get(f"/api/competitors/{watch_id}/history", headers=headers)
            self.assertEqual(hist.status_code, 200, hist.text)
            self.assertEqual(len(hist.json()["history"]), 1)
            self.assertEqual(hist.json()["history"][0]["fields"]["price"], "79.00")
            self.assertEqual(hist.json()["history"][0]["fields"]["shop_name"], "罗技京东自营旗舰店")


if __name__ == "__main__":
    unittest.main()
