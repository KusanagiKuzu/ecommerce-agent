from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from markdown_it import MarkdownIt
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    ConversationContext,
    ConversationMessage,
    ConversationSession,
    MemoryItem,
    utc_now,
)
from app.db.session import begin_immediate
from app.memory.short_term import InMemoryShortTermMemory
from app.services.chat_trace import clean_trace
from app.services.chat_evidence import HIDDEN, ReplayAccess, model_history, protected

MARKDOWN = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table").disable("image")
TOOL_MARKUP = re.compile(
    r"<\s*/?\s*(?:(?:[|｜]\s*)+DSML\b|tool_calls\b|function_calls\b)", re.IGNORECASE
)
QUOTE_FOLLOWUP = re.compile(
    r"(?:继续|继续查询|继续执行|下一步|用默认的?|按默认的?|怎么确认(?:费用)?|如何确认(?:费用)?)[。！？?!]?"
)


def _has_tool_markup(content: Any) -> bool:
    return isinstance(content, str) and TOOL_MARKUP.search(content) is not None


def _is_quote_followup(message: str) -> bool:
    return bool(QUOTE_FOLLOWUP.fullmatch(message.strip()))


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _history(conversation_id: str):
    return (
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.id.desc())
    )


def reference(source: dict) -> dict:
    return {"ref": source["ref"], "title": source.get("title") or source.get("name")}


def active_quote_id(workflow: dict, rows: list[ConversationMessage]) -> int | None:
    quote_id = workflow.get("amazon_quote_message_id")
    if not quote_id or not workflow.get("amazon_quotes"):
        return None
    for row in rows:
        if row.id == quote_id:
            return quote_id
        if row.role == "user" and not _is_quote_followup(row.content):
            break
    return None


class MemoryVectorSink:
    """记忆向量化预留接口。"""

    def enqueue(self, memory_item: MemoryItem) -> None:
        return None


class MemoryService:
    """统一管理长期记忆（SQLite 正本）、短期记忆（Redis / 内存）以及会话工作流上下文。"""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session] | None = None,
        short_term=None,
        vector_sink: MemoryVectorSink | None = None,
        user_id: str = "default",
    ) -> None:
        self.session_factory = session_factory
        self.short_term = short_term or InMemoryShortTermMemory()
        self.vector_sink = vector_sink or MemoryVectorSink()
        self.user_id = user_id

    # ── 原 electric 标准接口 ──

    def record_user_message(
        self, conversation_id: str, content: str, *, user_id: str | None = None
    ) -> None:
        uid = user_id or self.user_id
        self._record_message(conversation_id, "user", content, user_id=uid)
        self.short_term.append_recent_message(conversation_id, "user", content)
        self._extract_explicit_memory(content, user_id=uid)

    def record_assistant_message(
        self,
        conversation_id: str,
        content: str,
        *,
        sources: list[dict] | None = None,
        user_id: str | None = None,
    ) -> int | None:
        if not content.strip():
            return None
        msg_id = self._record_message(
            conversation_id,
            "assistant",
            content,
            sources=sources,
            user_id=user_id or self.user_id,
        )
        self.short_term.append_recent_message(conversation_id, "assistant", content)
        return msg_id

    def record_tool_message(
        self,
        conversation_id: str,
        *,
        tool_name: str,
        content: str = "",
        tool_result: dict | None = None,
        user_id: str | None = None,
    ) -> None:
        self._record_message(
            conversation_id,
            "tool",
            content[:3000],
            tool_name=tool_name,
            tool_result=tool_result,
            sources=[{"ref": "工具", "title": tool_name}],
            user_id=user_id or self.user_id,
        )

    def build_context(
        self,
        conversation_id: str,
        *,
        user_id: str | None = None,
        memory_limit: int = 8,
        recent_limit: int = 8,
    ) -> str:
        """构建拼入大模型提示词的可信记忆文本（长期偏好 + 短期最近对话）。"""
        uid = user_id or self.user_id
        sections: list[str] = []
        memories = self._list_long_term_memories(limit=memory_limit, user_id=uid)
        if memories:
            sections.append("【长期记忆】")
            sections.extend(f"- {item.content}" for item in memories)

        if self.session_factory is None:
            recent_messages = self.short_term.get_recent_messages(conversation_id, limit=recent_limit)
        else:
            # 短期缓存只有正文，没有来源与权限信息。
            with self.session_factory() as db:
                rows = db.scalars(
                    _history(conversation_id).where(ConversationMessage.role != "tool").limit(recent_limit)
                ).all()
                recent_messages = model_history(
                    (r for r in reversed(rows) if r.role != "assistant" or not _has_tool_markup(r.content)), 1500
                )

        if recent_messages:
            sections.append("【最近对话】")
            for message in recent_messages:
                role = _role_label(message.get("role", ""))
                content = str(message.get("content", "")).strip()
                if content:
                    sections.append(f"{role}：{content[:1500]}")

        return "\n".join(sections)

    def set_sellersprite_raw(self, conversation_id: str, raw_data: str) -> None:
        self.short_term.set_sellersprite_raw(conversation_id, raw_data)

    def get_sellersprite_raw(self, conversation_id: str) -> str | None:
        return self.short_term.get_sellersprite_raw(conversation_id)

    # ── 融合会话列表、历史消息与工作流状态接口 ──

    def _visible_user_ids(self, user_id: str | None) -> set[str]:
        uid = user_id or self.user_id
        if uid in {"admin", "default"}:
            return {uid, "default"}
        return {uid}

    def list_conversation_sessions(
        self,
        db: Session | None = None,
        *,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        if db is None:
            if self.session_factory is None:
                return []
            with self.session_factory() as session:
                return self.list_conversation_sessions(session, user_id=user_id, limit=limit)

        allowed_users = self._visible_user_ids(user_id)
        rows = db.execute(
            select(
                ConversationSession,
                func.count(ConversationMessage.id).label("message_count"),
            )
            .outerjoin(
                ConversationMessage,
                (ConversationMessage.conversation_id == ConversationSession.id)
                & (ConversationMessage.role != "tool"),
            )
            .where(ConversationSession.user_id.in_(allowed_users))
            .group_by(ConversationSession.id)
            .order_by(ConversationSession.updated_at.desc(), ConversationSession.created_at.desc())
            .limit(limit)
        ).all()

        return [
            {
                "id": chat_session.id,
                "title": chat_session.title or chat_session.id,
                "summary": chat_session.summary or "",
                "message_count": int(message_count or 0),
                "created_at": chat_session.created_at,
                "updated_at": chat_session.updated_at,
            }
            for chat_session, message_count in rows
        ]

    def search_conversation_sessions(
        self,
        user_id: str,
        query: str,
        limit: int = 30,
        *,
        db: Session | None = None,
    ) -> list[dict[str, Any]]:
        """按标题、摘要与非工具消息内容模糊检索当前用户可见会话，严格转义通配符。"""
        if db is None:
            if self.session_factory is None:
                return []
            with self.session_factory() as session:
                return self.search_conversation_sessions(
                    user_id, query, limit=limit, db=session
                )

        q = (query or "").strip()
        if not q:
            return self.list_conversation_sessions(db, user_id=user_id, limit=limit)

        allowed_users = self._visible_user_ids(user_id)
        pattern = f"%{_escape_like(q)}%"
        matches = select(ConversationMessage).join(ConversationSession).where(
            ConversationSession.user_id.in_(allowed_users),
            ConversationMessage.role != "tool", ConversationMessage.content.ilike(pattern, escape="\\"),
        )
        access = ReplayAccess(db, user_id)
        matching_ids = {m.conversation_id for m in db.scalars(matches)
                        if not protected(m) or access.allowed(m)}
        rows = db.execute(
            select(
                ConversationSession,
                func.count(ConversationMessage.id).label("message_count"),
            )
            .outerjoin(
                ConversationMessage,
                (ConversationMessage.conversation_id == ConversationSession.id)
                & (ConversationMessage.role != "tool"),
            )
            .where(
                ConversationSession.user_id.in_(allowed_users),
                or_(
                    ConversationSession.title.ilike(pattern, escape="\\"),
                    ConversationSession.summary.ilike(pattern, escape="\\"),
                    ConversationSession.id.in_(matching_ids),
                ),
            )
            .group_by(ConversationSession.id)
            .order_by(
                ConversationSession.updated_at.desc(),
                ConversationSession.created_at.desc(),
            )
            .limit(limit)
        ).all()

        return [
            {
                "id": chat_session.id,
                "title": chat_session.title or chat_session.id,
                "summary": chat_session.summary or "",
                "message_count": int(message_count or 0),
                "created_at": chat_session.created_at,
                "updated_at": chat_session.updated_at,
            }
            for chat_session, message_count in rows
        ]

    def rename_conversation_session(
        self,
        user_id: str,
        conversation_id: str,
        title: str,
        *,
        db: Session | None = None,
    ) -> dict[str, Any]:
        """校验会话归属与非空标题（1..120），在事务内更新标题与更新时间。"""
        cleaned = title.strip() if isinstance(title, str) else ""
        if not cleaned or len(cleaned) > 120:
            raise HTTPException(
                status_code=400,
                detail="会话标题不能为空且长度不能超过 120 个字符",
            )
        if db is None:
            if self.session_factory is None:
                raise RuntimeError("session_factory is not configured")
            with self.session_factory() as session:
                return self.rename_conversation_session(
                    user_id, conversation_id, cleaned, db=session
                )

        begin_immediate(db)
        try:
            session_row = db.get(ConversationSession, conversation_id)
            if session_row is None or session_row.user_id not in self._visible_user_ids(user_id):
                raise HTTPException(status_code=404, detail="会话不存在")
            now = utc_now()
            session_row.title = cleaned
            session_row.updated_at = now
            db.commit()
            return {
                "id": session_row.id,
                "title": session_row.title,
                "summary": session_row.summary or "",
                "created_at": session_row.created_at,
                "updated_at": session_row.updated_at,
            }
        except Exception:
            db.rollback()
            raise

    def withdraw_turn(
        self,
        user_id: str,
        message_id: int,
        *,
        db: Session | None = None,
    ) -> dict[str, Any]:
        """单轮撤回：删除指定 user 消息及其后至下一条 user 消息前的全部 tool/assistant 消息。"""
        if db is None:
            if self.session_factory is None:
                raise RuntimeError("session_factory is not configured")
            with self.session_factory() as session:
                return self.withdraw_turn(user_id, message_id, db=session)

        begin_immediate(db)
        try:
            target = db.get(ConversationMessage, message_id)
            if target is None:
                raise HTTPException(status_code=404, detail="消息不存在")
            chat_session = db.get(ConversationSession, target.conversation_id)
            if chat_session is None or chat_session.user_id not in self._visible_user_ids(user_id):
                raise HTTPException(status_code=404, detail="会话不存在")
            if target.role != "user":
                raise HTTPException(status_code=400, detail="只能撤回用户发起的对话轮次")

            conversation_id = target.conversation_id
            next_user_id = db.scalar(
                select(ConversationMessage.id)
                .where(
                    ConversationMessage.conversation_id == conversation_id,
                    ConversationMessage.role == "user",
                    ConversationMessage.id > target.id,
                )
                .order_by(ConversationMessage.id.asc())
                .limit(1)
            )
            conditions = [
                ConversationMessage.conversation_id == conversation_id,
                ConversationMessage.id >= target.id,
            ]
            if next_user_id is not None:
                conditions.append(ConversationMessage.id < next_user_id)
            rows_to_delete = db.scalars(
                select(ConversationMessage)
                .where(*conditions)
                .order_by(ConversationMessage.id.asc())
            ).all()
            deleted_ids = [row.id for row in rows_to_delete]
            for row in rows_to_delete:
                db.delete(row)
            if deleted_ids:
                db.flush()
                self._cleanup_context_for_deleted_messages(db, conversation_id, deleted_ids)
                chat_session.updated_at = utc_now()
            db.commit()
        except Exception:
            db.rollback()
            raise

        self.short_term.clear_conversation(conversation_id)
        return {"conversation_id": conversation_id, "deleted_ids": deleted_ids}

    def truncate_from_message(
        self,
        user_id: str,
        conversation_id: str,
        message_id: int,
        inclusive: bool = True,
        *,
        db: Session | None = None,
    ) -> dict[str, Any]:
        """从指定消息起截断会话后续全部消息，并同步清理失效工作流上下文与短期记忆。"""
        if db is None:
            if self.session_factory is None:
                raise RuntimeError("session_factory is not configured")
            with self.session_factory() as session:
                return self.truncate_from_message(
                    user_id, conversation_id, message_id, inclusive=inclusive, db=session
                )

        begin_immediate(db)
        try:
            chat_session = db.get(ConversationSession, conversation_id)
            if chat_session is None or chat_session.user_id not in self._visible_user_ids(user_id):
                raise HTTPException(status_code=404, detail="会话不存在")
            target = db.get(ConversationMessage, message_id)
            if target is None or target.conversation_id != conversation_id:
                raise HTTPException(status_code=404, detail="消息不存在")

            boundary = (
                ConversationMessage.id >= message_id
                if inclusive
                else ConversationMessage.id > message_id
            )
            rows_to_delete = db.scalars(
                select(ConversationMessage)
                .where(
                    ConversationMessage.conversation_id == conversation_id,
                    boundary,
                )
                .order_by(ConversationMessage.id.asc())
            ).all()
            deleted_ids = [row.id for row in rows_to_delete]
            for row in rows_to_delete:
                db.delete(row)
            if deleted_ids:
                db.flush()
                self._cleanup_context_for_deleted_messages(db, conversation_id, deleted_ids)
                chat_session.updated_at = utc_now()
            db.commit()
        except Exception:
            db.rollback()
            raise

        self.short_term.clear_conversation(conversation_id)
        return {"conversation_id": conversation_id, "deleted_ids": deleted_ids}

    def _cleanup_context_for_deleted_messages(
        self, db: Session, conversation_id: str, deleted_ids: list[int]
    ) -> None:
        context = db.get(ConversationContext, conversation_id)
        if context is None or not isinstance(context.data, dict):
            return
        deleted_set = set(deleted_ids)
        deleted_str_set = {str(mid) for mid in deleted_ids}
        data = dict(context.data)
        changed = False

        if data.get("amazon_quote_message_id") in deleted_set:
            data["amazon_quote_message_id"] = None
            if "amazon_quotes" in data:
                data["amazon_quotes"] = []
            changed = True

        if data.get("data_choice_message_id") in deleted_set:
            data["data_choice_message_id"] = None
            if "data_clarification" in data:
                data["data_clarification"] = None
            changed = True

        followups = data.get("amazon_followups")
        if isinstance(followups, dict):
            cleaned_followups = {
                k: v for k, v in followups.items() if str(k) not in deleted_str_set
            }
            if len(cleaned_followups) != len(followups):
                data["amazon_followups"] = cleaned_followups
                changed = True

        if changed:
            context.data = jsonable_encoder(data)

    def list_conversation_messages(
        self,
        db_or_id: Session | str,
        conversation_id: str | None = None,
        *,
        user_id: str | None = None,
        limit: int = 200,
    ) -> list[dict]:
        if isinstance(db_or_id, str):
            conv_id = db_or_id
            if self.session_factory is None:
                return []
            with self.session_factory() as session:
                return self.list_conversation_messages(
                    session, conv_id, user_id=user_id, limit=limit
                )

        db = db_or_id
        assert conversation_id is not None
        chat_session = db.get(ConversationSession, conversation_id)
        if chat_session is not None and user_id is not None:
            if chat_session.user_id not in self._visible_user_ids(user_id):
                raise HTTPException(status_code=404, detail="会话不存在")

        rows = db.scalars(
            _history(conversation_id).where(ConversationMessage.role != "tool").limit(limit)
        ).all()
        context = db.get(ConversationContext, conversation_id)
        workflow = context.data if context else {}
        pending = workflow.get("amazon_followups", {})
        quote_id = active_quote_id(workflow, rows)
        clarification = workflow.get("data_clarification")
        messages = []
        access = ReplayAccess(db, user_id or self.user_id)
        for row in reversed(rows):
            if row.role == "assistant" and _has_tool_markup(row.content):
                messages.append(
                    {
                        "id": row.id,
                        "role": row.role,
                        "content": "这条回复生成异常，请重新发送问题。",
                        "sources": [],
                    }
                )
                continue
            content = access.content(row)
            if content == HIDDEN:
                messages.append({"id": row.id, "role": row.role, "content": HIDDEN,
                                 "rendered": MARKDOWN.render(HIDDEN), "sources": [], "trace": []})
                continue
            row_sources = row.sources or []
            item: dict[str, Any] = {
                "id": row.id,
                "role": row.role,
                "content": content,
                "sources": [reference(source) for source in row_sources if isinstance(source, dict) and "ref" in source],
                "tool_name": row.tool_name,
                "skill": (row.metadata_json or {}).get("skill"),
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            if row.role == "assistant":
                item["rendered"] = MARKDOWN.render(content)
                item["trace"] = clean_trace((row.metadata_json or {}).get("trace"))
                if str(row.id) in pending:
                    item["pending_id"] = row.id
                if row is rows[0] and quote_id:
                    item["confirm_cost"] = True
                    item["quote_id"] = quote_id
                if (
                    row is rows[0]
                    and clarification
                    and row.id == workflow.get("data_choice_message_id")
                ):
                    item["data_choice_id"] = row.id
                    item["data_options"] = clarification["options"]
                    if clarification["stage"] == "platform" and "platforms" not in clarification:
                        item["data_options"] = [*item["data_options"], "更新平台列表"]
            raw = [source for source in row_sources if isinstance(source, dict) and source.get("raw")]
            if raw:
                item["tool_results"] = raw
            messages.append(item)
        return messages

    def build_turn_context(
        self, db: Session, conversation_id: str, *, user_id: str | None = None
    ) -> dict[str, Any]:
        uid = user_id or self.user_id
        rows = db.scalars(
            _history(conversation_id).where(ConversationMessage.role != "tool").limit(12)
        ).all()
        previous = rows[0].id if rows else None
        history = model_history(
            (r for r in reversed(rows) if r.role != "assistant" or not _has_tool_markup(r.content)), 4500
        )
        allowed_users = self._visible_user_ids(uid)
        preferences = list(
            db.scalars(
                select(MemoryItem.content)
                .where(MemoryItem.scope == "user", MemoryItem.entity_id.in_(allowed_users))
                .order_by(MemoryItem.updated_at.desc(), MemoryItem.id.desc())
                .limit(8)
            )
        )
        context = db.get(ConversationContext, conversation_id)
        workflow = context.data if context else {}
        # 只允许紧邻的一条助手回复提供重查范围。历史正文和用户材料均不作凭据。
        prior_sources = (rows[0].sources or []) if rows and rows[0].role == "assistant" else []
        source = prior_sources[0] if len(prior_sources) == 1 and isinstance(prior_sources[0], dict) else {}
        return {
            "prior_finance_scope": source.get("finance_scope"),
            "prior_has_finance": any(protected(r) for r in rows),
            "history": history,
            "preferences": preferences,
            "workflow_context": workflow,
            "prior_id": previous,
            "active_quote_id": active_quote_id(workflow, rows),
            "active_data_choice": previous
            if previous == workflow.get("data_choice_message_id")
            else None,
        }

    def get_mcp_raw(self, db: Session, conversation_id: str) -> list[dict]:
        candidates = db.scalars(
            _history(conversation_id).where(ConversationMessage.role == "assistant").limit(100)
        )
        for row in candidates:
            if not _has_tool_markup(row.content):
                results = [
                    source
                    for source in (row.sources or [])
                    if isinstance(source, dict)
                    and str(source.get("ref", "")).startswith("MCP")
                    and source.get("raw")
                ]
                if results:
                    return results
        cached = self.get_sellersprite_raw(conversation_id)
        if cached:
            return [{"ref": "MCP1", "title": "最近一次 MCP 原始数据", "raw": cached}]
        return []

    def create_user_turn(
        self,
        *,
        user_id: int | str,
        conversation_id: str | None,
        prompt: str,
        title: str | None = None,
        materials: str = "",
        raw_user_message: str | None = None,
        skill: dict | None = None,
        prior_id: int | None = None,
        check_prior: bool = False,
        db: Session | None = None,
    ) -> tuple[str, int]:
        """在独立短事务中校验/创建会话并立即写入用户消息，返回 (conversation_id, user_message_id)。"""
        if db is None:
            if self.session_factory is None:
                raise RuntimeError("session_factory is not configured")
            with self.session_factory() as session:
                return self.create_user_turn(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    prompt=prompt,
                    title=title,
                    materials=materials,
                    raw_user_message=raw_user_message,
                    skill=skill,
                    prior_id=prior_id,
                    check_prior=check_prior,
                    db=session,
                )

        uid = str(user_id or self.user_id)
        conv_id = str(conversation_id or uuid4())
        now = utc_now()
        content = f"{prompt}\n\n附加资料\n{materials}" if materials else prompt

        begin_immediate(db)
        try:
            session_row = db.get(ConversationSession, conv_id)
            if session_row is not None:
                if session_row.user_id not in self._visible_user_ids(uid):
                    raise HTTPException(status_code=404, detail="会话不存在")
                if check_prior:
                    latest = db.scalar(
                        _history(conv_id)
                        .with_only_columns(ConversationMessage.id)
                        .where(ConversationMessage.role != "tool")
                        .limit(1)
                    )
                    if latest != prior_id:
                        raise HTTPException(409, "会话已有新回复，请刷新后再发")
                session_row.updated_at = now
                if session_row.user_id == "default" and uid != "default":
                    session_row.user_id = uid
                if isinstance(title, str) and title.strip() and not session_row.title:
                    session_row.title = title.strip()[:120]
            else:
                resolved_title = (
                    title.strip()[:120]
                    if isinstance(title, str) and title.strip()
                    else _build_title(raw_user_message or prompt)
                )
                db.add(
                    ConversationSession(
                        id=conv_id,
                        user_id=uid,
                        title=resolved_title,
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.flush()

            user_msg = ConversationMessage(
                conversation_id=conv_id,
                role="user",
                metadata_json={"skill": skill} if skill else {},
                content=content,
                sources=[],
                created_at=now,
            )
            db.add(user_msg)
            db.flush()
            self._save_explicit_memory_in_tx(db, raw_user_message or prompt, user_id=uid, now=now)
            db.commit()
        except Exception:
            db.rollback()
            raise

        self.short_term.append_recent_message(conv_id, "user", content)
        return conv_id, int(user_msg.id)

    def finalize_assistant_turn(
        self,
        *,
        user_id: int | str,
        conversation_id: str,
        assistant_content: str,
        tool_records: list[dict] | None = None,
        context_updates: dict | None = None,
        stopped: bool = False,
        sources: list[dict] | None = None,
        trace: list[dict] | None = None,
        db: Session | None = None,
    ) -> int:
        """在独立短事务中落库工具记录、助手回复（含停止标注）与工作流上下文。"""
        if db is None:
            if self.session_factory is None:
                raise RuntimeError("session_factory is not configured")
            with self.session_factory() as session:
                return self.finalize_assistant_turn(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    assistant_content=assistant_content,
                    tool_records=tool_records,
                    context_updates=context_updates,
                    stopped=stopped,
                    sources=sources,
                    trace=trace,
                    db=session,
                )

        uid = str(user_id or self.user_id)
        text = assistant_content or ""
        if stopped:
            if text.strip():
                if not text.endswith("（已手动停止生成）"):
                    text = f"{text}\n\n（已手动停止生成）"
            else:
                text = "（已手动停止生成）"

        now = utc_now()
        begin_immediate(db)
        try:
            session_row = db.get(ConversationSession, conversation_id)
            if session_row is None or session_row.user_id not in self._visible_user_ids(uid):
                raise HTTPException(status_code=404, detail="会话不存在")
            session_row.updated_at = now
            answer = self._persist_tool_and_assistant(
                db,
                conversation_id,
                assistant_content=text,
                tool_records=tool_records,
                trace=trace,
                sources=sources,
                context_updates=context_updates,
                now=now,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        self.short_term.append_recent_message(conversation_id, "assistant", text)
        return int(answer.id)

    def _persist_tool_and_assistant(
        self,
        db: Session,
        conversation_id: str,
        *,
        assistant_content: str,
        tool_records: list[dict] | None,
        sources: list[dict] | None,
        context_updates: dict | None,
        now,
        trace: list[dict] | None = None,
    ) -> ConversationMessage:
        for tool in tool_records or []:
            tool_name = str(tool.get("name") or "tool")
            tool_text = str(tool.get("content") or "")[:3000]
            db.add(
                ConversationMessage(
                    conversation_id=conversation_id,
                    role="tool",
                    content=tool_text,
                    tool_name=tool_name,
                    tool_result={"preview": tool_text},
                    sources=[{"ref": "工具", "title": tool_name}],
                    created_at=now,
                )
            )

        clean_sources = sources or []
        answer = ConversationMessage(
            conversation_id=conversation_id,
            role="assistant",
            content=assistant_content,
            sources=clean_sources,
            metadata_json={"trace": clean_trace(trace)} if trace else {},
            created_at=now,
        )
        db.add(answer)

        for source in clean_sources:
            if isinstance(source, dict) and str(source.get("ref", "")).startswith("MCP") and source.get("raw"):
                self.set_sellersprite_raw(conversation_id, str(source["raw"]))

        updated = context_updates
        if updated:
            context = db.get(ConversationContext, conversation_id)
            if context is None:
                context = ConversationContext(conversation_id=conversation_id, data={})
                db.add(context)
            if "amazon_quotes" in updated or "data_clarification" in updated or "amazon_followup" in updated:
                db.flush()
                updated = dict(updated)
            if "amazon_quotes" in updated:
                updated = {
                    **updated,
                    "amazon_quote_message_id": answer.id if updated["amazon_quotes"] else None,
                }
            if "data_clarification" in updated:
                updated["data_choice_message_id"] = (
                    answer.id if updated["data_clarification"] else None
                )
            followup = updated.pop("amazon_followup", None)
            if followup:
                updated["amazon_followups"] = {
                    **context.data.get("amazon_followups", {}),
                    str(answer.id): followup,
                }
            context.data = jsonable_encoder({**context.data, **updated})

        return answer

    def record_turn(
        self,
        db: Session,
        conversation_id: str,
        *,
        existing: bool,
        prior_id: int | None,
        user_message: str,
        materials: str,
        result: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        uid = user_id or self.user_id
        now = utc_now()
        begin_immediate(db)
        if existing:
            session_row = db.get(ConversationSession, conversation_id)
            if session_row is None:
                raise HTTPException(404, "该会话已删除")
            latest = db.scalar(
                _history(conversation_id)
                .with_only_columns(ConversationMessage.id)
                .where(ConversationMessage.role != "tool")
                .limit(1)
            )
            if latest != prior_id:
                raise HTTPException(409, "会话已有新回复，请刷新后再发")
            session_row.updated_at = now
            if session_row.user_id == "default" and uid != "default":
                session_row.user_id = uid
        else:
            db.add(
                ConversationSession(
                    id=conversation_id,
                    user_id=uid,
                    title=_build_title(user_message),
                    created_at=now,
                    updated_at=now,
                )
            )
            db.flush()

        content = f"{user_message}\n\n附加资料\n{materials}" if materials else user_message
        db.add(
            ConversationMessage(
                conversation_id=conversation_id,
                role="user",
                content=content,
                metadata_json={"skill": result["skill"]} if result.get("skill") else {},
                sources=[],
                created_at=now,
            )
        )
        self.short_term.append_recent_message(conversation_id, "user", content)

        self._persist_tool_and_assistant(
            db,
            conversation_id,
            assistant_content=result["answer"],
            trace=result.get("trace"),
            tool_records=result.get("tool_results"),
            sources=result.get("sources"),
            context_updates=result.get("context_update"),
            now=now,
        )
        self.short_term.append_recent_message(conversation_id, "assistant", result["answer"])

        self._save_explicit_memory_in_tx(db, user_message, user_id=uid, now=now)
        db.commit()

    def delete_conversation_session(
        self, db: Session, conversation_id: str, *, user_id: str | None = None
    ) -> None:
        """校验会话归属并在事务内删除会话，成功后清理短期缓存。"""
        begin_immediate(db)
        try:
            session_row = db.get(ConversationSession, conversation_id)
            if session_row is None or (
                user_id is not None and session_row.user_id not in self._visible_user_ids(user_id)
            ):
                raise HTTPException(status_code=404, detail="会话不存在")
            db.delete(session_row)
            db.commit()
        except Exception:
            db.rollback()
            raise
        self.short_term.clear_conversation(conversation_id)

    def pending_job(self, db: Session, conversation_id: str, message_id: int):
        context = db.get(ConversationContext, conversation_id)
        return context.data.get("amazon_followups", {}).get(str(message_id)) if context else None

    def finish_pending(
        self, db: Session, conversation_id: str, message_id: int, result: dict
    ) -> None:
        begin_immediate(db)
        context = db.get(ConversationContext, conversation_id)
        pending = dict(context.data.get("amazon_followups", {})) if context else {}
        if pending.pop(str(message_id), None) is not None:
            row = db.get(ConversationMessage, message_id)
            if row is not None:
                row.content = result["summary"]
                row.sources = result.get("sources", [])
            context.data = {**context.data, "amazon_followups": pending}
        db.commit()

    # ── 内部持久化辅助 ──

    def _record_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        tool_name: str | None = None,
        tool_result: dict | None = None,
        sources: list[dict] | None = None,
        user_id: str = "default",
    ) -> int | None:
        if self.session_factory is None:
            return None
        now = utc_now()
        with self.session_factory() as session:
            chat_session = session.get(ConversationSession, conversation_id)
            if chat_session is None:
                chat_session = ConversationSession(
                    id=conversation_id,
                    user_id=user_id,
                    title=_build_title(content),
                    created_at=now,
                    updated_at=now,
                )
                session.add(chat_session)
                session.flush()
            else:
                chat_session.updated_at = now
                if not chat_session.title:
                    chat_session.title = _build_title(content)

            message = ConversationMessage(
                conversation_id=conversation_id,
                role=role,
                content=content,
                sources=sources or [],
                tool_name=tool_name,
                tool_result=tool_result,
                created_at=now,
            )
            session.add(message)
            session.commit()
            session.refresh(message)
            return message.id

    def _extract_explicit_memory(self, content: str, *, user_id: str = "default") -> None:
        if self.session_factory is None:
            return
        now = utc_now()
        with self.session_factory() as session:
            saved = self._save_explicit_memory_in_tx(session, content, user_id=user_id, now=now)
            session.commit()
            if saved is not None:
                session.refresh(saved)
                self.vector_sink.enqueue(saved)

    def _save_explicit_memory_in_tx(
        self, db: Session, content: str, *, user_id: str, now
    ) -> MemoryItem | None:
        memory_text = _extract_memory_text(content)
        if not memory_text:
            return None
        existing = db.scalar(
            select(MemoryItem).where(
                MemoryItem.scope == "user",
                MemoryItem.entity_type == "user",
                MemoryItem.entity_id == user_id,
                MemoryItem.content == memory_text,
            )
        )
        if existing is not None:
            existing.updated_at = now
            return existing

        memory_item = MemoryItem(
            scope="user",
            entity_type="user",
            entity_id=user_id,
            memory_type="preference",
            content=memory_text,
            source="user_explicit",
            confidence=1.0,
            vector_status="pending",
            created_at=now,
            updated_at=now,
        )
        db.add(memory_item)
        return memory_item

    def _list_long_term_memories(
        self, *, limit: int, user_id: str | None = None
    ) -> list[MemoryItem]:
        if self.session_factory is None:
            return []
        allowed_users = self._visible_user_ids(user_id)
        with self.session_factory() as session:
            return list(
                session.scalars(
                    select(MemoryItem)
                    .where(MemoryItem.scope == "user", MemoryItem.entity_id.in_(allowed_users))
                    .order_by(MemoryItem.updated_at.desc(), MemoryItem.id.desc())
                    .limit(limit)
                ).all()
            )


def _extract_memory_text(content: str) -> str:
    text = content.strip()
    patterns = [
        r"^(?:请(?:你)?\s*)?记住\s*[:：]?\s*(.+)",
        r"^(?:请(?:你)?\s*)?以后默认\s*[:：]?\s*(.+)",
        r"^(?:请(?:你)?\s*)?我的偏好\s*[:：]?\s*(.+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1).strip()[:1000]
    return ""


def _build_title(content: str) -> str:
    title = " ".join(content.strip().split())
    return title[:80]


def _role_label(role: str) -> str:
    if role == "user":
        return "用户"
    if role == "assistant":
        return "助手"
    if role == "tool":
        return "工具"
    return role or "消息"
