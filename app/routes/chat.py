from __future__ import annotations

from app.services.tool_policy import Approval, permission_turn

import asyncio
import json
import logging
from datetime import UTC, date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.agents.llm import trace_emit
from app.services.chat_trace import clean_event
from app.auth.schemas import UserInfo
from app.db.models import (
    ConversationMessage,
    ConversationSession,
    CopyDraft,
    DailyReport,
    Research,
    Watch,
    utc_now,
)
from app.deps import get_db
from app.services.chat_evidence import HIDDEN, ReplayAccess
from app.memory.service import MARKDOWN, _has_tool_markup, reference
from app.services.chat_tasks import ChatTaskManager, get_chat_task_manager
from app.skills.registry import Registry
from app.skills.runtime import resolve, summary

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
    skill_mode: Literal["off", "auto", "manual"] = "off"
    skill_id: str | None = Field(default=None, max_length=80)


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


def _require_visible_session(
    db, memory, conversation_id: str, user_id: str
) -> ConversationSession:
    session_row = db.get(ConversationSession, conversation_id)
    if session_row is None or session_row.user_id not in memory._visible_user_ids(user_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    return session_row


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
        items = memory.search_conversation_sessions(
            current_user.username, q, limit=safe_limit, db=db
        )
    else:
        items = memory.list_conversation_sessions(
            db, user_id=current_user.username, limit=safe_limit
        )
    chat_tasks = get_chat_task_manager(request.app)
    for item in items:
        item["running"] = chat_tasks.is_running(item["id"])
    return items


@router.get("/chat/sessions/search")
def search_chat_sessions(
    request: Request,
    q: str = "",
    limit: int = 30,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    safe_limit = min(max(limit, 1), 100)
    items = request.app.state.memory.search_conversation_sessions(
        current_user.username, q, limit=safe_limit, db=db
    )
    chat_tasks = get_chat_task_manager(request.app)
    for item in items:
        item["running"] = chat_tasks.is_running(item["id"])
    return items


@router.get("/chat/sessions/{conversation_id}/status")
def get_chat_session_status(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """查询指定会话是否仍有后台生成任务在运行及已缓冲事件数。"""
    conv_id = str(conversation_id)
    _require_visible_session(db, request.app.state.memory, conv_id, current_user.username)
    status = get_chat_task_manager(request.app).get_status(conv_id)
    status["pending_approval_id"] = db.scalar(select(Approval.id).where(
        Approval.owner == current_user.username, Approval.conversation == conv_id,
        Approval.status == "pending", Approval.expires > utc_now()).limit(1))
    return status


@router.get("/chat/sessions/{conversation_id}/stream")
async def stream_chat_session(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """断线续流：重放已缓冲的后台生成事件并继续实时推送后续 SSE 事件。"""
    conv_id = str(conversation_id)
    _require_visible_session(db, request.app.state.memory, conv_id, current_user.username)
    db.commit()
    chat_tasks = get_chat_task_manager(request.app)
    return StreamingResponse(
        _stream_task_events(
            chat_tasks,
            conv_id,
            request=request,
            replay_if_done=False,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chat/sessions/{conversation_id}/stop")
async def stop_chat_session(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """显式停止当前会话后台生成任务并持久化半截回复。"""
    conv_id = str(conversation_id)
    _require_visible_session(db, request.app.state.memory, conv_id, current_user.username)
    db.commit()
    chat_tasks = get_chat_task_manager(request.app)
    stopped = await chat_tasks.stop_task(conv_id)
    return {"ok": True, "stopped": stopped, "conversation_id": conv_id}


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


def _format_export_time(dt) -> str:
    if dt is None:
        return "—"
    return dt.isoformat(sep=" ", timespec="seconds")


@router.get("/chat/sessions/{conversation_id}/export")
def export_chat_session_markdown(
    conversation_id: UUID,
    request: Request,
    current_user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """导出指定会话的结构化 Markdown（含会话标题、时间、问答轮次与工具执行摘要）。"""
    conv_id = str(conversation_id)
    session_row = db.get(ConversationSession, conv_id)
    if session_row is None or session_row.user_id not in request.app.state.memory._visible_user_ids(
        current_user.username
    ):
        raise HTTPException(status_code=404, detail="会话不存在")

    rows = db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conv_id)
        .order_by(ConversationMessage.id.asc())
    ).all()

    title = (session_row.title or "").strip() or conv_id
    lines: list[str] = [
        f"# {title}",
        "",
        f"- 会话 ID：{conv_id}",
        f"- 创建时间：{_format_export_time(session_row.created_at)}",
        f"- 更新时间：{_format_export_time(session_row.updated_at)}",
        "",
    ]

    access = ReplayAccess(db, current_user.username)
    turn_index = 0
    pending_tools: list[ConversationMessage] = []
    for row in rows:
        if row.role == "tool":
            pending_tools.append(row)
            continue
        if row.role == "user":
            turn_index += 1
            pending_tools = []
            lines.extend(
                [
                    f"## 第 {turn_index} 轮 · 用户提问（{_format_export_time(row.created_at)}）",
                    "",
                    row.content or "",
                    "",
                ]
            )
            continue
        if row.role == "assistant":
            if turn_index == 0:
                turn_index = 1
            visible = access.content(row)
            if visible == HIDDEN:
                pending_tools = []
            elif pending_tools or row.sources:
                lines.extend(["### 工具执行摘要", ""])
                seen_tools: set[str] = set()
                for tool_msg in pending_tools:
                    t_name = tool_msg.tool_name or "tool"
                    seen_tools.add(t_name)
                    preview = (tool_msg.content or "").replace("\n", " ").strip()[:160]
                    lines.append(
                        f"- 工具 `{t_name}`：{preview}" if preview else f"- 工具 `{t_name}`：已执行"
                    )
                for src in row.sources or []:
                    if isinstance(src, dict):
                        label = str(src.get("title") or src.get("name") or src.get("ref") or "").strip()
                        if label and label not in seen_tools:
                            lines.append(f"- 来源参考：{label}")
                lines.append("")
                pending_tools = []

            content = (
                "这条回复生成异常，请重新发送问题。"
                if _has_tool_markup(row.content)
                else (visible or "")
            )
            lines.extend(
                [
                    f"## 第 {turn_index} 轮 · AI 结论（{_format_export_time(row.created_at)}）",
                    "",
                    content,
                    "",
                ]
            )

    if turn_index == 0:
        lines.extend(["暂无对话记录。", ""])

    md_text = "\n".join(lines)
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="chat_session_{conv_id}.md"',
        },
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
    with permission_turn(app.sessions, current_user.username, conversation_id):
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
    skill = resolve(Registry(db, user_id), body.skill_mode, body.skill_id, body.message, turn_ctx)
    selected = summary(skill)
    db.commit()

    def build_invoke_context(
        target_conversation_id: str,
        emit=None,
        *,
        stream_tokens: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> dict:
        return {
            **turn_ctx,
            "live_demo": getattr(app, "live_demo", False),
            "skill": skill,
            "user_id": user_id,
            "memory_context": memory_context,
            "conversation_id": target_conversation_id,
            "message": body.message,
            "materials": body.materials,
            "request_key": f"{target_conversation_id}:{prior_id}:{body.message}",
            "prior_message_id": prior_id,
            "emit": emit,
            "stream_tokens": stream_tokens,
            "cancel_event": cancel_event,
            "date": body.report_date,
            "research_id": body.research_id,
            "watch_id": body.watch_id,
        }

    async def invoke(emit, *, stream=False, cancel_event=None):
        # 同步请求在工作线程执行。只允许事件循环线程更新会话的 SSE 队列。
        loop = asyncio.get_running_loop()

        def publish(event):
            try:
                if asyncio.get_running_loop() is loop:
                    emit(event)
                    return
            except RuntimeError:
                pass
            if not loop.is_closed():
                loop.call_soon_threadsafe(emit, event)

        token = trace_emit.set(publish)
        try:
            with permission_turn(app.sessions, user_id, conversation_id, emit if stream else None):
                return await app.chat.ainvoke(build_invoke_context(
                    conversation_id, emit=emit, stream_tokens=stream, cancel_event=cancel_event,
                ))
        finally:
            trace_emit.reset(token)

    if "text/event-stream" in request.headers.get("accept", ""):
        chat_tasks = get_chat_task_manager(request.app)
        if chat_tasks.is_running(conversation_id):
            raise HTTPException(409, "当前会话正在生成回复，请等待或停止后再试")
        conversation_id, user_message_id = app.memory.create_user_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            prompt=body.message,
            materials=body.materials,
            raw_user_message=body.message,
            skill=selected,
            prior_id=prior_id,
            check_prior=existing,
            db=db,
        )

        async def runner(emit, cancel_event: asyncio.Event):
            if selected:
                emit({"type": "skill", "skill": selected})
            return await invoke(emit, stream=True, cancel_event=cancel_event)

        chat_tasks.start_task(
            conversation_id=conversation_id,
            user_id=user_id,
            user_message_id=user_message_id,
            runner=runner,
            session_factory=app.sessions,
            memory_service=app.memory,
        )
        return StreamingResponse(
            _stream_task_events(
                chat_tasks,
                conversation_id,
                request=request,
                replay_if_done=True,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    trace = []

    def collect(event):
        if entry := clean_event(event):
            trace.append(entry)

    result = await invoke(collect)
    if trace:
        result["trace"] = trace
    if selected:
        result["skill"] = selected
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
        "trace": trace,
        "rendered": MARKDOWN.render(result["answer"]),
        "skill": selected,
        "sources": [reference(source) for source in result["sources"]],
    }
    tool_results = [source for source in result["sources"] if source.get("raw")]
    if tool_results:
        payload["tool_results"] = tool_results
    return payload


async def _stream_task_events(
    chat_tasks: ChatTaskManager,
    conversation_id: str,
    *,
    request: Request | None = None,
    replay_if_done: bool = True,
):
    state, snapshot, queue = chat_tasks.subscribe(conversation_id)
    if state is None or (state.done and not replay_if_done):
        done_payload = {
            "type": "done",
            "conversation_id": conversation_id,
            "running": False,
            "already_completed": True,
        }
        yield f"event: done\ndata: {json.dumps(done_payload, ensure_ascii=False)}\n\n"
        return

    try:
        for event in snapshot:
            if request is not None and await request.is_disconnected():
                return
            yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event.get("type") == "done":
                return

        if queue is None:
            return

        while True:
            if request is not None and await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.1)
            except TimeoutError:
                if state.done and queue.empty():
                    break
                continue
            if event is None:
                break
            yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event.get("type") == "done":
                break
    finally:
        if queue is not None:
            state.subscribers.discard(queue)


def _as_utc(dt):
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _serialize_copy_draft(row: CopyDraft) -> dict:
    return {
        "id": row.id,
        "platform": row.platform,
        "keywords": row.keywords,
        "product": row.product,
        "title": row.title,
        "bullets": row.bullets or [],
        "description": row.description,
        "search_terms": row.search_terms,
        "quality_score": row.quality_score or {},
        "keyword_coverage": row.keyword_coverage or {},
        "created_at": _as_utc(row.created_at),
    }


@router.post("/api/copy")
def generate_copy(
    body: CopyRequest,
    request: Request,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    result = request.app.state.listing_agent.run(
        {"entities": {"keyword": body.keywords}, "platform": body.platform},
        research_context={"product_context": body.product},
    )
    listing = result.get("listing") or {}
    bullets = listing.get("bullets") or listing.get("bullet_points") or []
    if not isinstance(bullets, list):
        bullets = [str(bullets)] if bullets else []
    draft = CopyDraft(
        user_id=user.username,
        platform=body.platform,
        keywords=body.keywords,
        product=body.product,
        title=str(listing.get("title") or ""),
        bullets=[str(b) for b in bullets],
        description=str(listing.get("description") or ""),
        search_terms=str(listing.get("search_terms") or ""),
        quality_score=listing.get("quality_score") if isinstance(listing.get("quality_score"), dict) else {},
        keyword_coverage=listing.get("keyword_coverage") if isinstance(listing.get("keyword_coverage"), dict) else {},
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return {**listing, **_serialize_copy_draft(draft)}


@router.get("/api/copy/history")
def list_copy_history(
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    stmt = select(CopyDraft)
    if user.role != "admin":
        stmt = stmt.where(CopyDraft.user_id.in_({user.username, "default"}))
    rows = db.scalars(stmt.order_by(CopyDraft.id.desc()).limit(50)).all()
    return [_serialize_copy_draft(r) for r in rows]


@router.delete("/api/copy/history/{draft_id}", status_code=204)
def delete_copy_history(
    draft_id: int,
    user: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = db.get(CopyDraft, draft_id)
    if not row or (user.role != "admin" and row.user_id not in {user.username, "default"}):
        raise HTTPException(404, "文案历史记录不存在")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
