import asyncio
import os
from contextlib import nullcontext
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from app.db.models import McpConnection, Base, ManualCollection, Watch
from app.db.session import build_session_factory
from app.integrations.kleardata import KlearData, task_read_attempts
from app.integrations.mcp_client import McpError
from app.routes.competitors import collect_watch_now, _read_progress
from fastapi import HTTPException


class TaskReadTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, KLEARDATA_READ_ATTEMPTS="3"))
        self.sleep = self.enterContext(patch("app.integrations.kleardata.asyncio.sleep", new_callable=AsyncMock))
        self.call = self.enterContext(patch("app.integrations.kleardata._call", new_callable=AsyncMock))
        self.provider = KlearData(McpConnection(id=7, revision="test", transport="streamable_http"))
        self.provider.client.session = Mock(side_effect=lambda **kwargs: nullcontext(object()))
        self.transient = McpError("offline", error_code="mcp_http_503")

    async def test_reconnect_original_ref_and_notify(self):
        messages = []
        self.provider.on_read_retry = messages.append
        self.call.side_effect = [self.transient, McpError("timeout", error_code="mcp_read_timeout"),
                                 {"state": "finished"}, {"results": [1]}]
        result = await self.provider.refresh({"task_ref": "original"})
        self.assertEqual(result["result_pages"], [{"results": [1]}])
        self.assertEqual([x.args[0] for x in self.sleep.await_args_list], [1, 2])
        self.assertEqual(len(messages), 2)
        self.assertIn("2/3", messages[0])
        self.assertIn("3/3", messages[1])
        for call in self.call.await_args_list:
            self.assertEqual(call.args[1], "task")
            self.assertEqual(call.args[2]["task_ref"], "original")
        for call in self.provider.client.session.call_args_list:
            self.assertEqual(call.kwargs, {"handshake_retries": 0})

    async def test_stop_on_auth_billing_terminal_or_cancel(self):
        for code in ("mcp_http_401", "mcp_http_402", "mcp_http_403", "mcp_http_429"):
            self.call.side_effect = McpError(code, error_code=code)
            with self.assertRaises(McpError):
                await self.provider.task_status("original")
        self.call.side_effect = [{"state": "finished", "completion": {"kind": "failed"}},
                                 {"error": {"code": "approval_stale"}}, asyncio.CancelledError()]
        await self.provider.refresh({"task_ref": "original"})
        await self.provider.refresh({"task_ref": "original"})
        with self.assertRaises(asyncio.CancelledError):
            await self.provider.refresh({"task_ref": "original"})
        self.sleep.assert_not_awaited()
        self.assertEqual(self.call.await_count, 7)

    async def test_submission_not_retried(self):
        self.provider._cached_supports_run = lambda: True
        self.call.side_effect = self.transient
        with self.assertRaises(McpError):
            await self.provider.run("detail", {}, "key")
        self.call.assert_awaited_once()
        self.sleep.assert_not_awaited()

    async def test_persist_ref_before_read_failure(self):
        sessions = build_session_factory("sqlite:///:memory:")
        engine = sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.provider.run = AsyncMock(return_value={"state": "running", "task_ref": "original"})
        self.call.side_effect = self.transient
        with sessions.begin() as db:
            db.add(Watch(id=1, product_type="杯", name="测试", platform="jd",
                         product_id="1001", url="https://item.jd.com/1001.html", active=False))
        with sessions() as db, patch("app.routes.competitors.market_providers", return_value=[self.provider]), \
                patch("app.routes.competitors.market_provider", return_value=self.provider):
            for _ in range(2):
                with self.assertRaises(HTTPException) as err:
                    await collect_watch_now(1, db)
                self.assertIn("已尝试读取 3 次", err.exception.detail)
                self.assertNotIn(1, _read_progress)
                self.assertEqual(db.get(ManualCollection, 1).task_ref, "original")
                db.rollback()
        self.provider.run.assert_awaited_once()
        self.assertEqual(self.call.await_count, 6)

    def test_bounds(self):
        for value, expected in (("0", 1), ("1", 1), ("999", 5), ("bad", 3)):
            os.environ["KLEARDATA_READ_ATTEMPTS"] = value
            self.assertEqual(task_read_attempts(), expected)
