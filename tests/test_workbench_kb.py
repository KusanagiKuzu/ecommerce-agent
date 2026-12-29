from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import Base, KnowledgeDocument
from app.db.session import build_session_factory, ensure_database_schema
from app.env import Settings
from app.main import create_app
from app.rag.embeddings import CloudEmbeddingService
from app.rag.rag_engine import RAGEngine
from app.rag.text_splitter import split_markdown_by_headings
from app.rag.vector_store import VectorStore
from app.services.workbench_kb import (
    retrieve_workbench_knowledge,
    route_knowledge_namespaces,
    sync_builtin_knowledge,
)


class _DeterministicEmbedding:
    model_id = "test:deterministic-v1"

    def __init__(self, dim: int = 8) -> None:
        self._dim = dim
        self.calls: list[list[str]] = []
        self.query_calls: list[str] = []
        self.fail_queries = False
        self.last_error = ""

    def dimension(self) -> int:
        return self._dim

    def _vec(self, text: str) -> list[float]:
        # Deterministic semantic buckets for test isolation and RRF checks.
        vec = [0.05] * self._dim
        buckets = [
            ("抖音", "评论", "买家评价", "吐槽"),
            ("搜索量", "热度", "口径", "替代"),
            ("积分", "缓存", "二十四", "七十二"),
            ("价格带", "引流款", "客单价", "毛利"),
            ("转化率", "差评", "尺码", "主图"),
            ("甲公司", "红线", "私有规则"),
            ("乙公司", "蓝海", "内部手册"),
            ("模块", "依赖", "前置", "全店"),
        ]
        for idx, keywords in enumerate(buckets):
            if any(k in text for k in keywords):
                vec[idx] = 1.0
        norm = sum(x * x for x in vec) ** 0.5
        return [x / norm for x in vec]

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vec(t) for t in texts]

    def encode_query(self, query: str) -> list[float]:
        self.query_calls.append(query)
        if self.fail_queries:
            self.last_error = "向量请求失败（TimeoutException）"
            raise httpx.TimeoutException("simulated timeout")
        self.last_error = ""
        return self._vec(query)


class WorkbenchKBPhase1Tests(unittest.TestCase):
    def _make_engine(self, *, with_vector: bool = True):
        sessions = build_session_factory("sqlite:///:memory:")
        Base.metadata.create_all(bind=sessions.kw["bind"])
        ensure_database_schema(sessions.kw["bind"])
        embedder = _DeterministicEmbedding() if with_vector else None
        store = VectorStore(persist_dir=":memory:", embedding_service=embedder) if embedder else None
        engine = RAGEngine(
            vector_store=store,
            embedding_service=embedder,
            session_factory=sessions,
        )
        return sessions, engine, embedder, store

    def test_markdown_heading_chunking_preserves_section_context(self) -> None:
        md = (
            "# 女装诊断手册\n\n"
            "## 价格带结构\n\n"
            "引流款拉流量，主力款撑销量，形象款拉高毛利。\n\n"
            "## 差评归因\n\n"
            + ("尺码偏小与色差是高频差评原因。" * 50)
        )
        chunks = split_markdown_by_headings(md, doc_title="女装诊断手册", max_chunk_size=180, chunk_overlap=20)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertTrue(chunks[0].startswith("[女装诊断手册 · 价格带结构]"))
        self.assertTrue(all(c.startswith("[女装诊断手册 · 差评归因]") for c in chunks[1:]))

    def test_cloud_embedding_batching_sorting_cache_and_circuit_breaker(self) -> None:
        service = CloudEmbeddingService(api_key="test-key", dimension=4)
        batches: list[int] = []

        class _Resp:
            def __init__(self, payload: dict) -> None:
                self._payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self._payload

        def fake_post(url, headers, json, timeout):
            inputs = json["input"]
            batches.append(len(inputs))
            # Return reversed order to verify sorting by index.
            data = [
                {"index": idx, "embedding": [float(idx + 1), 0.5, 0.25, 0.1]}
                for idx in reversed(range(len(inputs)))
            ]
            return _Resp({"data": data})

        with patch("app.rag.embeddings.httpx.post", side_effect=fake_post):
            vectors = service.encode([f"片段{i}" for i in range(23)])
            self.assertEqual(batches, [10, 10, 3])
            self.assertEqual(len(vectors), 23)
            self.assertEqual(vectors[0], [1.0, 0.5, 0.25, 0.1])
            self.assertEqual(vectors[9], [10.0, 0.5, 0.25, 0.1])

            # Single query cache hit avoids a second HTTP call.
            batches.clear()
            v1 = service.encode_query("搜索量   怎么算")
            v2 = service.encode_query("搜索量 怎么算")
            self.assertEqual(v1, v2)
            self.assertEqual(batches, [1])

        # 3 consecutive failures trip the circuit breaker.
        fail_calls = 0

        def always_timeout(*args, **kwargs):
            nonlocal fail_calls
            fail_calls += 1
            raise httpx.TimeoutException("timeout")

        with patch("app.rag.embeddings.httpx.post", side_effect=always_timeout):
            for i in range(4):
                with self.assertRaises(Exception):
                    service.encode_query(f"超时测试{i}")
            self.assertEqual(fail_calls, 3)
            self.assertIn("TimeoutException", service.last_error)

    def test_builtin_sync_idempotency_routing_and_hybrid_fallback(self) -> None:
        sessions, engine, embedder, store = self._make_engine(with_vector=True)
        try:
            with sessions() as db:
                sync_builtin_knowledge(engine, db)
                first_calls = len(embedder.calls)
                self.assertGreater(first_calls, 0)

                # Re-running sync must skip unchanged built-in docs with 0 embedding calls.
                sync_builtin_knowledge(engine, db)
                self.assertEqual(len(embedder.calls), first_calls)

                # Legacy default namespaces=("user",) must NOT leak built-in docs.
                legacy_hits = engine.search("搜索量怎么算", db=db, owner_id="alice")
                self.assertEqual(legacy_hits, [])

                # Chitchat skips retrieval completely.
                embedder.query_calls.clear()
                for msg in ("你好", "谢谢", "在吗？", "好的"):
                    res = retrieve_workbench_knowledge(engine, db, msg, chat_mode="chat", owner_id="alice")
                    self.assertEqual(res["namespaces"], [])
                    self.assertEqual(res["hits"], [])
                self.assertEqual(embedder.query_calls, [])

                # System routing & colloquial semantic hit.
                self.assertEqual(route_knowledge_namespaces("抖音为什么没有买家评论", "chat"), ["system"])
                sys_res = retrieve_workbench_knowledge(
                    engine, db, "怎么看不到大家吐槽抖音的裙子", chat_mode="chat", owner_id="alice"
                )
                self.assertTrue(sys_res["hits"])
                self.assertTrue(any("抖音" in h["content"] for h in sys_res["hits"]))

                # Domain routing.
                self.assertEqual(route_knowledge_namespaces("女装价格带怎么诊断", "chat"), ["domain", "user"])
                dom_res = retrieve_workbench_knowledge(
                    engine, db, "女装价格带和客单价怎么诊断", chat_mode="chat", owner_id="alice"
                )
                self.assertTrue(dom_res["hits"])
                self.assertTrue(any(h.get("namespace") == "domain" for h in dom_res["hits"]))

                # Plan mode routes across all 3 namespaces.
                self.assertEqual(
                    route_knowledge_namespaces("帮我做个夏季连衣裙选品方案", "plan"),
                    ["system", "domain", "user"],
                )

                # Vector timeout gracefully falls back to keyword hits without raising.
                embedder.fail_queries = True
                fallback_res = retrieve_workbench_knowledge(
                    engine, db, "本地缓存能用多久", chat_mode="chat", owner_id="alice"
                )
                self.assertTrue(fallback_res["hits"])
                self.assertTrue(any("缓存" in h["content"] for h in fallback_res["hits"]))
        finally:
            if store is not None:
                store.close()

    def test_user_isolation_and_same_filename_delete_safety(self) -> None:
        sessions, engine, _embedder, store = self._make_engine(with_vector=True)
        try:
            with sessions() as db:
                doc_a = engine.process_bytes(
                    "sop.md", "甲公司私有规则：核心连衣裙毛利红线 48%。".encode("utf-8"), db=db, owner_id="alice"
                )
                doc_b = engine.process_bytes(
                    "sop.md", "乙公司内部手册：主打蓝海防晒衫。".encode("utf-8"), db=db, owner_id="bob"
                )
                self.assertNotEqual(doc_a["id"], doc_b["id"])

                # Alice cannot retrieve Bob's doc and vice versa.
                hits_a = engine.search("乙公司蓝海", db=db, owner_id="alice", namespaces=("user",))
                self.assertFalse(any("乙公司" in h["content"] for h in hits_a))

                # Alice cannot delete Bob's doc.
                self.assertFalse(engine.delete_document(doc_b["id"], db=db, owner_id="alice"))

                # Deleting Alice's sop.md must NOT delete Bob's sop.md vectors or chunks.
                self.assertTrue(engine.delete_document(doc_a["id"], db=db, owner_id="alice"))
                hits_b = engine.search("乙公司蓝海", db=db, owner_id="bob", namespaces=("user",))
                self.assertTrue(any("乙公司" in h["content"] for h in hits_b))
        finally:
            if store is not None:
                store.close()

    def test_rag_api_routes_scope_and_readonly_protection(self) -> None:
        old_provider = os.environ.get("RAG_EMBEDDING_PROVIDER")
        os.environ["RAG_EMBEDDING_PROVIDER"] = "disabled"
        try:
            settings = Settings(database_url="sqlite:///:memory:", rag_embedding_provider="disabled")
            app = create_app(settings=settings)
            current = {"user": UserInfo(username="alice", role="member", display_name="Alice", is_active=True)}
            app.dependency_overrides[get_current_user] = lambda: current["user"]

            with TestClient(app) as client:
                # Default list excludes built-in docs; include_builtin=true exposes them.
                self.assertEqual(client.get("/api/rag/documents").json(), [])
                all_docs = client.get("/api/rag/documents?include_builtin=true").json()
                self.assertGreaterEqual(len(all_docs), 3)
                builtin_id = all_docs[0]["id"]

                # Built-in docs are read-only and cannot be deleted via API.
                self.assertEqual(client.delete(f"/api/rag/documents/{builtin_id}").status_code, 404)

                # Health includes status_label and degraded_reason.
                health = client.get("/api/rag/health").json()
                self.assertEqual(health["status"], "ok")
                self.assertIn("status_label", health)
                self.assertIn("degraded_reason", health)

                # Alice uploads a doc; Bob cannot see or delete it.
                up = client.post(
                    "/api/rag/upload",
                    files={"file": ("store_sop.md", "甲公司选品规范：退货率高于 18% 立即复盘。".encode("utf-8"), "text/markdown")},
                )
                self.assertEqual(up.status_code, 200)
                doc_id = up.json()["id"]

                # Alice can read built-in doc and her own doc; Bob gets 404 for Alice's doc.
                builtin_detail = client.get(f"/api/rag/documents/{builtin_id}")
                self.assertEqual(builtin_detail.status_code, 200)
                self.assertTrue(builtin_detail.json()["chunks"])
                own_detail = client.get(f"/api/rag/documents/{doc_id}")
                self.assertEqual(own_detail.status_code, 200)
                self.assertIn("退货率", own_detail.json()["chunks"][0]["content"])

                current["user"] = UserInfo(username="bob", role="member", display_name="Bob", is_active=True)
                self.assertEqual(client.get("/api/rag/documents").json(), [])
                self.assertEqual(client.get(f"/api/rag/documents/{doc_id}").status_code, 404)
                self.assertEqual(client.delete(f"/api/rag/documents/{doc_id}").status_code, 404)
        finally:
            if old_provider is None:
                os.environ.pop("RAG_EMBEDDING_PROVIDER", None)
            else:
                os.environ["RAG_EMBEDDING_PROVIDER"] = old_provider


if __name__ == "__main__":
    unittest.main()
