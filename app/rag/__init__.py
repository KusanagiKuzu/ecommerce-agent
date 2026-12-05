"""混合 RAG 知识库引擎：融合 Qdrant + BGE-M3 向量检索与 SQLite 本地持久化检索。"""
from app.rag.config import (
    ALLOWED_EXTENSIONS,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    QDRANT_COLLECTION,
    QDRANT_URL,
    RETRIEVE_TOP_K,
    UPLOAD_DIR,
    VECTOR_DB_DIR,
)
from app.rag.document_loader import extract_text, load_chunks, load_document
from app.rag.rag_engine import RAGEngine
from app.rag.retriever import Retriever, query_terms, retrieve
from app.rag.text_splitter import split_text

__all__ = [
    "ALLOWED_EXTENSIONS",
    "CHUNK_OVERLAP",
    "CHUNK_SIZE",
    "EMBEDDING_DIM",
    "EMBEDDING_MODEL",
    "QDRANT_COLLECTION",
    "QDRANT_URL",
    "RAGEngine",
    "RETRIEVE_TOP_K",
    "Retriever",
    "UPLOAD_DIR",
    "VECTOR_DB_DIR",
    "extract_text",
    "load_chunks",
    "load_document",
    "query_terms",
    "retrieve",
    "split_text",
]
