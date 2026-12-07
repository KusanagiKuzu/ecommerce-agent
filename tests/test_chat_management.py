from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from langgraph.errors import NodeCancelledError
from sqlalchemy import URL, select
from starlette.requests import Request

from app.agents.chat_graph import ChatGraph
from app.agents.orchestrator_graph import OrchestratorGraph
from app.db.models import Base, ConversationContext, ConversationMessage
from app.db.session import build_session_factory
from app.env import Settings
from app.main import create_app
from app.memory.service import MemoryService
from app.services.chat_tasks import get_chat_task_manager
from tests.test_full_system import FakeSmartLLM


def _make_settings(db_path: Path) -> Settings:
    return Settings(
        database_url=URL.create("sqlite+pysqlite", database=str(db_path)),
        llm_provider="deepseek",
        deepseek_key="test-fake-key",
        deepseek_model="deepseek-chat",
        scheduler_enabled=False,
    )


def _auth_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


class FakeTwoToolLLM:
    """Mock LLM：首轮返回两个工具调用，用于验证取消后不再执行后续未触发工具。"""

    api_key = "test-fake-key"

    def __init__(self) -> None:
        self.complete_calls = 0
        self.stream_chunks_emitted = 0

    def generate(self, system_prompt: str, user_prompt: Any, *, structured: bool = False) -> str:
        return "测试答复"

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        structured: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        concise: bool = False,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        self.complete_calls += 1
        has_tool_msg = any(m.get("role") == "tool" for m in messages)
        if tools and not has_tool_msg:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "query_sku_list", "arguments": "{}"},
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {"name": "query_sales", "arguments": "{}"},
                    },
                ],
            }
        return {"role": "assistant", "content": ""}

    async def stream_messages(self, messages: list[dict[str, Any]], *, temperature: float = 0.2):
        for chunk in ("片段一，", "片段二，", "片段三，", "片段四"):
            self.stream_chunks_emitted += 1
            yield chunk
            await asyncio.sleep(0.02)


class FakeSlowDisconnectLLM(FakeSmartLLM):
    """Mock LLM：在产出首个流式分片后等待断连信号触发。"""

    def __init__(self) -> None:
        super().__init__()
        self.first_chunk_emitted = False

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        structured: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        concise: bool = False,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        return {"role": "assistant", "content": ""}

    async def stream_messages(self, messages: list[dict[str, Any]], *, temperature: float = 0.2):
        yield "第一段内容，"
        await asyncio.sleep(0.05)
        self.first_chunk_emitted = True
        for _ in range(3):
            await asyncio.sleep(0.03)
            yield "后续内容"


class FakeControllableStreamLLM(FakeSmartLLM):
    """Mock LLM：产出首段后等待外部释放，用于稳定验证续流、运行中状态与显式停止。"""

    def __init__(self) -> None:
        super().__init__()
        self.first_chunk_emitted = threading.Event()
        self.release_finish = threading.Event()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        structured: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        concise: bool = False,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        return {"role": "assistant", "content": ""}

    async def stream_messages(self, messages: list[dict[str, Any]], *, temperature: float = 0.2):
        yield "第一段内容，"
        await asyncio.sleep(0.02)
        self.first_chunk_emitted.set()
        for _ in range(300):
            if self.release_finish.is_set():
                break
            await asyncio.sleep(0.01)
        yield "后续完整内容"


class ChatStreamingCancelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)
        db_url = URL.create("sqlite+pysqlite", database=str(self.tmp_path / "cancel.db"))
        self.sessions = build_session_factory(db_url)
        engine = self.sessions.kw["bind"]
        Base.metadata.create_all(engine)
        self.memory = MemoryService(session_factory=self.sessions)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    async def test_cancel_event_aborts_chat_graph_before_untriggered_tools(self) -> None:
        llm = FakeTwoToolLLM()
        chat_graph = ChatGraph(self.sessions, llm, memory_service=self.memory)
        cancel_event = asyncio.Event()
        executed_tools: list[str] = []

        orig_execute_local = chat_graph._execute_local

        async def wrapped_execute_local(name: str, raw_args: str):
            executed_tools.append(name)
            res = await orig_execute_local(name, raw_args)
            if name == "query_sku_list":
                cancel_event.set()
            return res

        chat_graph._execute_local = wrapped_execute_local  # type: ignore[method-assign]

        with self.assertRaises((asyncio.CancelledError, NodeCancelledError)):
            await chat_graph.graph.ainvoke(
                {
                    "message": "查询本地 SKU 列表和销量",
                    "conversation_id": "conv-cancel-tools",
                    "local_only": True,
                    "use_local_tools": True,
                    "cancel_event": cancel_event,
                }
            )

        self.assertEqual(executed_tools, ["query_sku_list"])
        self.assertNotIn("query_sales", executed_tools)
        self.assertEqual(llm.complete_calls, 1)

    async def test_cancel_event_aborts_chat_stream_and_skips_assistant_persistence(self) -> None:
        llm = FakeTwoToolLLM()

        async def no_tools_complete(messages, **kwargs):
            llm.complete_calls += 1
            return {"role": "assistant", "content": ""}

        llm.complete = no_tools_complete  # type: ignore[method-assign]
        chat_graph = ChatGraph(self.sessions, llm, memory_service=self.memory)
        cancel_event = asyncio.Event()

        events: list[dict[str, Any]] = []
        async for event in chat_graph.chat_stream(
            "请流式输出建议",
            conversation_id="conv-stream-cancel",
            cancel_event=cancel_event,
        ):
            events.append(event)
            if event.get("type") == "token":
                cancel_event.set()

        token_events = [e for e in events if e.get("type") == "token"]
        self.assertEqual(len(token_events), 1)
        self.assertLess(llm.stream_chunks_emitted, 4)

        with self.sessions() as db:
            assistant_rows = db.scalars(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == "conv-stream-cancel",
                    ConversationMessage.role == "assistant",
                )
            ).all()
        self.assertEqual(assistant_rows, [])

    async def test_cancel_event_aborts_orchestrator_ainvoke_token_slicing(self) -> None:
        llm = FakeSmartLLM()
        chat_graph = ChatGraph(self.sessions, llm, memory_service=self.memory)
        orchestrator = OrchestratorGraph(
            chat_graph=chat_graph,
            sessions=self.sessions,
            llm=llm,
            memory_service=self.memory,
            executors={"custom_long": lambda _state: {"summary": "一" * 120}},
        )
        # 强制使用 custom_long 执行器覆盖路由输出长文本
        cancel_event = asyncio.Event()
        emitted: list[str] = []

        def emit(event: dict[str, Any]) -> None:
            if event.get("type") == "token":
                emitted.append(event["content"])
                cancel_event.set()

        with patch("app.agents.orchestrator_graph.INTENT_ROUTE", {"agent_status": "custom_long"}):
            with self.assertRaises(asyncio.CancelledError):
                await orchestrator.ainvoke(
                    {
                        "conversation_id": "conv-orch-slice",
                        "message": "现在有哪些 Agent 在工作？",
                        "emit": emit,
                        "stream_tokens": True,
                    },
                    cancel_event=cancel_event,
                )

        self.assertEqual(len(emitted), 1)


class ChatManagementAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _create_user(self, client: TestClient, admin_headers: dict[str, str], username: str, password: str) -> dict[str, str]:
        res = client.post(
            "/api/auth/admin/users",
            headers=admin_headers,
            json={"username": username, "password": password, "role": "user"},
        )
        self.assertIn(res.status_code, (200, 201), res.text)
        return _auth_headers(client, username, password)

    def _post_sse(self, client: TestClient, headers: dict[str, str], payload: dict[str, Any]) -> list[dict[str, Any]]:
        res = client.post(
            "/chat",
            headers={**headers, "Accept": "text/event-stream"},
            json=payload,
        )
        self.assertEqual(res.status_code, 200, res.text)
        events = []
        for frame in res.text.split("\n\n"):
            for line in frame.splitlines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))
        return events

    def _parse_sse_text(self, body_text: str) -> list[dict[str, Any]]:
        events = []
        for frame in body_text.split("\n\n"):
            for line in frame.splitlines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))
        return events

    def test_sse_disconnect_keeps_background_task_running_and_persists_full_turn(self) -> None:
        llm = FakeSlowDisconnectLLM()
        app = create_app(settings=_make_settings(self.tmp_path / "sse_disconnect.db"), llm=llm)
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")

            async def fake_is_disconnected(self_req: Request) -> bool:
                return llm.first_chunk_emitted

            with patch.object(Request, "is_disconnected", new=fake_is_disconnected):
                with client.stream(
                    "POST",
                    "/chat",
                    headers={**admin_headers, "Accept": "text/event-stream"},
                    json={"message": "请帮我分析一下店里的普通运营问题"},
                ) as resp:
                    self.assertEqual(resp.status_code, 200)
                    body_text = "".join(resp.iter_text())
                    self.assertIn("第一段内容", body_text)
                    self.assertNotIn("event: result", body_text)

            meta_events = [e for e in self._parse_sse_text(body_text) if e.get("type") == "meta"]
            self.assertEqual(len(meta_events), 1)
            conv_id = meta_events[0]["conversation_id"]
            self.assertGreater(meta_events[0]["user_message_id"], 0)

            # 用户消息已先行落库，后台任务继续运行直到完成
            for _ in range(60):
                st = client.get(f"/chat/sessions/{conv_id}/status", headers=admin_headers)
                self.assertEqual(st.status_code, 200)
                if not st.json()["running"]:
                    break
                time.sleep(0.03)

            self.assertFalse(client.get(f"/chat/sessions/{conv_id}/status", headers=admin_headers).json()["running"])
            history = client.get(f"/chat/history?conversation_id={conv_id}", headers=admin_headers).json()
            self.assertEqual([m["role"] for m in history], ["user", "assistant"])
            self.assertIn("第一段内容，后续内容", history[1]["content"])

            sessions = client.get("/chat/sessions", headers=admin_headers).json()
            self.assertEqual(len(sessions), 1)
            self.assertFalse(sessions[0]["running"])

    def test_stream_replay_running_status_and_already_completed_done(self) -> None:
        llm = FakeControllableStreamLLM()
        app = create_app(settings=_make_settings(self.tmp_path / "sse_resume.db"), llm=llm)
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")

            async def fake_is_disconnected(self_req: Request) -> bool:
                return llm.first_chunk_emitted.is_set()

            with patch.object(Request, "is_disconnected", new=fake_is_disconnected):
                with client.stream(
                    "POST",
                    "/chat",
                    headers={**admin_headers, "Accept": "text/event-stream"},
                    json={"message": "请帮我分析一下店里的普通运营问题"},
                ) as resp:
                    self.assertEqual(resp.status_code, 200)
                    first_body = "".join(resp.iter_text())

            conv_id = next(e["conversation_id"] for e in self._parse_sse_text(first_body) if e.get("type") == "meta")

            # 断线后会话列表中 running 为 True，且 /status 反映实时状态
            sessions = client.get("/chat/sessions", headers=admin_headers).json()
            self.assertEqual(len(sessions), 1)
            self.assertTrue(sessions[0]["running"])
            status_data = client.get(f"/chat/sessions/{conv_id}/status", headers=admin_headers).json()
            self.assertTrue(status_data["running"])
            self.assertGreaterEqual(status_data["event_count"], 2)

            # 断线续流：先重放已缓冲的 meta + 第一段内容，释放门控后实时收到后续内容与 result/done
            timer = threading.Timer(0.05, llm.release_finish.set)
            timer.start()
            try:
                resumed_res = client.get(
                    f"/chat/sessions/{conv_id}/stream",
                    headers={**admin_headers, "Accept": "text/event-stream"},
                )
            finally:
                timer.cancel()
                llm.release_finish.set()

            self.assertEqual(resumed_res.status_code, 200, resumed_res.text)
            resumed_events = self._parse_sse_text(resumed_res.text)
            tokens = "".join(e.get("content", "") for e in resumed_events if e.get("type") == "token")
            self.assertIn("第一段内容，", tokens)
            self.assertIn("后续完整内容", tokens)
            self.assertTrue(any(e.get("type") == "result" for e in resumed_events))
            self.assertTrue(any(e.get("type") == "done" for e in resumed_events))

            # 已结束会话再次请求 /stream 应返回 already_completed: True
            done_res = client.get(
                f"/chat/sessions/{conv_id}/stream",
                headers={**admin_headers, "Accept": "text/event-stream"},
            )
            self.assertEqual(done_res.status_code, 200)
            done_events = self._parse_sse_text(done_res.text)
            self.assertEqual(len(done_events), 1)
            self.assertEqual(done_events[0]["type"], "done")
            self.assertFalse(done_events[0]["running"])
            self.assertTrue(done_events[0]["already_completed"])

    def test_explicit_stop_persists_partial_content_with_stopped_notice(self) -> None:
        llm = FakeControllableStreamLLM()
        app = create_app(settings=_make_settings(self.tmp_path / "sse_stop.db"), llm=llm)
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")

            async def fake_is_disconnected(self_req: Request) -> bool:
                return llm.first_chunk_emitted.is_set()

            with patch.object(Request, "is_disconnected", new=fake_is_disconnected):
                with client.stream(
                    "POST",
                    "/chat",
                    headers={**admin_headers, "Accept": "text/event-stream"},
                    json={"message": "请帮我分析一下店里的普通运营问题"},
                ) as resp:
                    self.assertEqual(resp.status_code, 200)
                    body_text = "".join(resp.iter_text())

            conv_id = next(e["conversation_id"] for e in self._parse_sse_text(body_text) if e.get("type") == "meta")
            stop_res = client.post(f"/chat/sessions/{conv_id}/stop", headers=admin_headers)
            self.assertEqual(stop_res.status_code, 200, stop_res.text)
            self.assertEqual(
                stop_res.json(),
                {"ok": True, "stopped": True, "conversation_id": conv_id},
            )

            status_data = client.get(f"/chat/sessions/{conv_id}/status", headers=admin_headers).json()
            self.assertFalse(status_data["running"])

            history = client.get(f"/chat/history?conversation_id={conv_id}", headers=admin_headers).json()
            self.assertEqual([m["role"] for m in history], ["user", "assistant"])
            self.assertEqual(history[1]["content"], "第一段内容，\n\n（已手动停止生成）")

    def test_cross_user_isolation_for_stream_status_and_stop(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "stream_iso.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")
            bob_headers = self._create_user(client, admin_headers, "bob", "bob123")

            conv_id = client.post(
                "/chat",
                headers=alice_headers,
                json={"message": "现在有哪些 Agent 在工作？"},
            ).json()["conversation_id"]

            self.assertEqual(
                client.get(f"/chat/sessions/{conv_id}/status", headers=bob_headers).status_code,
                404,
            )
            self.assertEqual(
                client.get(f"/chat/sessions/{conv_id}/stream", headers=bob_headers).status_code,
                404,
            )
            self.assertEqual(
                client.post(f"/chat/sessions/{conv_id}/stop", headers=bob_headers).status_code,
                404,
            )

    def test_rename_and_search_sessions_with_wildcard_escaping(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "search.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")

            c1 = client.post("/chat", headers=alice_headers, json={"message": "现在有哪些 Agent 在工作？"}).json()["conversation_id"]
            c2 = client.post("/chat", headers=alice_headers, json={"message": "MCP 连接状态怎么样？"}).json()["conversation_id"]
            c3 = client.post("/chat", headers=alice_headers, json={"message": "包含独家密保关键词的问题"}).json()["conversation_id"]
            c4 = client.post("/chat", headers=alice_headers, json={"message": "另一条会话"}).json()["conversation_id"]

            # 空白标题与超长标题校验 400
            self.assertEqual(
                client.patch(f"/chat/sessions/{c1}", headers=alice_headers, json={"title": "   "}).status_code,
                400,
            )
            self.assertEqual(
                client.patch(f"/chat/sessions/{c1}", headers=alice_headers, json={"title": ""}).status_code,
                400,
            )
            self.assertEqual(
                client.patch(f"/chat/sessions/{c1}", headers=alice_headers, json={"title": "长" * 121}).status_code,
                400,
            )

            # 正常重命名（含首尾空白 strip）
            r1 = client.patch(f"/chat/sessions/{c1}", headers=alice_headers, json={"title": "  100% 提升方案  "})
            self.assertEqual(r1.status_code, 200, r1.text)
            self.assertEqual(r1.json()["title"], "100% 提升方案")

            client.patch(f"/chat/sessions/{c2}", headers=alice_headers, json={"title": "1000 方案"})
            client.patch(f"/chat/sessions/{c3}", headers=alice_headers, json={"title": "sku_a_01 复盘"})
            client.patch(f"/chat/sessions/{c4}", headers=alice_headers, json={"title": "skuxax01 复盘"})

            # 通配符 % 转义：搜 "100%" 仅命中 "100% 提升方案"
            percent_hits = client.get("/chat/sessions/search", params={"q": "100%"}, headers=alice_headers)
            self.assertEqual(percent_hits.status_code, 200, percent_hits.text)
            self.assertEqual([item["id"] for item in percent_hits.json()], [c1])

            # 兼容 GET /chat/sessions?q=
            compat_hits = client.get("/chat/sessions", params={"q": "100%"}, headers=alice_headers)
            self.assertEqual(compat_hits.status_code, 200)
            self.assertEqual([item["id"] for item in compat_hits.json()], [c1])

            # 通配符 _ 转义：搜 "sku_a" 仅命中 "sku_a_01 复盘"
            underscore_hits = client.get("/chat/sessions/search", params={"q": "sku_a"}, headers=alice_headers)
            self.assertEqual(underscore_hits.status_code, 200)
            self.assertEqual([item["id"] for item in underscore_hits.json()], [c3])

            # 关联消息内容匹配（且去重）
            content_hits = client.get("/chat/sessions/search", params={"q": "独家密保关键词"}, headers=alice_headers)
            self.assertEqual(content_hits.status_code, 200)
            self.assertEqual([item["id"] for item in content_hits.json()], [c3])

    def test_withdraw_single_turn_preserves_other_turns_and_cleans_context(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "withdraw.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")

            # 第 1 轮：普通问答
            turn1 = client.post("/chat", headers=alice_headers, json={"message": "现在有哪些 Agent 在工作？"}).json()
            conv_id = turn1["conversation_id"]

            # 第 2 轮：触发本地工具调用（产生 user + tool + assistant）
            client.post(
                "/chat",
                headers=alice_headers,
                json={"conversation_id": conv_id, "message": "查看我们本地经营数据的整体经营概览"},
            )

            # 第 3 轮：普通问答
            client.post(
                "/chat",
                headers=alice_headers,
                json={"conversation_id": conv_id, "message": "MCP 连接状态怎么样？"},
            )

            history_before = client.get(f"/chat/history?conversation_id={conv_id}", headers=alice_headers).json()
            user_msgs = [m for m in history_before if m["role"] == "user"]
            assistant_msgs = [m for m in history_before if m["role"] == "assistant"]
            self.assertEqual(len(user_msgs), 3)
            self.assertEqual(len(assistant_msgs), 3)

            # 非 user 消息不可撤回 -> 400
            self.assertEqual(
                client.delete(f"/chat/messages/{assistant_msgs[1]['id']}", headers=alice_headers).status_code,
                400,
            )

            # 撤回第 2 轮（应删除第 2 轮的 user、tool、assistant 共 3 条消息，保留第 1、3 轮及其 tool 消息）
            target_user_id = user_msgs[1]["id"]
            next_user_id = user_msgs[2]["id"]
            with app.state.sessions() as db:
                all_tool_rows_before = db.scalars(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == conv_id,
                        ConversationMessage.role == "tool",
                    )
                    .order_by(ConversationMessage.id.asc())
                ).all()
                turn2_tool_rows = [
                    r for r in all_tool_rows_before if target_user_id < r.id < next_user_id
                ]
                self.assertEqual(len(turn2_tool_rows), 1)
                turn2_tool_id = turn2_tool_rows[0].id

            res = client.delete(f"/chat/messages/{target_user_id}", headers=alice_headers)
            self.assertEqual(res.status_code, 200, res.text)
            data = res.json()
            self.assertEqual(data["conversation_id"], conv_id)
            self.assertIn(target_user_id, data["deleted_ids"])
            self.assertIn(turn2_tool_id, data["deleted_ids"])
            self.assertIn(assistant_msgs[1]["id"], data["deleted_ids"])
            self.assertEqual(len(data["deleted_ids"]), 3)

            with app.state.sessions() as db:
                remaining_tool_ids = db.scalars(
                    select(ConversationMessage.id)
                    .where(
                        ConversationMessage.conversation_id == conv_id,
                        ConversationMessage.role == "tool",
                    )
                    .order_by(ConversationMessage.id.asc())
                ).all()
                self.assertNotIn(turn2_tool_id, remaining_tool_ids)
                self.assertEqual(len(remaining_tool_ids), len(all_tool_rows_before) - 1)

            history_after = client.get(f"/chat/history?conversation_id={conv_id}", headers=alice_headers).json()
            remaining_contents = [m["content"] for m in history_after if m["role"] == "user"]
            self.assertEqual(
                remaining_contents,
                ["现在有哪些 Agent 在工作？", "MCP 连接状态怎么样？"],
            )

            # 验证 ConversationContext 中失效引用清理
            clarify_events = self._post_sse(client, alice_headers, {"message": "便携风扇最近销量怎么样？"})
            clarify_conv = clarify_events[-1]["conversation_id"]
            clarify_history = client.get(
                f"/chat/history?conversation_id={clarify_conv}", headers=alice_headers
            ).json()
            self.assertTrue(any(item.get("data_options") for item in clarify_history))
            c_user_id = clarify_history[0]["id"]
            c_assistant_id = clarify_history[1]["id"]

            # 补充模拟 amazon_quote_message_id 与 amazon_followups，验证精确清理与保留
            with app.state.sessions() as db:
                ctx = db.get(ConversationContext, clarify_conv)
                ctx.data = {
                    **ctx.data,
                    "amazon_quote_message_id": c_assistant_id,
                    "amazon_quotes": [{"asin": "B09X123456", "credits": 2}],
                    "amazon_followups": {str(c_assistant_id): {"task": "t1"}, "999999": {"task": "keep"}},
                }
                db.commit()

            del_clarify = client.delete(f"/chat/messages/{c_user_id}", headers=alice_headers)
            self.assertEqual(del_clarify.status_code, 200)
            with app.state.sessions() as db:
                ctx_after = db.get(ConversationContext, clarify_conv)
                self.assertIsNone(ctx_after.data.get("data_choice_message_id"))
                self.assertIsNone(ctx_after.data.get("data_clarification"))
                self.assertIsNone(ctx_after.data.get("amazon_quote_message_id"))
                self.assertEqual(ctx_after.data.get("amazon_quotes"), [])
                self.assertEqual(ctx_after.data.get("amazon_followups"), {"999999": {"task": "keep"}})

    def test_truncate_from_message_inclusive_and_exclusive(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "truncate.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")

            r1 = client.post("/chat", headers=alice_headers, json={"message": "第一轮问题：有哪些 Agent"}).json()
            conv_id = r1["conversation_id"]
            client.post("/chat", headers=alice_headers, json={"conversation_id": conv_id, "message": "第二轮问题：MCP 连接状态怎么样？"})
            client.post("/chat", headers=alice_headers, json={"conversation_id": conv_id, "message": "第三轮问题：现在有哪些 Agent 在工作？"})
            other_conv = client.post("/chat", headers=alice_headers, json={"message": "其他会话"}).json()["conversation_id"]
            other_msg_id = client.get(f"/chat/history?conversation_id={other_conv}", headers=alice_headers).json()[0]["id"]

            # 传入其他会话的 message_id 必须返回 404
            self.assertEqual(
                client.post(
                    f"/chat/sessions/{conv_id}/truncate",
                    headers=alice_headers,
                    json={"message_id": other_msg_id, "inclusive": True},
                ).status_code,
                404,
            )

            history = client.get(f"/chat/history?conversation_id={conv_id}", headers=alice_headers).json()
            self.assertEqual(len(history), 6)

            second_user_id = history[2]["id"]
            with app.state.sessions() as db:
                all_db_ids = db.scalars(
                    select(ConversationMessage.id)
                    .where(ConversationMessage.conversation_id == conv_id)
                    .order_by(ConversationMessage.id.asc())
                ).all()
            expected_excl_deleted = [mid for mid in all_db_ids if mid > second_user_id]
            self.assertGreater(len(expected_excl_deleted), 0)

            # inclusive=False：从第 2 轮 user 消息之后截断（含 tool 消息，保留第 1 轮与第 2 轮 user）
            res_excl = client.post(
                f"/chat/sessions/{conv_id}/truncate",
                headers=alice_headers,
                json={"message_id": second_user_id, "inclusive": False},
            )
            self.assertEqual(res_excl.status_code, 200, res_excl.text)
            self.assertEqual(res_excl.json()["deleted_ids"], expected_excl_deleted)
            history_after_excl = client.get(
                f"/chat/history?conversation_id={conv_id}", headers=alice_headers
            ).json()
            self.assertEqual(
                [m["id"] for m in history_after_excl],
                [history[0]["id"], history[1]["id"], second_user_id],
            )

            # inclusive=True：从第 2 轮 user 消息起截断（仅保留第 1 轮）
            res_incl = client.post(
                f"/chat/sessions/{conv_id}/truncate",
                headers=alice_headers,
                json={"message_id": second_user_id, "inclusive": True},
            )
            self.assertEqual(res_incl.status_code, 200, res_incl.text)
            self.assertEqual(res_incl.json()["deleted_ids"], [second_user_id])

            final_history = client.get(f"/chat/history?conversation_id={conv_id}", headers=alice_headers).json()
            self.assertEqual([m["id"] for m in final_history], [history[0]["id"], history[1]["id"]])

    def test_cross_user_isolation_for_all_management_endpoints(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "isolation.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")
            bob_headers = self._create_user(client, admin_headers, "bob", "bob123")

            alice_res = client.post(
                "/chat",
                headers=alice_headers,
                json={"message": "绝密选品词XYZ 现在有哪些 Agent 在工作？"},
            ).json()
            alice_conv_id = alice_res["conversation_id"]
            alice_msgs = client.get(
                f"/chat/history?conversation_id={alice_conv_id}", headers=alice_headers
            ).json()
            alice_user_msg_id = alice_msgs[0]["id"]
            alice_assistant_msg_id = alice_msgs[1]["id"]

            # 用户 B 搜索不到用户 A 的会话
            self.assertEqual(
                client.get("/chat/sessions/search", params={"q": "绝密选品词XYZ"}, headers=bob_headers).json(),
                [],
            )
            self.assertEqual(
                client.get("/chat/sessions", params={"q": "绝密选品词XYZ"}, headers=bob_headers).json(),
                [],
            )

            # 用户 B 重命名、撤回（含 user 与 assistant 消息）、截断用户 A 的资源均返回 404
            self.assertEqual(
                client.patch(
                    f"/chat/sessions/{alice_conv_id}",
                    headers=bob_headers,
                    json={"title": "越权篡改标题"},
                ).status_code,
                404,
            )
            self.assertEqual(
                client.delete(f"/chat/messages/{alice_user_msg_id}", headers=bob_headers).status_code,
                404,
            )
            self.assertEqual(
                client.delete(f"/chat/messages/{alice_assistant_msg_id}", headers=bob_headers).status_code,
                404,
            )
            self.assertEqual(
                client.post(
                    f"/chat/sessions/{alice_conv_id}/truncate",
                    headers=bob_headers,
                    json={"message_id": alice_user_msg_id, "inclusive": True},
                ).status_code,
                404,
            )

            # 验证用户 A 数据毫发无损
            alice_sessions = client.get("/chat/sessions", headers=alice_headers).json()
            self.assertEqual(len(alice_sessions), 1)
            self.assertNotEqual(alice_sessions[0]["title"], "越权篡改标题")
            alice_msgs_after = client.get(
                f"/chat/history?conversation_id={alice_conv_id}", headers=alice_headers
            ).json()
            self.assertEqual(len(alice_msgs_after), 2)

    def test_export_chat_session_markdown_and_cross_user_isolation(self) -> None:
        app = create_app(settings=_make_settings(self.tmp_path / "export_chat.db"), llm=FakeSmartLLM())
        with TestClient(app) as client:
            admin_headers = _auth_headers(client, "admin", "admin123")
            alice_headers = self._create_user(client, admin_headers, "alice", "alice123")
            bob_headers = self._create_user(client, admin_headers, "bob", "bob123")

            r1 = client.post(
                "/chat",
                headers=alice_headers,
                json={"message": "查看我们本地经营数据的整体经营概览"},
            ).json()
            conv_id = r1["conversation_id"]
            client.patch(
                f"/chat/sessions/{conv_id}",
                headers=alice_headers,
                json={"title": "店铺经营复盘会话"},
            )

            # 未登录 -> 401
            self.assertEqual(client.get(f"/chat/sessions/{conv_id}/export").status_code, 401)
            # 跨用户导出 -> 404
            self.assertEqual(
                client.get(f"/chat/sessions/{conv_id}/export", headers=bob_headers).status_code,
                404,
            )
            # 不存在的会话 -> 404
            self.assertEqual(
                client.get(
                    "/chat/sessions/00000000-0000-0000-0000-000000000000/export",
                    headers=alice_headers,
                ).status_code,
                404,
            )

            res = client.get(f"/chat/sessions/{conv_id}/export", headers=alice_headers)
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("text/markdown", res.headers.get("content-type", ""))
            self.assertIn(
                f'filename="chat_session_{conv_id}.md"',
                res.headers.get("content-disposition", ""),
            )
            md = res.content.decode("utf-8")
            self.assertIn("# 店铺经营复盘会话", md)
            self.assertIn(f"会话 ID：{conv_id}", md)
            self.assertIn("第 1 轮 · 用户提问", md)
            self.assertIn("第 1 轮 · AI 结论", md)
            self.assertIn("工具执行摘要", md)
            self.assertIn("查看我们本地经营数据的整体经营概览", md)


class MemoryTurnSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)
        db_url = URL.create("sqlite+pysqlite", database=str(self.tmp_path / "split.db"))
        self.sessions = build_session_factory(db_url)
        Base.metadata.create_all(self.sessions.kw["bind"])
        self.memory = MemoryService(session_factory=self.sessions)

    def tearDown(self) -> None:
        self.sessions.kw["bind"].dispose()
        self._tmp.cleanup()

    def test_create_user_turn_and_finalize_assistant_turn_stopped_variants(self) -> None:
        conv_id, user_msg_id = self.memory.create_user_turn(
            user_id="alice",
            conversation_id=None,
            prompt="第一条问题",
            title="自定义会话标题",
        )
        self.assertTrue(conv_id)
        self.assertGreater(user_msg_id, 0)

        # 跨用户不可写
        with self.assertRaises(HTTPException) as ctx:
            self.memory.create_user_turn(
                user_id="bob",
                conversation_id=conv_id,
                prompt="越权追加",
            )
        self.assertEqual(ctx.exception.status_code, 404)

        # 停止且有半截内容 -> 追加 \n\n（已手动停止生成）
        self.memory.finalize_assistant_turn(
            user_id="alice",
            conversation_id=conv_id,
            assistant_content="半截结论",
            tool_records=[{"name": "query_sales", "content": "销量 100"}],
            stopped=True,
        )
        msgs = self.memory.list_conversation_messages(conv_id, user_id="alice")
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual(msgs[1]["content"], "半截结论\n\n（已手动停止生成）")

        # 停止且尚未产出任何 token -> 写入 （已手动停止生成）
        conv_empty, _ = self.memory.create_user_turn(
            user_id="alice",
            conversation_id=None,
            prompt="空输出停止",
        )
        self.memory.finalize_assistant_turn(
            user_id="alice",
            conversation_id=conv_empty,
            assistant_content="",
            stopped=True,
        )
        empty_msgs = self.memory.list_conversation_messages(conv_empty, user_id="alice")
        self.assertEqual(empty_msgs[1]["content"], "（已手动停止生成）")

    def test_get_chat_task_manager_lazy_init_without_lifespan(self) -> None:
        class DummyState:
            def __init__(self, sessions, memory) -> None:
                self.sessions = sessions
                self.memory = memory

        class DummyApp:
            def __init__(self, sessions, memory) -> None:
                self.state = DummyState(sessions, memory)

        dummy_app = DummyApp(self.sessions, self.memory)
        m1 = get_chat_task_manager(dummy_app)
        m2 = get_chat_task_manager(dummy_app)
        self.assertIs(m1, m2)
        self.assertEqual(
            m1.get_status("nonexistent"),
            {"conversation_id": "nonexistent", "running": False, "event_count": 0},
        )


if __name__ == "__main__":
    unittest.main()
