"""RAG 模块配置 —— 所有参数可通过环境变量覆盖（兼容原版 electric 与多格式文档导入）。"""
from __future__ import annotations

import os

CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "80"))
EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", r"D:\ai_models\bge-m3")
CLOUD_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
CLOUD_MODEL = "text-embedding-v3"
QUERY_TIMEOUT = float(os.getenv("RAG_QUERY_TIMEOUT", "3"))
INDEX_TIMEOUT = float(os.getenv("RAG_INDEX_TIMEOUT", "20"))
EMBEDDING_DIM = int(os.getenv("RAG_EMBEDDING_DIM", "1024"))
VECTOR_DB_DIR = os.getenv("RAG_VECTOR_DB_DIR", "vector_db")
QDRANT_URL = os.getenv("RAG_QDRANT_URL", "")
QDRANT_COLLECTION = os.getenv("RAG_QDRANT_COLLECTION", "rag_documents")
UPLOAD_DIR = os.getenv("RAG_UPLOAD_DIR", "uploads")
RETRIEVE_TOP_K = int(os.getenv("RAG_RETRIEVE_TOP_K", "6"))
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md", ".docx", ".csv", ".xlsx"}
