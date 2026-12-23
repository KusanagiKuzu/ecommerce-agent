"""执行记录随流式、非流式和手动停止的助手消息保存。"""
import asyncio
import unittest
from uuid import uuid4

from app.db.models import Base, ConversationMessage
from app.db.session import build_session_factory
from app.memory.service import MemoryService
from app.services.chat_tasks import ChatTaskManager


class ChatTraceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sessions = build_session_factory("sqlite:///:memory:")
        self.addCleanup(self.sessions.kw["bind"].dispose)
        Base.metadata.create_all(self.sessions.kw["bind"])
        self.memory = MemoryService(session_factory=self.sessions)
        self.manager = ChatTaskManager(session_factory=self.sessions, memory_service=self.memory)
        self.start = dict(type="model_start", model="demo", call_id="abc", stage="分析")

    def launch(self, runner):
        cid, mid = self.memory.create_user_turn(user_id="alice", conversation_id=None, prompt="查询")
        return self.manager.start_task(
            conversation_id=cid, user_id="alice", user_message_id=mid, runner=runner)

    def history(self, cid):
        memory = MemoryService(session_factory=self.sessions)
        user, assistant = memory.list_conversation_messages(cid, user_id="alice")
        self.assertNotIn("trace", user)
        with self.sessions() as db:
            row = db.get(ConversationMessage, assistant["id"])
            self.assertEqual(row.metadata_json["trace"], assistant["trace"])
        return assistant["trace"]

    async def test_stream_and_reopened_history_keep_only_display_fields(self):
        end = dict(self.start, type="model_end", status="success", elapsed_ms=22.5,
                   prompt_tokens=10, completion_tokens=3, total_tokens=13)

        async def run(emit, cancel):
            emit(dict(self.start, prompt="secret"))
            emit(dict(end, reasoning_content="secret"))
            emit(dict(type="tool_start", tool="经营任务", args={"password": "secret"}))
            emit(dict(type="tool_end", tool="经营任务", result="secret"))
            emit(dict(type="token", content="无待办"))
            return {"answer": "无待办"}

        state = self.launch(run)
        await state.task
        trace = next(e["trace"] for e in state.events if e["type"] == "result")
        self.assertEqual(trace, [self.start, end, {"type": "tool_start", "tool": "经营任务"},
                                 {"type": "tool_end", "tool": "经营任务"}])
        self.assertEqual(state.events[1:3], [self.start, end])
        self.assertEqual(trace, self.history(state.conversation_id))

    async def test_interrupted_after_tool_preserves_receipt_only(self):
        from app.agents.llm import ModelError

        async def run(emit, cancel):
            emit(self.start)
            emit(dict(self.start, type="model_end", status="success", total_tokens=31))
            emit(dict(type="tool_end", tool="历史候选", result="secret"))
            raise ModelError("secret")

        state = self.launch(run)
        await state.task
        trace = self.history(state.conversation_id)
        self.assertEqual(trace[1]["total_tokens"], 31)
        self.assertEqual(trace[-1], dict(type="tool_end", tool="历史候选"))
        self.assertTrue(state.events[-1]["error"])
        with self.sessions() as db:
            rows = db.query(ConversationMessage).all()
            self.assertEqual(len(rows), 2)
            self.assertIn("未完成", rows[-1].content)
            self.assertNotIn("secret", str(rows[-1].metadata_json) + rows[-1].content)

    async def test_stop_closes_outstanding_model_request(self):
        started = asyncio.Event()

        async def run(emit, cancel):
            emit(self.start)
            started.set()
            await cancel.wait()
            return {}

        state = self.launch(run)
        await started.wait()
        await self.manager.stop_task(state.conversation_id)
        self.assertEqual(self.history(state.conversation_id),
                         [self.start, dict(self.start, type="model_end", status="cancelled")])

    def test_nonstream_metadata_filters_nested_values_and_unknown_events(self):
        cid = str(uuid4())
        with self.sessions() as db:
            self.memory.record_turn(
                db, cid, existing=False, prior_id=None, user_id="alice", user_message="查询",
                materials="", result={"answer": "完成", "trace": [
                    dict(self.start, messages=["secret"]), {"type": "token", "content": "secret"},
                    dict(self.start, model={"prompt": "secret"}), None,
                ]})
        self.assertEqual(self.history(cid), [self.start])
