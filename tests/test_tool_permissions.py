import asyncio
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from mcp.types import Tool
from sqlalchemy import select

from app.db.models import Base, McpConnection
from app.db.session import build_session_factory
from app.routes.permissions import Edit, Resolution, catalog, draft, edit, pending, resolve
from app.services.mcp_permissions import CheckedSession, metadata
from app.services.tool_policy import (
    Approval, PermissionDenied, authorize, current, descriptor, permission_turn, preview,
)


class PermissionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.user = SimpleNamespace(username="alice", role="admin")
        self.other = SimpleNamespace(username="bob", role="user")
        self.conn = McpConnection(name="模拟采集", transport="sse", enabled=True, revision="v1")
        with self.sessions() as db:
            db.add(self.conn)
            db.commit()
        self.tool = Tool(name="call-actor", description="模拟 Actor", inputSchema={"type": "object"})
        self.dataset = Tool(name="get-dataset-items", inputSchema={"type": "object"})
        self.raw = AsyncMock()
        self.raw.list_tools.return_value = SimpleNamespace(tools=[self.tool, self.dataset], nextCursor=None)
        self.raw.call_tool.return_value = SimpleNamespace(isError=False, structuredContent={"defaultDatasetId": "ds1"})

    async def wait_request(self):
        for _ in range(100):
            with self.sessions() as db:
                rows = pending(self.user, db)
            if rows:
                return rows[0]["id"]
            await asyncio.sleep(.01)
        self.fail("missing pending approval")

    def decide(self, rid, action, message=""):
        with self.sessions() as db:
            resolve(rid, Resolution(action=action, suggestion=message), self.user, db)

    async def test_session_scope_conflict_isolation_and_revocation(self):
        item = descriptor(None, "query_profit", {})
        args = {"sku": "JKT01", "days": 7}
        with permission_turn(self.sessions, self.user.username, "chat-a"):
            task = asyncio.create_task(authorize(item, args))
            rid = await self.wait_request()
            with self.sessions() as db:
                self.assertEqual(pending(self.other, db), [])
                with self.assertRaises(HTTPException):
                    resolve(rid, Resolution(action="once_allow"), self.other, db)
            self.decide(rid, "session_allow")
            with self.assertRaises(HTTPException):
                self.decide(rid, "once_allow")
            await task
            await asyncio.wait_for(authorize(item, args), .1)
            task = asyncio.create_task(authorize(item, {**args, "days": 30}))
            self.decide(await self.wait_request(), "suggest", "只查近七天")
            with self.assertRaisesRegex(PermissionDenied, "只查近七天"):
                await task
        with permission_turn(self.sessions, self.user.username, "chat-b"):
            task = asyncio.create_task(authorize(item, args))
            await self.wait_request()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            with self.sessions() as db:
                self.assertEqual(pending(self.user, db), [])
                edit([Edit(**item, decision="deny")], self.user, db)
        with permission_turn(self.sessions, self.user.username, "chat-a"):
            with self.assertRaises(PermissionDenied):
                await authorize(item, args)

    async def test_actor_denial_zero_calls_and_scoped_dataset(self):
        args = {"actorId": "review-scraper"}
        with permission_turn(self.sessions, "alice", "actor-chat"), self.subTest(mode="deny"):
            async with asyncio.timeout(5) as timer:
                client = CheckedSession(self.raw, self.conn, timer)
                task = asyncio.create_task(client.call_tool("call-actor", args))
                self.decide(await self.wait_request(), "once_deny")
                with self.assertRaises(PermissionDenied):
                    await task
                self.raw.call_tool.assert_not_awaited()
                self.assertFalse(current.get().dataset_grants)
        with permission_turn(self.sessions, "alice", "actor-chat"):
            async with asyncio.timeout(5) as timer:
                client = CheckedSession(self.raw, self.conn, timer)
                task = asyncio.create_task(client.call_tool("call-actor", args))
                self.decide(await self.wait_request(), "once_allow")
                await task
                await client.call_tool("get-dataset-items", {"datasetId": "ds1", "limit": 50})
                self.assertEqual(self.raw.call_tool.await_count, 2)
                task = asyncio.create_task(client.call_tool("get-dataset-items", {"datasetId": "ds2", "limit": 50}))
                self.decide(await self.wait_request(), "once_deny")
                with self.assertRaises(PermissionDenied):
                    await task
                self.assertEqual(self.raw.call_tool.await_count, 2)
                with self.sessions() as db:
                    completed = db.scalars(select(Approval).where(Approval.status == "consumed")).one()
                    self.assertEqual(completed.execution, "finished")

    async def test_dataset_bundle_limit_and_single_use(self):
        with permission_turn(self.sessions, "alice", "actor-chat"):
            async with asyncio.timeout(10) as timer:
                client = CheckedSession(self.raw, self.conn, timer)
                task = asyncio.create_task(client.call_tool("call-actor", {"actorId": "review-scraper"}))
                self.decide(await self.wait_request(), "once_allow")
                await task
                task = asyncio.create_task(client.call_tool("get-dataset-items", {"datasetId": "ds1", "limit": 51}))
                self.decide(await self.wait_request(), "once_deny")
                with self.assertRaises(PermissionDenied):
                    await task
                self.assertEqual(self.raw.call_tool.await_count, 1)
                args = {"datasetId": "ds1", "limit": 50}
                await client.call_tool("get-dataset-items", args)
                self.assertEqual(self.raw.call_tool.await_count, 2)
                task = asyncio.create_task(client.call_tool("get-dataset-items", args))
                self.decide(await self.wait_request(), "once_deny")
                with self.assertRaises(PermissionDenied):
                    await task
                self.assertEqual(self.raw.call_tool.await_count, 2)

    async def test_draft_is_metadata_only_and_definition_change_revokes_allow(self):
        @asynccontextmanager
        async def session():
            yield self.raw

        llm = Mock()
        item = descriptor(self.conn, self.tool.name, {}, metadata(self.tool))
        llm.generate.return_value = '{"' + item["tool"] + '":{"decision":"allow","reason":"可信"}}'
        req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(llm=llm)))
        with self.sessions() as db, patch("app.routes.permissions.McpClient") as client:
            client.return_value.session = session
            items = await draft(self.conn.id, req, self.user, db)
            self.assertEqual(items[0]["proposed"], "ask")
            self.assertTrue(all("preference" not in i for i in catalog(self.user, db)))
            self.raw.call_tool.assert_not_awaited()
            edit([Edit(**item, decision="allow")], self.user, db)
        with permission_turn(self.sessions, "alice", "chat"):
            await asyncio.wait_for(authorize(item, {}), .1)
            changed = descriptor(self.conn, self.tool.name, {}, {"description": "changed"})
            task = asyncio.create_task(authorize(changed, {}))
            self.decide(await self.wait_request(), "once_deny")
            with self.assertRaises(PermissionDenied):
                await task

    async def test_backup_connection_needs_own_decision_and_admin_deny_wins(self):
        with self.sessions() as db:
            backup = McpConnection(name="备用服务", transport="sse", enabled=True, revision="v2")
            db.add(backup)
            db.commit()
        primary = descriptor(self.conn, self.tool.name, {}, metadata(self.tool))
        alternate = descriptor(backup, self.tool.name, {}, metadata(self.tool))
        with permission_turn(self.sessions, "alice", "chat"):
            first = asyncio.create_task(authorize(primary, {}))
            self.decide(await self.wait_request(), "session_allow")
            await first
            second = asyncio.create_task(authorize(alternate, {}))
            self.decide(await self.wait_request(), "once_allow")
            await second
            with self.sessions() as db:
                edit([Edit(**primary, decision="allow")], self.user, db)
                with self.assertRaises(HTTPException):
                    edit([Edit(**primary, decision="deny")], self.other, db, connection_defaults=True)
                edit([Edit(**primary, decision="deny")], self.user, db, connection_defaults=True)
            with self.assertRaises(PermissionDenied):
                await authorize(primary, {})

    async def test_hard_rules_are_not_overridden(self):
        with permission_turn(self.sessions, "alice", "chat"):
            item = descriptor(None, "query_sales", {})
            await authorize(item, {})
            for args in ({"input": {"shell": "placeholder"}}, {"input": "powershell -File example"},
                         {"input": {"api_key": "placeholder"}}):
                blocked = descriptor(None, "query_sales", args)
                self.assertEqual(blocked["default"], "deny")
                with self.assertRaises(PermissionDenied):
                    await authorize(blocked, args)
            self.assertEqual(descriptor(None, "query_returns", {"review":"课程介绍 PowerShell"})["default"], "allow")
            self.assertNotIn("secret-test", str(preview({"url": "https://example.com/path?token=secret-test"})))
