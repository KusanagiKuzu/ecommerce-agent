"""sentence-transformers 本地向量化服务（原版 electric 逻辑 + 安全探测）。"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


class EmbeddingService:
    """封装 sentence-transformers 模型加载与文本向量化。"""

    _models: ClassVar[dict[str, Any]] = {}

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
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
