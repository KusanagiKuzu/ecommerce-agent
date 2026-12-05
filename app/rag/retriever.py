"""RAG 相似度与混合检索器 —— 融合原版 VectorStore 向量检索与 SQLite 本地词项评分回退。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy import case, select

from app.db.models import KnowledgeChunk, KnowledgeDocument


def query_terms(query: str) -> list[str]:
    units = re.findall(r"[a-z0-9][a-z0-9_-]*|[\u3400-\u9fff]+", query.lower())
    terms: list[str] = []
    for word in units:
        if re.fullmatch(r"[\u3400-\u9fff]+", word) and len(word) > 2:
            terms.extend(word[i : i + 2] for i in range(len(word) - 1))
        else:
            terms.append(word)
    stop = {"请问", "一下", "帮我", "看看", "什么", "怎么", "如何", "我们", "可以", "的", "多少", "哪些"}
    cleaned = [term for term in terms if term not in stop and len(term) >= 2]
    if not cleaned:
        cleaned = [u for u in units if u.strip()]
    return list(dict.fromkeys(cleaned))[:24]


def retrieve_chunks_from_db(db, question: str, limit: int = 6) -> list[dict[str, Any]]:
    """从 SQLite 知识片段表检索并计算归一化相关度得分。"""
    terms = query_terms(question)
    if not terms:
        return []
    content = KnowledgeChunk.content
    name_col = KnowledgeDocument.name
    hit_expr = sum(
        case(
            (content.icontains(term, autoescape=True), 2),
            (name_col.icontains(term, autoescape=True), 1),
            else_=0,
        )
        for term in terms
    )
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument.name, hit_expr.label("raw_score"))
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(hit_expr > 0)
        .order_by(hit_expr.desc(), KnowledgeChunk.id)
        .limit(limit)
    ).all()

    denom = max(len(terms) * 2, 1)
    results: list[dict[str, Any]] = []
    for chunk, doc_name, raw_score in rows:
        normalized = round(min(0.99, 0.25 + 0.74 * (float(raw_score) / denom)), 4)
        ext = Path(doc_name).suffix.lower().lstrip(".") or "doc"
        results.append(
            {
                "ref": f"知识{chunk.document_id}-{chunk.position}",
                "name": doc_name,
                "source": doc_name,
                "position": chunk.position,
                "chunk_index": max(chunk.position - 1, 0),
                "text": chunk.content,
                "content": chunk.content,
                "score": normalized,
                "file_type": ext,
                "document_id": chunk.document_id,
            }
        )
    return results


def retrieve(db, question: str, limit: int = 6) -> list[dict[str, Any]]:
    """供 ChatGraph.gather 与 GET /api/rag/search 调用的统一知识检索函数。"""
    return retrieve_chunks_from_db(db, question, limit=limit)


class Retriever:
    """原版 electric Retriever 混合升级版：优先向量库语义检索，未启动向量库时无缝回退 SQLite 词项检索。"""

    def __init__(self, vector_store=None, session_factory=None) -> None:
        self.vector_store = vector_store
        self.session_factory = session_factory

    def retrieve(self, query: str, top_k: int = 5, *, db=None) -> list[dict[str, Any]]:
        if self.vector_store is not None:
            try:
                if self.vector_store.count() > 0:
                    hits = self.vector_store.search(query, top_k=top_k)
                    if hits:
                        return hits
            except Exception:
                pass

        if db is not None:
            return retrieve_chunks_from_db(db, query, limit=top_k)
        if self.session_factory is not None:
            with self.session_factory() as session:
                return retrieve_chunks_from_db(session, query, limit=top_k)
        return []
