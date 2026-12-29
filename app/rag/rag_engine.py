"""RAG 核心编排引擎 —— 融合原版 electric RAGEngine 问答/文件夹/公众号导入与 SQLite 去重持久化。"""
from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select

from app.db.models import KnowledgeChunk, KnowledgeDocument, utc_now
from app.db.session import dialect_insert
from app.rag.config import ALLOWED_EXTENSIONS, CHUNK_OVERLAP, CHUNK_SIZE, RETRIEVE_TOP_K
from app.rag.document_loader import load_chunks
from app.rag.retriever import Retriever, document_scope
from app.rag.text_splitter import split_text

logger = logging.getLogger(__name__)

NO_DOCUMENTS_MESSAGE = "请先上传文档到知识库。"
NO_ENOUGH_INFO_MESSAGE = "知识库中没有找到足够信息。"
MIN_RELEVANCE_SCORE = 0.2

SYSTEM_PROMPT_TEMPLATE = """你是一个专业的电商运营知识库问答助手。
请严格根据下面提供的知识库资料回答用户问题，并在关键结论后附上资料来源标注（如 [资料 1]）。
如果资料中没有足够答案，请直接回答："知识库中没有找到足够信息。"
不要编造，不要使用资料外未经验证的数据。

资料：
{context}

用户问题：
{question}
"""


def scoped_digest(namespace: str, owner_id: str, data: bytes) -> str:
    raw = hashlib.sha256(data).hexdigest()
    return hashlib.sha256(f"{namespace}:{owner_id}:{raw}".encode()).hexdigest()


class RAGEngine:
    """知识库混合 RAG 问答与文档管理引擎。"""

    def __init__(
        self,
        vector_store=None,
        embedding_service=None,
        llm_client=None,
        *,
        session_factory=None,
    ) -> None:
        self.index_error = ""
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.llm_client = llm_client
        self.session_factory = session_factory
        self.retriever = Retriever(vector_store=vector_store, session_factory=session_factory)

    @property
    def mode(self) -> str:
        return "vector" if self.vector_store is not None else "keyword"

    @contextmanager
    def _db_scope(self, db=None):
        if db is not None:
            yield db
            return
        if self.session_factory is None:
            yield None
            return
        with self.session_factory() as session:
            yield session

    def document_count(self, db=None, *, owner_id=None) -> int:
        with self._db_scope(db) as session:
            if session is not None:
                return session.scalar(select(func.count(KnowledgeDocument.id)).where(
                    document_scope(owner_id=owner_id)))
        return int(self.vector_store is not None and self.vector_store.count() > 0)

    def chunk_count(self, db=None, *, owner_id=None) -> int:
        with self._db_scope(db) as session:
            if session is not None:
                return session.scalar(select(func.count(KnowledgeChunk.id)).join(KnowledgeDocument)
                                      .where(document_scope(owner_id=owner_id)))
        return self.vector_store.count() if self.vector_store is not None else 0

    def list_documents(self, db=None, *, namespaces=None, owner_id=None) -> list[dict[str, Any]]:
        with self._db_scope(db) as session:
            if session is None:
                return []
            stmt = (
                select(
                    KnowledgeDocument.id,
                    KnowledgeDocument.name,
                    KnowledgeDocument.created_at,
                    KnowledgeDocument.namespace, KnowledgeDocument.readonly, KnowledgeDocument.index_status,
                    func.count(KnowledgeChunk.id).label("chunk_count"),
                )
                .outerjoin(
                    KnowledgeChunk, KnowledgeChunk.document_id == KnowledgeDocument.id
                )
                .where(document_scope(namespaces, owner_id))
                .group_by(KnowledgeDocument.id)
                .order_by(KnowledgeDocument.id.desc())
            )
            rows = session.execute(stmt).all()
            return [
                {
                    "id": doc_id,
                    "namespace": namespace, "readonly": readonly, "index_status": status,
                    "name": name,
                    "chunk_count": int(chunks or 0),
                    "file_type": Path(name).suffix.lower().lstrip(".") or "doc",
                    "created_at": created_at,
                }
                for doc_id, name, created_at, namespace, readonly, status, chunks in rows
            ]

    def get_document(self, doc_id: int, db=None, *, owner_id: str | None = None) -> dict[str, Any] | None:
        with self._db_scope(db) as session:
            if session is None:
                return None
            row = session.get(KnowledgeDocument, doc_id)
            if row is None:
                return None
            if row.namespace == "user" and owner_id is not None and row.owner_id != owner_id:
                return None
            chunks = session.execute(
                select(KnowledgeChunk.position, KnowledgeChunk.content)
                .where(KnowledgeChunk.document_id == doc_id)
                .order_by(KnowledgeChunk.position.asc())
            ).all()
            return {
                "id": row.id,
                "name": row.name,
                "namespace": row.namespace,
                "readonly": bool(row.readonly),
                "index_status": row.index_status,
                "chunk_count": len(chunks),
                "chunks": [{"position": pos, "content": content} for pos, content in chunks],
            }

    def delete_document(self, doc_id: int, db=None, *, owner_id=None) -> bool:
        with self._db_scope(db) as session:
            if session is None:
                return False
            row = session.get(KnowledgeDocument, doc_id)
            if (row is None or row.readonly or row.namespace != "user"
                    or (owner_id is not None and row.owner_id != owner_id)):
                return False
            doc_name = row.name
            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id)
            )
            session.delete(row)
            session.commit()
        if self.vector_store is not None:
            try:
                self.vector_store.delete_by_document_id(doc_id)
            except Exception:
                logger.warning("从向量库移除文档片段失败: %s", doc_name, exc_info=True)
        return True

    @property
    def model_id(self):
        service = self.embedding_service or getattr(self.vector_store, "embedding_service", None)
        return getattr(service, "model_id", "")[:120]

    def index_document(self, db, row, chunks, *, replace=False):
        row.vector_indexed = False
        row.indexed_at = None
        row.embedding_model = ""
        row.index_status = "keyword_only"
        if self.vector_store is not None:
            try:
                if replace:
                    self.vector_store.delete_by_document_id(row.id)
                self.vector_store.add(chunks, [
                    {"source": row.name, "file_type": row.file_type, "url": row.source_url,
                     "document_id": row.id, "chunk_index": i, "namespace": row.namespace,
                     "owner_id": row.owner_id}
                    for i in range(len(chunks))
                ])
                row.vector_indexed = True
                row.indexed_at = utc_now()
                row.embedding_model = self.model_id
                row.index_status = "indexed"
                self.index_error = ""
            except Exception as exc:
                row.index_status = "failed"
                self.index_error = f"文档向量写入失败（{type(exc).__name__}）"
                logger.warning("文档 %s 保留关键词索引", row.id)
        if db is not None:
            db.commit()

    def _save_user(self, name, data, chunks, file_type, db, owner_id, url=""):
        digest = scoped_digest("user", owner_id, data)
        values = dict(name=name, digest=digest, owner_id=owner_id, namespace="user",
                      file_type=file_type, source_url=url, chunk_count=len(chunks))
        with self._db_scope(db) as session:
            if session is None:
                row = KnowledgeDocument(**values)
            else:
                session.execute(dialect_insert(session, KnowledgeDocument).values(**values)
                                .on_conflict_do_nothing(index_elements=["digest"]))
                row = session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.digest == digest))
                count = session.scalar(select(func.count(KnowledgeChunk.id)).where(
                    KnowledgeChunk.document_id == row.id))
                if count:
                    result = dict(id=row.id, name=row.name, chunks=count, existing=True)
                    session.commit()
                    if self.vector_store is not None and (
                        row.index_status != "indexed" or row.embedding_model != self.model_id
                    ):
                        saved = session.scalars(select(KnowledgeChunk.content).where(
                            KnowledgeChunk.document_id == row.id).order_by(KnowledgeChunk.position))
                        self.index_document(session, row, list(saved))
                    return result
                session.add_all(KnowledgeChunk(document_id=row.id, position=i, content=text)
                                for i, text in enumerate(chunks, 1))
                session.commit()
            self.index_document(session, row, chunks)
            return dict(id=row.id, name=row.name, chunks=len(chunks), existing=False)

    def process_bytes(self, filename: str, data: bytes, *, db=None, owner_id="") -> dict[str, Any]:
        chunks = load_chunks(filename, data, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
        file_type = Path(filename).suffix.lower().lstrip(".") or "txt"
        result = self._save_user(filename, data, chunks, file_type, db, owner_id)
        return {**result, "filename": result["name"]}

    def process_upload(self, file_path: str, filename: str, *, db=None, owner_id="") -> dict[str, Any]:
        return self.process_bytes(filename, Path(file_path).read_bytes(), db=db, owner_id=owner_id)

    def process_text(self, text: str, *, source: str, title: str | None = None,
                     file_type: str = "web", db=None, owner_id="") -> dict[str, Any]:
        cleaned = (text or "").strip()
        chunks = split_text(cleaned, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
        if not chunks:
            raise ValueError("没有可索引的文本内容")
        name = (title or source or "导入文本").strip()[:255]
        result = self._save_user(name, cleaned.encode(), chunks, file_type, db, owner_id, source[:1024])
        return {**result, "source": source}

    def import_folder(self, folder_path: str, *, owner_id="") -> dict[str, Any]:
        """批量递归导入文件夹下的多格式知识文档（MD/TXT/PDF/DOCX/CSV/XLSX）。"""
        folder = Path(folder_path)
        if not folder.is_dir():
            raise ValueError(f"文件夹不存在: {folder_path}")

        imported_files = 0
        skipped_existing = 0
        total_chunks = 0
        for file_path in sorted(folder.rglob("*")):
            if not file_path.is_file():
                continue
            suffix = file_path.suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS:
                continue
            relative_path = file_path.relative_to(folder)
            if any(part.startswith(".") for part in relative_path.parts):
                continue

            try:
                data = file_path.read_bytes()
                res = self.process_bytes(
                    str(relative_path).replace("\\", "/"),
                    data, owner_id=owner_id,
                )
                if res.get("existing"):
                    skipped_existing += 1
                else:
                    imported_files += 1
                    total_chunks += int(res.get("chunks") or 0)
            except Exception:
                logger.exception("文件夹文档导入失败: %s", file_path)

        return {
            "imported_files": imported_files,
            "skipped_existing": skipped_existing,
            "total_chunks": total_chunks,
        }

    def search(self, query: str, top_k: int = RETRIEVE_TOP_K, *, db=None,
               namespaces=None, owner_id=None) -> list[dict[str, Any]]:
        """返回排序后的原始匹配片段列表。"""
        return self.retriever.retrieve(query[:4000], top_k=top_k, db=db,
                                       namespaces=namespaces, owner_id=owner_id)

    def answer_question(self, question: str, *, db=None, owner_id=None) -> dict[str, Any]:
        """检索知识库并调用 LLM 基于真实片段回答问题。"""
        if self.chunk_count(db=db, owner_id=owner_id) == 0:
            return {"answer": NO_DOCUMENTS_MESSAGE, "sources": [], "mode": self.mode}

        sources = self.retriever.retrieve(question, top_k=RETRIEVE_TOP_K, db=db, owner_id=owner_id)
        if not sources or self._is_low_relevance(sources):
            return {
                "answer": NO_ENOUGH_INFO_MESSAGE,
                "sources": self._format_sources(sources),
                "mode": self.mode,
            }

        context = self._build_context(sources)
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(context=context, question=question)

        if self.llm_client is None:
            raise RuntimeError("LLM 客户端未配置")
        response = self.llm_client.generate(
            system_prompt=system_prompt,
            user_prompt=question,
        )

        return {
            "answer": str(response),
            "sources": self._format_sources(sources),
            "mode": self.mode,
        }

    def _is_low_relevance(self, sources: list[dict[str, Any]]) -> bool:
        scores = [float(source.get("score", 0.0)) for source in sources]
        return bool(scores) and max(scores) < MIN_RELEVANCE_SCORE

    def _build_context(self, sources: list[dict[str, Any]]) -> str:
        parts = []
        for index, source in enumerate(sources, start=1):
            parts.append(
                "\n".join(
                    [
                        f"[资料 {index}]",
                        f"来源: {source.get('source') or source.get('name', '')}",
                        f"片段: {int(source.get('chunk_index', 0)) + 1}",
                        str(source.get("content") or source.get("text", "")),
                    ]
                )
            )
        return "\n\n".join(parts)

    def _format_sources(self, sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
        formatted = []
        for source in sources:
            text = str(source.get("content") or source.get("text", ""))
            formatted.append(
                {
                    "ref": str(source.get("ref") or ""),
                    "source": str(source.get("source") or source.get("name", "")),
                    "chunk_index": int(source.get("chunk_index", 0)),
                    "file_type": str(source.get("file_type", "")),
                    "score": round(float(source.get("score", 0.0)), 4),
                    "snippet": text[:220] + ("…" if len(text) > 220 else ""),
                }
            )
        return formatted
