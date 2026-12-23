"""AI 助手后台异步任务管理与断线续流事件总线。"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from langgraph.errors import NodeCancelledError

from app.agents.llm import ModelError
from app.integrations.mcp_client import McpError
from app.memory.service import MARKDOWN, reference
from app.services.chat_trace import clean_event

logger = logging.getLogger(__name__)


@dataclass
class ChatTaskState:
    """单个会话正在执行或最近完成的后台对话任务状态。"""

    conversation_id: str
    user_id: str
    user_message_id: int
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=set)
    task: asyncio.Task[Any] | None = None
    done: bool = False
    stopped: bool = False
    manual_stop: bool = False
    shutting_down: bool = False
    emitted_tokens: bool = False
    token_chunks: list[str] = field(default_factory=list)
    tool_records: list[dict[str, Any]] = field(default_factory=list)


class ChatTaskManager:
    """按 conversation_id 管理后台对话任务、事件缓冲与 SSE 订阅分发。"""

    def __init__(self, *, session_factory: Any = None, memory_service: Any = None) -> None:
        self._session_factory = session_factory
        self._memory = memory_service
        self._tasks: dict[str, ChatTaskState] = {}

    def is_running(self, conversation_id: str) -> bool:
        state = self._tasks.get(conversation_id)
        return bool(state is not None and not state.done)

    def get_status(self, conversation_id: str) -> dict[str, Any]:
        state = self._tasks.get(conversation_id)
        return {
            "conversation_id": conversation_id,
            "running": bool(state is not None and not state.done),
            "event_count": len(state.events) if state is not None else 0,
        }

    def subscribe(
        self, conversation_id: str
    ) -> tuple[
        ChatTaskState | None,
        list[dict[str, Any]],
        asyncio.Queue[dict[str, Any] | None] | None,
    ]:
        """原子获取当前缓冲事件快照；若任务仍在运行则注册新的订阅队列。"""
        state = self._tasks.get(conversation_id)
        if state is None:
            return None, [], None
        snapshot = list(state.events)
        if state.done:
            return state, snapshot, None
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        state.subscribers.add(queue)
        return state, snapshot, queue

    def start_task(
        self,
        *,
        conversation_id: str,
        user_id: str,
        user_message_id: int,
        runner: Callable[[Callable[[dict[str, Any]], None], asyncio.Event], Awaitable[dict[str, Any]]],
        session_factory: Any = None,
        memory_service: Any = None,
    ) -> ChatTaskState:
        """启动独立后台对话任务并写入初始 meta 事件。"""
        if self.is_running(conversation_id):
            raise HTTPException(status_code=409, detail="当前会话正在生成回复，请等待或停止后再试")

        effective_sessions = session_factory or self._session_factory
        effective_memory = memory_service or self._memory
        if effective_sessions is None or effective_memory is None:
            raise RuntimeError("ChatTaskManager requires session_factory and memory_service")

        state = ChatTaskState(
            conversation_id=conversation_id,
            user_id=str(user_id),
            user_message_id=user_message_id,
        )
        self._push_event(
            state,
            {
                "type": "meta",
                "conversation_id": conversation_id,
                "user_message_id": user_message_id,
            },
        )
        self._tasks[conversation_id] = state
        state.task = asyncio.create_task(
            self._run_task(
                state,
                runner,
                session_factory=effective_sessions,
                memory_service=effective_memory,
            )
        )
        return state

    async def stop_task(self, conversation_id: str, *, wait_timeout: float = 2.0) -> bool:
        """显式触发指定会话任务取消，并等待其完成半截内容落库。"""
        state = self._tasks.get(conversation_id)
        if state is None or state.done:
            return False

        state.manual_stop = True
        state.cancel_event.set()

        first_wait = min(wait_timeout, 0.5)
        try:
            await asyncio.wait_for(state.done_event.wait(), timeout=first_wait)
            return True
        except TimeoutError:
            pass

        if state.task is not None and not state.task.done():
            state.task.cancel()
        remaining = max(wait_timeout - first_wait, 0.5)
        with suppress(TimeoutError):
            await asyncio.wait_for(state.done_event.wait(), timeout=remaining)
        return True

    async def shutdown(self) -> None:
        """应用关闭时取消全部仍在运行的后台任务并等待收敛。"""
        running = [
            state
            for state in self._tasks.values()
            if state.task is not None and not state.task.done()
        ]
        for state in running:
            state.shutting_down = True
            state.cancel_event.set()
            if state.task is not None:
                state.task.cancel()
        for state in running:
            if state.task is not None:
                with suppress(asyncio.CancelledError, Exception):
                    await state.task

    def _push_event(self, state: ChatTaskState, event: dict[str, Any]) -> None:
        state.events.append(event)
        for queue in list(state.subscribers):
            queue.put_nowait(event)

    async def _run_task(
        self,
        state: ChatTaskState,
        runner: Callable[[Callable[[dict[str, Any]], None], asyncio.Event], Awaitable[dict[str, Any]]],
        *,
        session_factory: Any,
        memory_service: Any,
    ) -> None:
        trace = []

        def emit(event: dict[str, Any]) -> None:
            if state.cancel_event.is_set() or state.done:
                return
            event_type = event.get("type")
            item = clean_event(event)
            if item is not None:
                trace.append(item)
            if event_type in ("model_start", "model_end"):
                if item is None:
                    return
                event = item
            if event_type == "token" and event.get("content"):
                state.emitted_tokens = True
                state.token_chunks.append(str(event["content"]))
            elif event_type == "tool_end":
                state.tool_records.append(
                    {
                        "name": str(event.get("tool") or "tool"),
                        "content": str(event.get("result") or ""),
                    }
                )
            self._push_event(state, event)

        def save_interruption():
            if not trace:
                return
            try:
                with session_factory() as db:
                    memory_service.finalize_assistant_turn(
                        user_id=state.user_id, conversation_id=state.conversation_id,
                        assistant_content="本轮回答未完成。已保留调用记录，费用与执行结果请先核实，避免重复请求。",
                        trace=trace, db=db,
                    )
            except Exception:
                logger.exception("中断回执保存失败")

        try:
            result = await runner(emit, state.cancel_event)
            if state.cancel_event.is_set():
                raise asyncio.CancelledError("流式会话已取消")

            answer = str(result.get("answer") or "")
            sources = result.get("sources") or []
            tool_records = result.get("tool_results") or []
            context_updates = result.get("context_update")

            with session_factory() as db:
                assistant_msg_id = memory_service.finalize_assistant_turn(
                    user_id=state.user_id,
                    conversation_id=state.conversation_id,
                    assistant_content=answer,
                    tool_records=tool_records,
                    context_updates=context_updates,
                    sources=sources,
                    trace=trace,
                    stopped=False,
                    db=db,
                )

            payload: dict[str, Any] = {
                "conversation_id": state.conversation_id,
                "user_message_id": state.user_message_id,
                "assistant_message_id": assistant_msg_id,
                "trace": trace,
                "answer": answer,
                "rendered": MARKDOWN.render(answer),
                "sources": [reference(source) for source in sources],
            }
            tool_results = [
                source for source in sources if isinstance(source, dict) and source.get("raw")
            ]
            if tool_results:
                payload["tool_results"] = tool_results

            if not state.emitted_tokens and answer:
                self._push_event(state, {"type": "token", "content": answer})
            self._push_event(state, {"type": "result", **payload})
            self._push_event(
                state,
                {
                    "type": "done",
                    "conversation_id": state.conversation_id,
                    "stopped": False,
                },
            )
        except (asyncio.CancelledError, NodeCancelledError):
            if state.shutting_down and not state.manual_stop:
                save_interruption()
                return
            state.cancel_event.set()
            state.stopped = True
            # 手动停止后 runner 的回调已失效，补全尚未结束的本轮请求。
            finished = {e["call_id"] for e in trace if e["type"] == "model_end"}
            for event in list(trace):
                if event["type"] == "model_start" and event["call_id"] not in finished:
                    cancelled = {**event, "type": "model_end", "status": "cancelled"}
                    trace.append(cancelled)
                    self._push_event(state, cancelled)
            partial_text = "".join(state.token_chunks)
            try:
                with session_factory() as db:
                    memory_service.finalize_assistant_turn(
                        user_id=state.user_id,
                        conversation_id=state.conversation_id,
                        assistant_content=partial_text,
                        tool_records=state.tool_records,
                        context_updates=None,
                        sources=None,
                        trace=trace,
                        stopped=True,
                        db=db,
                    )
            except HTTPException:
                pass
            except Exception:
                logger.exception("手动停止生成落库失败")

            stopped_text = (
                f"{partial_text}\n\n（已手动停止生成）"
                if partial_text.strip()
                else "（已手动停止生成）"
            )
            self._push_event(
                state,
                {
                    "type": "stopped",
                    "trace": trace,
                    "conversation_id": state.conversation_id,
                    "content": stopped_text,
                },
            )
            self._push_event(
                state,
                {
                    "type": "done",
                    "conversation_id": state.conversation_id,
                    "stopped": True,
                },
            )
        except (ModelError, McpError) as exc:
            save_interruption()
            self._push_event(state, {"type": "error", "content": str(exc)})
            self._push_event(
                state,
                {
                    "type": "done",
                    "conversation_id": state.conversation_id,
                    "error": True,
                },
            )
        except HTTPException as exc:
            self._push_event(state, {"type": "error", "content": str(exc.detail)})
            self._push_event(
                state,
                {
                    "type": "done",
                    "conversation_id": state.conversation_id,
                    "error": True,
                },
            )
        except Exception:
            logger.exception("Agent 会话后台任务执行失败")
            self._push_event(
                state,
                {"type": "error", "content": "Agent 会话执行失败，请稍后重试。"},
            )
            self._push_event(
                state,
                {
                    "type": "done",
                    "conversation_id": state.conversation_id,
                    "error": True,
                },
            )
        finally:
            state.done = True
            state.done_event.set()
            for queue in list(state.subscribers):
                queue.put_nowait(None)


def get_chat_task_manager(app: Any) -> ChatTaskManager:
    """获取或惰性初始化挂载在 app.state.chat_tasks 的任务管理器。"""
    state = getattr(app, "state", app)
    manager = getattr(state, "chat_tasks", None)
    if manager is None:
        manager = ChatTaskManager(
            session_factory=getattr(state, "sessions", None),
            memory_service=getattr(state, "memory", None),
        )
        state.chat_tasks = manager
    return manager
