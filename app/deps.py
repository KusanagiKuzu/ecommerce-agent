"""共享依赖注入 —— 兼容 Request.app.state 与全局会话工厂。"""
from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

_session_factory: sessionmaker[Session] | None = None


def init_session_factory(factory: sessionmaker[Session]) -> None:
    """初始化全局会话工厂。"""
    global _session_factory
    _session_factory = factory


def get_session_factory() -> sessionmaker[Session]:
    """获取全局会话工厂（非依赖注入场景用）。"""
    if _session_factory is None:
        raise RuntimeError("Session factory not initialized. Call init_session_factory() first.")
    return _session_factory


def get_session() -> Generator[Session, None, None]:
    """获取数据库会话（FastAPI 依赖注入用）。"""
    factory = get_session_factory()
    with factory() as session:
        yield session


def get_db(request: Request) -> Generator[Session, None, None]:
    """优先使用当前应用实例的会话工厂，回退到全局会话工厂。"""
    factory = getattr(request.app.state, "sessions", None) or get_session_factory()
    with factory() as db:
        yield db
