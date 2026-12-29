"""Qdrant 向量库管理（原版 electric 逻辑 + 按来源删除与本地嵌入式/远程兼容）。"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.rag.config import QDRANT_COLLECTION, QDRANT_URL
from app.rag.embeddings import CloudEmbeddingService, EmbeddingService

logger = logging.getLogger(__name__)


class VectorStore:
    """封装 Qdrant 的写入、检索、按文档删除与清空操作。"""

    def __init__(self, persist_dir: str, embedding_service: CloudEmbeddingService | EmbeddingService) -> None:
        self.persist_dir = persist_dir
        self.embedding_service = embedding_service
        self.collection_name = QDRANT_COLLECTION
        model = getattr(embedding_service, "model_id", "")
        if model:
            slug = re.sub("[^a-zA-Z0-9_-]", "_", model)[:80]
            tag = hashlib.sha256(model.encode()).hexdigest()[:10]
            self.collection_name += f"_{slug}_{tag}_{embedding_service.dimension()}"
        self.client = self._build_client(persist_dir)
        try:
            self._ensure_collection()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        self.client.close()

    def add(self, chunks: list[str], metadata: list[dict]) -> int:
        if len(chunks) != len(metadata):
            raise ValueError("chunks 和 metadata 长度必须一致")
        for start in range(0, len(chunks), 10):
            batch = chunks[start:start + 10]
            vectors = self.embedding_service.encode(batch)
            points = []
            for i, (chunk, vector) in enumerate(zip(batch, vectors, strict=True), start):
                payload = {"namespace": "user", "owner_id": "", "chunk_index": i,
                           **metadata[i], "content": chunk}
                doc_id = payload.get("document_id") or payload.get("source")
                key = f"aura/rag/{doc_id}/{payload['chunk_index']}"
                points.append(PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, key)),
                                          vector=vector, payload=payload))
            self.client.upsert(collection_name=self.collection_name, points=points, wait=True)
        return len(chunks)

    def search(self, query: str, top_k: int = 5, *, namespaces: list[str] | None = None,
               owner_id: str | None = None) -> list[dict]:
        scopes = ["user"] if namespaces is None else namespaces
        conditions = []
        for namespace in scopes:
            must = [FieldCondition(key="namespace", match=MatchValue(value=namespace))]
            if namespace == "user" and owner_id is not None:
                must.append(FieldCondition(key="owner_id", match=MatchValue(value=owner_id)))
            conditions.append(Filter(must=must))
        if top_k <= 0 or not conditions:
            return []
        scope = Filter(should=conditions)
        if not self.client.count(collection_name=self.collection_name, count_filter=scope).count:
            return []
        service = self.embedding_service
        vector = service.encode_query(query) if hasattr(service, "encode_query") else service.encode([query])[0]
        result = self.client.query_points(
            collection_name=self.collection_name, query=vector, limit=top_k,
            query_filter=scope, with_payload=True,
        )

        rows: list[dict] = []
        for point in result.points:
            payload = point.payload or {}
            source = str(payload.get("source", ""))
            chunk_index = int(payload.get("chunk_index", 0))
            doc_id = payload.get("document_id")
            ref = f"知识{doc_id}-{chunk_index + 1}" if doc_id else f"知识-{chunk_index + 1}"
            content = str(payload.get("content", ""))
            rows.append(
                {
                    "ref": ref,
                    "document_id": doc_id,
                    "namespace": payload.get("namespace", "user"),
                    "owner_id": payload.get("owner_id", ""),
                    "name": source,
                    "source": source,
                    "position": chunk_index + 1,
                    "chunk_index": chunk_index,
                    "text": content,
                    "content": content,
                    "score": float(point.score),
                    "file_type": str(payload.get("file_type", "")),
                }
            )
        return rows

    def has_document(self, document_id: int, chunk_count: int) -> bool:
        result = self.client.count(
            collection_name=self.collection_name, exact=True,
            count_filter=Filter(must=[
                FieldCondition(key="document_id", match=MatchValue(value=document_id))
            ]),
        )
        return result.count == chunk_count

    def delete_by_document_id(self, document_id: int) -> None:
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=FilterSelector(filter=Filter(must=[
                FieldCondition(key="document_id", match=MatchValue(value=document_id))
            ])),
            wait=True,
        )

    def delete_by_source(self, source: str) -> None:
        """按文档来源删除向量库中关联片段。"""
        if not source or not self.client.collection_exists(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[FieldCondition(key="source", match=MatchValue(value=source))]
                )
            ),
            wait=True,
        )

    def count(self) -> int:
        """返回当前 collection 的点数量。"""
        if not self.client.collection_exists(self.collection_name):
            return 0
        result = self.client.count(collection_name=self.collection_name, exact=True)
        return int(result.count)

    def clear(self) -> None:
        """清空向量库中的 points，保留 collection 结构。"""
        if not self.client.collection_exists(self.collection_name):
            self._create_collection()
            return

        self.client.delete(
            collection_name=self.collection_name,
            points_selector=FilterSelector(filter=Filter(must=[])),
            wait=True,
        )
        logger.info("已清空 Qdrant collection: %s", self.collection_name)

    def _build_client(self, persist_dir: str) -> QdrantClient:
        if persist_dir == ":memory:":
            return QdrantClient(":memory:")
        if persist_dir.startswith(("http://", "https://")):
            return QdrantClient(url=persist_dir, timeout=5)
        if QDRANT_URL.strip():
            return QdrantClient(url=QDRANT_URL.strip(), timeout=5)
        Path(persist_dir).mkdir(parents=True, exist_ok=True)
        return QdrantClient(path=persist_dir)

    def _ensure_collection(self) -> None:
        expected_dimension = int(self.embedding_service.dimension())
        if not self.client.collection_exists(self.collection_name):
            self._create_collection()
            return

        actual_dimension = self._get_collection_dimension()
        if actual_dimension != expected_dimension:
            raise ValueError(f"向量维度不匹配，保留原集合 {self.collection_name}")

    def _create_collection(self) -> None:
        logger.info("创建 Qdrant collection: %s", self.collection_name)
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(
                size=int(self.embedding_service.dimension()),
                distance=Distance.COSINE,
            ),
        )

    def _get_collection_dimension(self) -> int:
        collection = self.client.get_collection(self.collection_name)
        vectors = collection.config.params.vectors
        if isinstance(vectors, dict):
            first_vector = next(iter(vectors.values()))
            return int(first_vector.size)
        return int(vectors.size)
