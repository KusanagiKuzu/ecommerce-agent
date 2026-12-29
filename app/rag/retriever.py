"""RAG 相似度与混合检索器 —— 融合原版 VectorStore 向量检索与 SQLite 本地词项评分回退。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select, tuple_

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


def document_scope(namespaces=None, owner_id=None):
    scopes = ("user",) if namespaces is None else namespaces
    namespace = KnowledgeDocument.namespace
    condition = namespace.in_(scopes)
    if owner_id is not None:
        condition &= (namespace != "user") | (KnowledgeDocument.owner_id == owner_id)
    return condition


def retrieve_chunks_from_db(db, question: str, limit: int = 6, *,
                            namespaces: tuple[str, ...] | None = None, owner_id: str | None = None) -> list[dict[str, Any]]:
    """从 SQLite 知识片段表检索并计算归一化相关度得分。"""
    terms = query_terms(question)
    if not terms or limit <= 0:
        return []
    content = KnowledgeChunk.content
    name_col = KnowledgeDocument.name
    # 内置片段的第一行保留完整标题和章节名。
    if db.get_bind().dialect.name == "postgresql":
        heading = func.split_part(content, "\n", 1)
    else:
        heading = func.substr(content, 1, func.instr(content, "\n") - 1)
    hit_expr = sum(
        case((content.icontains(term, autoescape=True), 2), else_=0)
        + case((name_col.icontains(term, autoescape=True), 2), else_=0)
        + case((content.startswith("[") & heading.icontains(term, autoescape=True), 2), else_=0)
        for term in terms
    )
    rows = db.execute(
        select(KnowledgeChunk, name_col, KnowledgeDocument.namespace, hit_expr.label("raw_score"))
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(document_scope(namespaces, owner_id), hit_expr > 0)
        .order_by(hit_expr.desc(), KnowledgeChunk.id)
        .limit(limit)
    ).all()

    denom = max(len(terms) * 2, 1)
    results: list[dict[str, Any]] = []
    for chunk, doc_name, namespace, raw_score in rows:
        normalized = round(min(0.99, 0.25 + 0.74 * (float(raw_score) / denom)), 4)
        ext = Path(doc_name).suffix.lower().lstrip(".") or "doc"
        results.append(
            {
                "namespace": namespace,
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


def retrieve(db, question: str, limit: int = 6, *, owner_id=None) -> list[dict[str, Any]]:
    return retrieve_chunks_from_db(db, question, limit=limit, owner_id=owner_id)


def _fuse(keyword, semantic, top_k):
    hits, scores = {}, {}
    for ranking in (keyword, semantic):
        seen = set()
        for rank, hit in enumerate(ranking, 1):
            key = (hit.get("document_id"), hit["chunk_index"])
            if key in seen:
                continue
            seen.add(key)
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
            hits.setdefault(key, dict(hit))
            # 保留原始相关度用于问答门槛，融合分只用于排序。
            hits[key]["score"] = max(hits[key]["score"], hit["score"])
    return [dict(hits[k], rrf_score=scores[k])
            for k in sorted(scores, key=scores.get, reverse=True)[:top_k]]


class Retriever:
    def __init__(self, vector_store=None, session_factory=None) -> None:
        self.vector_store = vector_store
        self.session_factory = session_factory
        self.last_error = ""

    def retrieve(self, query: str, top_k: int = 5, *, db=None, namespaces=None,
                 owner_id: str | None = None) -> list[dict[str, Any]]:
        scopes = ("user",) if namespaces is None else tuple(namespaces)
        if not scopes or top_k <= 0 or not query.strip():
            return []
        if db is None and self.session_factory:
            with self.session_factory() as session:
                return self.retrieve(query, top_k, db=session, namespaces=scopes, owner_id=owner_id)
        limit = max(6, top_k) if self.vector_store is not None else top_k
        keyword = retrieve_chunks_from_db(
            db, query, limit, namespaces=scopes, owner_id=owner_id
        ) if db is not None else []
        if self.vector_store is None:
            return keyword
        try:
            semantic = self.vector_store.search(
                query, top_k=6, namespaces=list(scopes), owner_id=owner_id
            )
            if db is not None and semantic:
                # 以数据库为准，忽略已删除或被新版替换的向量。
                rows = db.execute(
                    select(KnowledgeChunk, KnowledgeDocument.namespace)
                    .join(KnowledgeDocument)
                    .where(document_scope(scopes, owner_id),
                           tuple_(KnowledgeChunk.document_id, KnowledgeChunk.position).in_(
                               [(h["document_id"], h["chunk_index"] + 1) for h in semantic]
                           ))
                )
                current = {(c.document_id, c.position - 1): (c.content, ns) for c, ns in rows}
                semantic = [h for h in semantic if
                            current.get((h["document_id"], h["chunk_index"])) ==
                            (h.get("content", h.get("text")), h.get("namespace", "user"))]
            self.last_error = ""
            if semantic:
                return _fuse(keyword[:6], semantic, top_k)
        except Exception as exc:
            self.last_error = f"向量检索失败（{type(exc).__name__}）"
        return keyword[:top_k]
