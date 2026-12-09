"""Observable approval triggers: SSE event, pending row, and offline tool dispatch count."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.db.models import Base
from app.db.session import build_session_factory
from app.routes.permissions import Edit, Resolution, edit, pending, resolve
from app.services.tool_policy import PermissionDenied, authorize, descriptor, permission_turn


class ApprovalTriggerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        engine = self.sessions.kw["bind"]
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.user = SimpleNamespace(username="tester", role="user")

    async def check(self, tool, args, *, decision=None, executes=True, chat="chat-a"):
        dispatch = Mock()
        events = []

        def on_event(event):
            self.assertEqual(event["type"], "approval_required")
            events.append(event["id"])
            dispatch.assert_not_called()
            with self.sessions() as db:
                cards = pending(self.user, db)
                self.assertEqual([c["id"] for c in cards], events)
                self.assertEqual(cards[0]["conversation"], chat)
                self.assertIsNotNone(decision, "unexpected approval request")
                resolve(event["id"], Resolution(action=decision), self.user, db)

        with permission_turn(self.sessions, self.user.username, chat, emit=on_event):
            try:
                await asyncio.wait_for(authorize(descriptor(None, tool, args), args), 3)
            except PermissionDenied:
                self.assertFalse(executes, "unexpected denial")
            else:
                dispatch()
        self.assertEqual(len(events), int(decision is not None))
        self.assertEqual(dispatch.call_count, int(executes))
        with self.sessions() as db:
            self.assertEqual(pending(self.user, db), [])

    async def test_default_local_tools(self):
        for tool in ("query_sales", "query_sku_list", "query_inventory", "query_traffic",
                     "query_alerts", "query_returns", "query_competitor_watches", "read_daily_report"):
            with self.subTest(tool=tool):
                await self.check(tool, {})
        for tool in ("query_finance", "query_profit", "read_mcp_cache", "confirm_category_alias"):
            with self.subTest(tool=tool):
                await self.check(tool, {}, decision="once_deny", executes=False)

    async def test_once_and_session_choices_across_turns(self):
        args = {"sku": "JKT01", "days": 7}
        await self.check("query_finance", args, decision="once_allow")
        await self.check("query_finance", args, decision="session_deny", executes=False)
        await self.check("query_finance", args, executes=False)
        await self.check("query_finance", {**args, "days": 30}, decision="session_allow")
        await self.check("query_finance", {"days": 30, "sku": "JKT01"})
        await self.check("query_finance", args, decision="once_deny", executes=False, chat="chat-b")

    async def test_cross_chat_preference_changes_when_card_appears(self):
        args = {"sku": "JKT01", "days": 7}
        item = descriptor(None, "query_sales", args)
        for choice, action, executes in (("ask", "once_deny", False), ("allow", None, True),
                                         ("deny", None, False), ("default", None, True)):
            with self.subTest(choice=choice):
                with self.sessions() as db:
                    edit([Edit(**item, decision=choice)], self.user, db)
                for chat in ("chat-a", "chat-b"):
                    await self.check("query_sales", args, decision=action, executes=executes, chat=chat)
