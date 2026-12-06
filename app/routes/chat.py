from __future__ import annotations

import asyncio
import inspect
import json
import logging
from contextlib import suppress
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.errors import NodeCancelledError
from pydantic import BaseModel, ConfigDict, Field

from app.agents.llm import ModelError
from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import ConversationSession, DailyReport, Research, Watch
from app.deps import get_db
from app.integrations.mcp_client import McpError
from app.memory.service import MARKDOWN, reference

router = APIRouter(tags=["AI 助手与文案"])
logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=5000)
    materials: str = Field(default="", max_length=20000)
    conversation_id: UUID | None = None
    report_date: date | None = None
    research_id: int | None = Field(default=None, gt=0)
    watch_id: int | None = Field(default=None, gt=0)
    quote_id: int | None = Field(default=None, gt=0)
    data_choice_id: int | None = Field(default=None, gt=0)


class CopyRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    product: str = Field(min_length=1, max_length=12000)
    keywords: str = Field(min_length=1, max_length=1500)
    platform: Literal["天猫", "京东", "抖音", "小红书", "通用"] = "通用"


class PendingRequest(BaseModel):
    conversation_id: UUID
    message_id: int = Field(gt=0)


class RenameSessionRequest(BaseModel):
    title: str = Field(default="")


class TruncateSessionRequest(BaseModel):
    message_id: int = Field(gt=0)
    inclusive: bool = True


@router.get("/chat/sessions")
def get_chat_sessions(
    request: Request,
    q: str | None = None,
    limit: int = 100,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    safe_limit = min(max(limit, 1), 100)
    memory = request.app.state.memory
    if q is not None and q.strip():
        return memory.search_conversation_sessions(
            current_user.username, q, limit=safe_limit, db=db
        )
    return memory.list_conversation_sessions(
        db, user_id=current_user.username, limit=safe_limit
    )


@router.get("/chat/sessions/search")
def search_chat_sessions(
    request: Request,
    q: str = "",
    limit: int = 30,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    safe_limit = min(max(limit, 1), 100)
    return request.app.state.memory.search_conversation_sessions(
        current_user.username, q, limit=safe_limit, db=db
    )


@router.patch("/chat/sessions/{conversation_id}")
def rename_chat_session(
    conversation_id: UUID,
    body: RenameSessionRequest,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    return request.app.state.memory.rename_conversation_session(
        current_user.username,
        str(conversation_id),
        body.title,
        db=db,
    )


@router.delete("/chat/sessions/{conversation_id}", status_code=204)
def delete_chat_session(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    request.app.state.memory.delete_conversation_session(
        db, str(conversation_id), user_id=current_user.username
    )


@router.post("/chat/sessions/{conversation_id}/truncate")
def truncate_chat_session(
    conversation_id: UUID,
    body: TruncateSessionRequest,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    return request.app.state.memory.truncate_from_message(
        current_user.username,
        str(conversation_id),
        body.message_id,
        inclusive=body.inclusive,
        db=db,
    )


@router.delete("/chat/messages/{message_id}")
def withdraw_chat_turn(
    message_id: int,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    if message_id <= 0:
        raise HTTPException(status_code=400, detail="无效的消息 ID")
    return request.app.state.memory.withdraw_turn(
        current_user.username,
        message_id,
        db=db,
    )


@router.get("/chat/history")
def get_chat_history(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    return request.app.state.memory.list_conversation_messages(
        db, str(conversation_id), user_id=current_user.username
    )


@router.post("/chat/pending")
async def update_pending(
    body: PendingRequest,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    app = request.app.state
    conversation_id = str(body.conversation_id)
    session_row = db.get(ConversationSession, conversation_id)
    if session_row and session_row.user_id not in app.memory._visible_user_ids(
        current_user.username
    ):
        raise HTTPException(404, "会话不存在")
    job = app.memory.pending_job(db, conversation_id, body.message_id)
    db.commit()
    if not job:
        return {"pending": False}
    result = await app.chat.amazon_research.followup(job)
    if "retry_after" in result:
        return {"pending": True, "retry_after": result["retry_after"]}
    app.memory.finish_pending(db, conversation_id, body.message_id, result)
    return {"pending": False}


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    app = request.app.state
    user_id = current_user.username
    conversation_id = str(body.conversation_id or uuid4())
    session_row = db.get(ConversationSession, conversation_id)
    existing = session_row is not None
    if body.conversation_id and not existing:
        raise HTTPException(404, "会话不存在")
    if existing and session_row.user_id not in app.memory._visible_user_ids(user_id):
        raise HTTPException(404, "会话不存在")

    for model, value in (
        (DailyReport, body.report_date),
        (Research, body.research_id),
        (Watch, body.watch_id),
    ):
        if value is not None and db.get(model, value) is None:
            raise HTTPException(404, "选中的日报、研究或商品记录不存在")

    turn_ctx = app.memory.build_turn_context(db, conversation_id, user_id=user_id)
    memory_context = app.memory.build_context(conversation_id, user_id=user_id)
    if body.quote_id is not None and body.quote_id != turn_ctx["active_quote_id"]:
        raise HTTPException(409, "该查询确认已失效，请刷新当前会话后重试。")
    if body.data_choice_id is not None and body.data_choice_id != turn_ctx["active_data_choice"]:
        raise HTTPException(409, "该选项已失效，请刷新当前会话后选择。")
    prior_id = turn_ctx.pop("prior_id")
    db.commit()

    async def execute(
        emit=None,
        *,
        stream_tokens: bool = False,
        cancel_event: asyncio.Event | None = None,
    ):
        result = await app.chat.ainvoke(
            {
                **turn_ctx,
                "user_id": user_id,
                "memory_context": memory_context,
                "conversation_id": conversation_id,
                "message": body.message,
                "materials": body.materials,
                "request_key": f"{conversation_id}:{prior_id}:{body.message}",
                "prior_message_id": prior_id,
                "emit": emit,
                "stream_tokens": stream_tokens,
                "cancel_event": cancel_event,
                "date": body.report_date,
                "research_id": body.research_id,
                "watch_id": body.watch_id,
            }
        )
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError("流式会话已取消")
        with app.sessions() as session:
            app.memory.record_turn(
                session,
                conversation_id,
                existing=existing,
                prior_id=prior_id,
                user_message=body.message,
                materials=body.materials,
                result=result,
                user_id=user_id,
            )
        payload = {
            "conversation_id": conversation_id,
            "answer": result["answer"],
            "rendered": MARKDOWN.render(result["answer"]),
            "sources": [reference(source) for source in result["sources"]],
        }
        tool_results = [source for source in result["sources"] if source.get("raw")]
        if tool_results:
            payload["tool_results"] = tool_results
        return payload

    if "text/event-stream" in request.headers.get("accept", ""):
        cancel_event = asyncio.Event()
        return StreamingResponse(
            _stream_turn(
                execute,
                conversation_id,
                request=request,
                cancel_event=cancel_event,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return await execute()


async def _stream_turn(
    execute,
    conversation_id: str,
    *,
    request: Request | None = None,
    cancel_event: asyncio.Event | None = None,
):
    events: asyncio.Queue[dict] = asyncio.Queue()
    emitted_tokens = False
    effective_cancel = cancel_event or asyncio.Event()

    def emit(event: dict):
        nonlocal emitted_tokens
        if effective_cancel.is_set():
            return
        if event.get("type") == "token" and event.get("content"):
            emitted_tokens = True
        events.put_nowait(event)

    execute_kwargs: dict[str, object] = {"stream_tokens": True}
    if "cancel_event" in inspect.signature(execute).parameters:
        execute_kwargs["cancel_event"] = effective_cancel

    async def run():
        try:
            payload = await execute(emit, **execute_kwargs)
            if effective_cancel.is_set():
                return
            if not emitted_tokens and payload.get("answer"):
                events.put_nowait({"type": "token", "content": payload["answer"]})
            events.put_nowait({"type": "result", **payload})
        except (asyncio.CancelledError, NodeCancelledError):
            effective_cancel.set()
            raise
        except (ModelError, McpError) as exc:
            events.put_nowait({"type": "error", "content": str(exc)})
        except HTTPException as exc:
            events.put_nowait({"type": "error", "content": str(exc.detail)})
        except Exception:
            logger.exception("Agent 会话执行失败")
            events.put_nowait({"type": "error", "content": "Agent 会话执行失败，请稍后重试。"})
        finally:
            if not effective_cancel.is_set():
                events.put_nowait({"type": "done", "conversation_id": conversation_id})

    task = asyncio.create_task(run())
    try:
        while True:
            if effective_cancel.is_set() or (
                request is not None and await request.is_disconnected()
            ):
                effective_cancel.set()
                task.cancel()
                break
            try:
                event = await asyncio.wait_for(events.get(), timeout=0.1)
            except TimeoutError:
                continue
            if effective_cancel.is_set():
                task.cancel()
                break
            yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event["type"] == "done":
                break
    except (asyncio.CancelledError, GeneratorExit):
        effective_cancel.set()
        task.cancel()
        raise
    finally:
        effective_cancel.set()
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task


@router.post("/api/copy")
def generate_copy(
    body: CopyRequest,
    request: Request,
    _: UserInfo = Depends(get_current_user),
):
    result = request.app.state.listing_agent.run(
        {"entities": {"keyword": body.keywords}, "platform": body.platform},
        research_context={"product_context": body.product},
    )
    return result["listing"]
