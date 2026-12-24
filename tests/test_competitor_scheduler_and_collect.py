from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.automation.scheduler import AutomationScheduler, TaskStatus
from app.db.models import Base, McpConnection, Watch, WatchPoll, WatchSnapshot
from app.db.session import build_session_factory, ensure_database_schema
from app.env import Settings
from app.integrations.kleardata import KlearData
from app.integrations.mcp_client import McpError
from app.main import create_app
from app.services.competitors import SHANGHAI


class _DummyLLM:
    api_key = ""


class TestCompetitorSchedulerAndCollect(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_competitors.db"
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
        self.sessions.kw["bind"].dispose()
        self._tmpdir.cleanup()

    def _seed_watches_and_mcp(self):
        with self.sessions.begin() as db:
            conn = McpConnection(
                name="kle-test",
                transport="streamable_http",
                endpoint="https://api.kleardata.ai/mcp",
                enabled=True,
                priority=10,
                market_source=True,
                revision="rev-1",
            )
            w1 = Watch(
                product_type="无线鼠标",
                name="商品1",
                platform="taobao",
                product_id="1001",
                url="https://item.taobao.com/item.htm?id=1001",
                active=True,
            )
            w2 = Watch(
                product_type="笔记本电脑",
                name="商品2",
                platform="jd",
                product_id="2002",
                url="https://item.jd.com/2002.html",
                active=True,
            )
            w3 = Watch(
                product_type="钢笔",
                name="商品3",
                platform="taobao",
                product_id="3003",
                url="https://item.taobao.com/item.htm?id=3003",
                active=True,
            )
            db.add_all([conn, w1, w2, w3])
            db.flush()
            return conn.id, [w1.id, w2.id, w3.id]

    def test_poll_watches_isolates_watch_failure_and_continues_to_third_watch(self):
        """验证第 2 个关注商品发生异常（含 ExceptionGroup）时，不会中断循环，第 3 个商品仍正常采集。"""
        conn_id, watch_ids = self._seed_watches_and_mcp()
        scheduler = AutomationScheduler(self.sessions, self.settings)
        with self.sessions() as db:
            conn = db.get(McpConnection, conn_id)
            provider = KlearData(conn)
            work = db.scalars(select(Watch).order_by(Watch.id)).all()

        called_products: list[str] = []

        async def fake_run_detail(providers, platform, product_id, key, **kwargs):
            called_products.append(product_id)
            if product_id == "2002":
                raise ExceptionGroup(
                    "unhandled errors in a TaskGroup (1 sub-exception)",
                    [httpx.ConnectError("TLS handshake failed")],
                )
            return (
                providers[0],
                {
                    "state": "finished",
                    "results": [
                        {
                            "title": f"商品标题-{product_id}",
                            "price": "99.00",
                            "shop_name": "测试旗舰店",
                        }
                    ],
                },
                "commerce.taobao.product.detail.v2",
            )

        day = date(2026, 12, 9)
        with patch(
            "app.automation.scheduler.run_detail_with_escalation",
            side_effect=fake_run_detail,
        ):
            summary = asyncio.run(scheduler.poll_watches(day, [provider], work))

        self.assertEqual(called_products, ["1001", "2002", "3003"])
        self.assertEqual(
            summary,
            {"total": 3, "succeeded": 2, "pending": 0, "failed": 1, "skipped": 0},
        )

        with self.sessions() as db:
            w1 = db.get(Watch, watch_ids[0])
            w2 = db.get(Watch, watch_ids[1])
            w3 = db.get(Watch, watch_ids[2])
            self.assertIsNone(w1.last_error)
            self.assertIsNotNone(w2.last_error)
            self.assertIsNone(w3.last_error)

            p1 = db.get(WatchPoll, (day, watch_ids[0]))
            p2 = db.get(WatchPoll, (day, watch_ids[1]))
            p3 = db.get(WatchPoll, (day, watch_ids[2]))
            self.assertTrue(p1.done)
            self.assertFalse(p2.done)
            self.assertIsNone(p2.claimed_at)
            self.assertTrue(p3.done)

            snaps = db.scalars(select(WatchSnapshot).order_by(WatchSnapshot.watch_id)).all()
            self.assertEqual([s.watch_id for s in snaps], [watch_ids[0], watch_ids[2]])

    def test_tick_marks_competitor_task_failed_when_all_watches_fail(self):
        """全部商品采集均失败时，定时任务状态不应标记为 SUCCESS。"""
        conn_id, watch_ids = self._seed_watches_and_mcp()
        scheduler = AutomationScheduler(self.sessions, self.settings)
        scheduler.enable_task("competitor_monitor")
        now = datetime(2026, 12, 9, 13, 0, tzinfo=SHANGHAI)

        async def fake_fail(*args, **kwargs):
            raise McpError("MCP 连接超时", error_code="mcp_connect_timeout")

        with (
            patch.object(KlearData, "supports_detail_requests", new=AsyncMock(return_value=True)),
            patch("app.automation.scheduler.run_detail_with_escalation", side_effect=fake_fail),
        ):
            asyncio.run(scheduler.tick(now))

        comp_task = scheduler.get_task("competitor_monitor")
        self.assertEqual(comp_task.status, TaskStatus.FAILED)
        self.assertEqual(comp_task.error_count, 1)
        self.assertEqual(comp_task.last_result["failed"], 3)
        self.assertEqual(comp_task.last_result["succeeded"], 0)

        with self.sessions() as db:
            for wid in watch_ids:
                w = db.get(Watch, wid)
                self.assertIn("MCP 连接超时", w.last_error or "")
                poll = db.get(WatchPoll, (now.date(), wid))
                self.assertFalse(poll.done)
                self.assertIsNone(poll.claimed_at)

    def test_search_locks_stale_receipt_across_restart(self):
        from fastapi import HTTPException
        from app.db.models import WatchProductSearch
        from app.routes.competitors import _run_watch_search
        conn_id, _ = self._seed_watches_and_mcp()
        with self.sessions.begin() as db:
            conn = db.get(McpConnection, conn_id)
            db.add(WatchProductSearch(id="search", keyword="杯", credits=2,
                   connection=dict(id=conn_id, revision=conn.revision, platform="jd")))
        stale = dict(task_ref="test", state="awaiting_approval", control={"kind": "approval_stale"})
        with patch.object(KlearData, "run", new=AsyncMock(return_value=stale)) as run, \
                patch.object(KlearData, "refresh", new=AsyncMock()) as refresh:
            for read_only in (False, False, True):
                with self.sessions() as db, self.assertRaises(HTTPException) as error:
                    search = db.get(WatchProductSearch, "search")
                    asyncio.run(_run_watch_search(db, search, read_only=read_only))
                self.assertEqual(error.exception.status_code, 409)
            run.assert_awaited_once()
            refresh.assert_not_awaited()

    def test_blocked_manual_request_stops_second_click_and_daily_poll(self):
        from fastapi import HTTPException
        from app.routes.competitors import collect_watch_now
        conn_id, watch_ids = self._seed_watches_and_mcp()
        stale = dict(task_ref="test", state="awaiting_approval", control={"kind": "approval_stale"})
        with patch.object(KlearData, "run", new=AsyncMock(return_value=stale)) as run:
            for _ in range(2):
                with self.sessions() as db, self.assertRaises(HTTPException) as error:
                    asyncio.run(collect_watch_now(watch_ids[0], db))
                self.assertEqual(error.exception.status_code, 409)
            with self.sessions() as db:
                provider = KlearData(db.get(McpConnection, conn_id))
                work = [db.get(Watch, watch_ids[0])]
            scheduler = AutomationScheduler(self.sessions, self.settings)
            summary = asyncio.run(scheduler.poll_watches(date(2026, 12, 9), [provider], work))
            self.assertEqual(summary["skipped"], 1)
            run.assert_awaited_once()

    def test_terminal_detail_failure_does_not_create_snapshot_or_repeat(self):
        from fastapi import HTTPException
        from app.routes.competitors import collect_watch_now
        conn_id, ids = self._seed_watches_and_mcp()
        failed = dict(task_ref="test", state="finished", completion={"kind": "failed"},
                      steps=[dict(state="failed", reason_code="collection_failed")],
                      results=[{"price": "88.00"}])
        with patch.object(KlearData, "run", new=AsyncMock(return_value=failed)) as run:
            for status in (502, 409):
                with self.sessions() as db, self.assertRaises(HTTPException) as error:
                    asyncio.run(collect_watch_now(ids[0], db))
                self.assertEqual(error.exception.status_code, status)
            with self.sessions() as db:
                provider = KlearData(db.get(McpConnection, conn_id))
                work = [db.get(Watch, ids[1])]
            scheduler = AutomationScheduler(self.sessions, self.settings)
            for key in ("failed", "skipped"):
                result = asyncio.run(scheduler.poll_watches(date(2026, 12, 9), [provider], work))
                self.assertEqual(result[key], 1)
            self.assertEqual(run.await_count, 2)
        with self.sessions() as db:
            self.assertEqual(db.query(WatchSnapshot).count(), 0)
            for wid in ids[:2]:
                self.assertIn("collection_failed", db.get(Watch, wid).last_error)

    def test_collection_review_requires_admin_and_never_resubmits(self):
        from app.auth.dependencies import get_current_user
        from app.auth.schemas import UserInfo
        from app.db.models import CollectionReview, ManualCollection
        _, ids = self._seed_watches_and_mcp()
        wid = ids[1]
        with self.sessions.begin() as db:
            db.get(Watch, wid).last_error = "采集失败"
            db.add(ManualCollection(watch_id=wid, request_key="original", connection={},
                                    task_ref="local", blocked=True))
        app = create_app(settings=self.settings, llm=_DummyLLM())
        user = UserInfo(username="tester", role="user", is_active=True, display_name="tester")
        app.dependency_overrides[get_current_user] = lambda: user
        base = f"/api/competitors/{wid}"
        with TestClient(app) as client, patch.object(KlearData, "run", new=AsyncMock()) as run:
            self.assertEqual(client.post(base + "/reviews").status_code, 403)
            user.role = "admin"
            ticket = client.post(base + "/reviews").json()["review_id"]
            self.assertEqual(ticket, client.post(base + "/reviews").json()["review_id"])
            self.assertEqual(client.patch(base, json={"active": True}).status_code, 409)
            self.assertEqual(client.delete(base).status_code, 409)
            self.assertEqual(client.post(base + "/collect").status_code, 409)
            path = f"{base}/reviews/{ticket}/close"
            self.assertEqual(client.post(path, json={"outcome": "未知"}).status_code, 422)
            for _ in range(2):
                response = client.post(path, json={"outcome": "已结束并核对账单"})
                self.assertFalse(response.json()["active"])
            self.assertEqual(client.post(path, json={"outcome": "未执行"}).status_code, 409)
            run.assert_not_awaited()
        with self.sessions() as db:
            self.assertIsNone(db.get(ManualCollection, wid))
            self.assertEqual(db.get(CollectionReview, ticket).closed_by, "tester")

    def test_manual_collect_endpoint_pending_error_and_success_contracts(self):
        """手动采集接口：采集中(202)返回 ok=False/status=pending，失败返回 503 且写 last_error，成功返回 ok=True/status=completed。"""
        conn_id, watch_ids = self._seed_watches_and_mcp()
        app = create_app(settings=self.settings, llm=_DummyLLM())
        with TestClient(app) as client:
            login = client.post(
                "/api/auth/login",
                json={
                    "username": self.settings.admin_username,
                    "password": self.settings.admin_password,
                },
            )
            self.assertEqual(login.status_code, 200)
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            watch_id = watch_ids[1]

            # 1) 采集中（running）-> HTTP 202，ok=False, status='pending'，不误报已完成
            with patch(
                "app.routes.competitors.run_detail_with_escalation",
                new=AsyncMock(
                    return_value=(
                        None,
                        {"state": "running", "task_ref": "task-123"},
                        "commerce.jd.product.detail",
                    )
                ),
            ):
                resp = client.post(f"/api/competitors/{watch_id}/collect", headers=headers)
            self.assertEqual(resp.status_code, 202)
            body = resp.json()
            self.assertFalse(body["ok"])
            self.assertEqual(body["status"], "pending")
            self.assertIn("暂未生成新快照", body["detail"])

            # 2) 连接失败 -> HTTP 503 且 last_error 已落库
            with patch(
                "app.routes.competitors.KlearData.refresh",
                new=AsyncMock(side_effect=McpError("MCP 连接或代理超时")),
            ):
                resp_err = client.post(f"/api/competitors/{watch_id}/collect", headers=headers)
            self.assertEqual(resp_err.status_code, 503)
            self.assertIn("MCP 连接或代理超时", resp_err.json()["detail"])

            watches_resp = client.get("/api/competitors", headers=headers)
            target = next(item for item in watches_resp.json() if item["id"] == watch_id)
            self.assertIn("MCP 连接或代理超时", target["last_error"] or "")

            # 3) 真正采集成功 -> HTTP 200，ok=True, status='completed', 清空 last_error
            with patch(
                "app.routes.competitors.KlearData.refresh",
                new=AsyncMock(
                    return_value={
                            "state": "finished",
                            "results": [
                                {
                                    "title": "华硕灵耀测试商品",
                                    "price": "10199.00",
                                    "shop_name": "华硕自营旗舰店",
                                }
                            ],
                        }
                ),
            ) as refresh:
                resp_ok = client.post(f"/api/competitors/{watch_id}/collect", headers=headers)
            refresh.assert_awaited_once_with({"task_ref": "task-123"})
            self.assertEqual(resp_ok.status_code, 200)
            ok_body = resp_ok.json()
            self.assertTrue(ok_body["ok"])
            self.assertEqual(ok_body["status"], "completed")
            self.assertGreater(ok_body["snapshot_id"], 0)
            self.assertGreater(ok_body["field_count"], 0)

            watches_after = client.get("/api/competitors", headers=headers)
            target_after = next(item for item in watches_after.json() if item["id"] == watch_id)
            self.assertIsNone(target_after["last_error"])


if __name__ == "__main__":
    unittest.main()
