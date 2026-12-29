"""sentence-transformers 本地向量化服务（原版 electric 逻辑 + 安全探测）。"""
from __future__ import annotations

import logging
import math
import time
from collections import OrderedDict
from threading import Lock
import os
from pathlib import Path
from typing import Any, ClassVar

import httpx

from app.rag.config import CLOUD_BASE_URL, CLOUD_MODEL, EMBEDDING_DIM, INDEX_TIMEOUT, QUERY_TIMEOUT

logger = logging.getLogger(__name__)


class EmbeddingService:
    """封装 sentence-transformers 模型加载与文本向量化。"""

    _models: ClassVar[dict[str, Any]] = {}

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.model_id = f"local:{model_name}"
        self.model = self._load_model(model_name)

    @classmethod
    def _load_model(cls, model_name: str) -> Any:
        if model_name in cls._models:
            return cls._models[model_name]

        try:
            from sentence_transformers import SentenceTransformer

            logger.info("加载 embedding 模型: %s", model_name)
            model = SentenceTransformer(model_name)
        except Exception as exc:
            logger.warning("embedding 模型加载失败 (%s): %s", model_name, exc)
            raise RuntimeError(f"embedding 模型加载失败: {model_name}") from exc

        cls._models[model_name] = model
        return model

    def encode(self, texts: list[str]) -> list[list[float]]:
        """将文本列表转换为归一化 float 向量列表。"""
        if not texts:
            return []

        embeddings = self.model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True
        )
        return embeddings.astype(float).tolist()

    def dimension(self) -> int:
        """返回当前 embedding 模型的向量维度。"""
        if hasattr(self.model, "get_embedding_dimension"):
            dimension = self.model.get_embedding_dimension()
        else:
            dimension = self.model.get_sentence_embedding_dimension()
        if dimension is None:
            raise RuntimeError(f"无法获取 embedding 维度: {self.model_name}")
        return int(dimension)


def try_build_embedding_service(model_name: str) -> EmbeddingService | None:
    """探测并初始化本地 Embedding 模型；若本地模型目录不存在则快速回退 None，避免阻塞应用启动。"""
    cleaned = (model_name or "").strip()
    if not cleaned:
        return None
    explicit = bool(os.getenv("RAG_EMBEDDING_MODEL", "").strip())
    looks_local = ":" in cleaned or cleaned.startswith((".", "/", "\\"))
    if looks_local and not Path(cleaned).exists():
        logger.info("未检测到本地 Embedding 模型目录 %s，RAG 自动启用 SQLite 混合检索模式", cleaned)
        return None
    if not looks_local and not explicit:
        return None
    try:
        return EmbeddingService(model_name=cleaned)
    except RuntimeError:
        return None


class CloudEmbeddingService:
    def __init__(self, api_key: str, base_url: str = CLOUD_BASE_URL, model: str = CLOUD_MODEL,
                 dimension: int = EMBEDDING_DIM, query_timeout: float = QUERY_TIMEOUT,
                 index_timeout: float = INDEX_TIMEOUT):
        self.api_key = api_key
        self.url = base_url.rstrip("/") + "/embeddings"
        self.model = model
        self.model_id = f"dashscope:{model}"
        self._dimension = dimension
        self.query_timeout = query_timeout
        self.index_timeout = index_timeout
        self.last_error = ""
        self._lock = Lock()
        self._cache = OrderedDict()
        self._failures = 0
        self._retry_at = 0.0

    def dimension(self) -> int:
        return self._dimension

    def _batch(self, texts, timeout):
        with self._lock:
            if time.monotonic() < self._retry_at:
                raise RuntimeError(self.last_error)
        try:
            response = httpx.post(
                self.url, headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": texts, "dimensions": self._dimension},
                timeout=timeout,
            )
            response.raise_for_status()
            data = response.json()["data"]
            if not isinstance(data, list) or len(data) != len(texts):
                raise ValueError("向量数量不符")
            vectors = []
            for index, item in enumerate(sorted(data, key=lambda row: row["index"])):
                vector = item["embedding"]
                if type(item["index"]) is not int or item["index"] != index:
                    raise ValueError("向量序号不符")
                if (not isinstance(vector, list) or len(vector) != self._dimension
                        or any(type(x) not in (float, int) or not math.isfinite(x) for x in vector)):
                    raise ValueError("向量维度或数值异常")
                vectors.append(list(map(float, vector)))
        except Exception as exc:
            with self._lock:
                self.last_error = f"向量请求失败（{type(exc).__name__}）"
                self._failures += 1
                if self._failures >= 3:
                    self._retry_at = time.monotonic() + 60
            raise
        with self._lock:
            self.last_error = ""
            self._failures = self._retry_at = 0
        return vectors

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), 10):
            vectors.extend(self._batch(texts[start:start + 10], self.index_timeout))
        return vectors

    def encode_query(self, query: str) -> list[float]:
        key = (self.model, " ".join(query.split()))
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] > time.monotonic():
                self._cache.move_to_end(key)
                return cached[1].copy()
        vector = self._batch([key[1]], self.query_timeout)[0]
        with self._lock:
            self._cache[key] = (time.monotonic() + 300, vector.copy())
            if len(self._cache) > 256:
                self._cache.popitem(last=False)
        return vector


def try_build_cloud_embedding_service(settings):
    if settings.rag_embedding_provider.lower() == "disabled":
        return None
    model = settings.rag_embedding_model
    if model and Path(model).exists():
        return try_build_embedding_service(str(Path(model).resolve()))
    if ":" in model or model.startswith((".", "/", "\\")):
        model = ""
    key = settings.rag_embedding_api_key or settings.qwen_api_key
    if not key:
        return None
    return CloudEmbeddingService(key, settings.rag_embedding_base_url or CLOUD_BASE_URL,
                                 model or CLOUD_MODEL)
