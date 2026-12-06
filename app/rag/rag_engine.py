"""RAG 核心编排引擎 —— 融合原版 electric RAGEngine 问答/文件夹/公众号导入与 SQLite 去重持久化。"""
from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select

from app.db.models import KnowledgeChunk, KnowledgeDocument
from app.db.session import dialect_insert
from app.rag.config import ALLOWED_EXTENSIONS, CHUNK_OVERLAP, CHUNK_SIZE, RETRIEVE_TOP_K
from app.rag.document_loader import extract_text, load_chunks
from app.rag.retriever import Retriever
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

    def document_count(self, db=None) -> int:
        with self._db_scope(db) as session:
            if session is not None:
                return int(session.scalar(select(func.count(KnowledgeDocument.id))) or 0)
        if self.vector_store is not None:
            return int(self.vector_store.count() > 0)
        return 0

    def chunk_count(self, db=None) -> int:
        with self._db_scope(db) as session:
            if session is not None:
                count = int(session.scalar(select(func.count(KnowledgeChunk.id))) or 0)
                if count > 0 or self.vector_store is None:
                    return count
        if self.vector_store is not None:
            return int(self.vector_store.count())
        return 0

    def list_documents(self, db=None) -> list[dict[str, Any]]:
        with self._db_scope(db) as session:
            if session is None:
                return []
            stmt = (
                select(
                    KnowledgeDocument.id,
                    KnowledgeDocument.name,
                    KnowledgeDocument.created_at,
                    func.count(KnowledgeChunk.id).label("chunk_count"),
                )
                .outerjoin(
                    KnowledgeChunk, KnowledgeChunk.document_id == KnowledgeDocument.id
                )
                .group_by(KnowledgeDocument.id)
                .order_by(KnowledgeDocument.id.desc())
            )
            rows = session.execute(stmt).all()
            return [
                {
                    "id": doc_id,
                    "name": name,
                    "chunk_count": int(chunks or 0),
                    "file_type": Path(name).suffix.lower().lstrip(".") or "doc",
                    "created_at": created_at,
                }
                for doc_id, name, created_at, chunks in rows
            ]

    def delete_document(self, doc_id: int, db=None) -> bool:
        with self._db_scope(db) as session:
            if session is None:
                return False
            row = session.get(KnowledgeDocument, doc_id)
            if row is None:
                return False
            doc_name = row.name
            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id)
            )
            session.delete(row)
            session.commit()
        if self.vector_store is not None:
            try:
                self.vector_store.delete_by_source(doc_name)
            except Exception:
                logger.warning("从向量库移除文档片段失败: %s", doc_name, exc_info=True)
        return True

    def process_bytes(self, filename: str, data: bytes, *, db=None) -> dict[str, Any]:
        """解析文档字节流、SHA-256 去重，并同步写入 SQLite 与 Qdrant（若启用）。"""
        digest = hashlib.sha256(data).hexdigest()
        file_type = Path(filename).suffix.lower().lstrip(".") or "txt"

        with self._db_scope(db) as session:
            if session is not None:
                existing = session.scalar(
                    select(KnowledgeDocument).where(KnowledgeDocument.digest == digest)
                )
                if existing is not None:
                    existing_chunks = int(
                        session.scalar(
                            select(func.count(KnowledgeChunk.id)).where(
                                KnowledgeChunk.document_id == existing.id
                            )
                        )
                        or 0
                    )
                    return {
                        "id": existing.id,
                        "name": existing.name,
                        "filename": existing.name,
                        "chunks": existing_chunks,
                        "existing": True,
                    }

            chunks = load_chunks(
                filename,
                data,
                chunk_size=CHUNK_SIZE,
                chunk_overlap=CHUNK_OVERLAP,
            )

            doc_id = None
            doc_name = filename
            already_indexed = False
            if session is not None:
                stmt = (
                    dialect_insert(session, KnowledgeDocument)
                    .values(name=filename, digest=digest)
                    .on_conflict_do_nothing(index_elements=["digest"])
                )
                session.execute(stmt)
                row = session.scalar(
                    select(KnowledgeDocument).where(KnowledgeDocument.digest == digest)
                )
                doc_id = row.id
                doc_name = row.name
                indexed = session.scalar(
                    select(KnowledgeChunk.id)
                    .where(KnowledgeChunk.document_id == row.id)
                    .limit(1)
                )
                already_indexed = indexed is not None
                if not already_indexed:
                    session.add_all(
                        KnowledgeChunk(document_id=row.id, position=pos, content=text)
                        for pos, text in enumerate(chunks, 1)
                    )
                session.commit()

        if self.vector_store is not None and not already_indexed:
            metadata = [
                {
                    "source": doc_name,
                    "chunk_index": index,
                    "file_type": file_type,
                    "document_id": doc_id,
                }
                for index, _ in enumerate(chunks)
            ]
            self.vector_store.add(chunks, metadata)

        return {
            "id": doc_id,
            "name": doc_name,
            "filename": doc_name,
            "chunks": len(chunks),
            "existing": already_indexed,
        }

    def process_upload(self, file_path: str, filename: str, *, db=None) -> dict[str, Any]:
        """按磁盘文件路径解析并索引文档（兼容原版 electric 接口）。"""
        logger.info("开始处理 RAG 上传文件: %s", filename)
        data = Path(file_path).read_bytes()
        result = self.process_bytes(filename, data, db=db)
        logger.info("RAG 上传处理完成: %s，chunks=%s", filename, result.get("chunks"))
        return result

    def process_text(
        self,
        text: str,
        *,
        source: str,
        title: str | None = None,
        file_type: str = "web",
        db=None,
    ) -> dict[str, Any]:
        """将已验证的纯文本/Markdown（如公众号文章）写入混合知识库索引。"""
        cleaned = (text or "").strip()
        chunks = split_text(cleaned, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
        if not chunks:
            raise ValueError("没有可索引的文本内容")

        digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        display_name = (title or source or "导入文本").strip()[:255]
        doc_id = None
        already_indexed = False

        with self._db_scope(db) as session:
            if session is not None:
                existing = session.scalar(
                    select(KnowledgeDocument).where(KnowledgeDocument.digest == digest)
                )
                if existing is not None:
                    cnt = int(
                        session.scalar(
                            select(func.count(KnowledgeChunk.id)).where(
                                KnowledgeChunk.document_id == existing.id
                            )
                        )
                        or len(chunks)
                    )
                    return {
                        "id": existing.id,
                        "name": existing.name,
                        "source": source,
                        "chunks": cnt,
                        "existing": True,
                    }
                stmt = (
                    dialect_insert(session, KnowledgeDocument)
                    .values(name=display_name, digest=digest)
                    .on_conflict_do_nothing(index_elements=["digest"])
                )
                session.execute(stmt)
                row = session.scalar(
                    select(KnowledgeDocument).where(KnowledgeDocument.digest == digest)
                )
                doc_id = row.id
                display_name = row.name
                indexed = session.scalar(
                    select(KnowledgeChunk.id)
                    .where(KnowledgeChunk.document_id == row.id)
                    .limit(1)
                )
                already_indexed = indexed is not None
                if not already_indexed:
                    session.add_all(
                        KnowledgeChunk(document_id=row.id, position=pos, content=chunk)
                        for pos, chunk in enumerate(chunks, 1)
                    )
                session.commit()

        if self.vector_store is not None and not already_indexed:
            metadata = [
                {
                    "source": display_name,
                    "url": source,
                    "chunk_index": index,
                    "file_type": file_type,
                    "document_id": doc_id,
                }
                for index, _ in enumerate(chunks)
            ]
            self.vector_store.add(chunks, metadata)

        return {
            "id": doc_id,
            "name": display_name,
            "source": source,
            "chunks": len(chunks),
            "existing": already_indexed,
        }

    def import_folder(self, folder_path: str) -> dict[str, Any]:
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
                    data,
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

    def search(self, query: str, top_k: int = RETRIEVE_TOP_K, *, db=None) -> list[dict[str, Any]]:
        """返回排序后的原始匹配片段列表。"""
        return self.retriever.retrieve(query[:4000], top_k=top_k, db=db)

    def answer_question(self, question: str, *, db=None) -> dict[str, Any]:
        """检索知识库并调用 LLM 基于真实片段回答问题。"""
        if self.chunk_count(db=db) == 0:
            return {"answer": NO_DOCUMENTS_MESSAGE, "sources": [], "mode": self.mode}

        sources = self.retriever.retrieve(question, top_k=RETRIEVE_TOP_K, db=db)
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
