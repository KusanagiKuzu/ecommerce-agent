"""应用主入口 —— 融合原版 electric 多智能体/认证/混合 RAG/自动化调度架构与本地运营工作台。"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agents.chat_graph import ChatGraph
from app.agents.graph import OperationsAgent
from app.agents.llm import ModelError, build_llm_client
from app.agents.orchestrator_graph import OrchestratorGraph
from app.agents.product_listing_agent import ProductListingAgent
from app.agents.product_research_agent import ProductResearchAgent
from app.auth.dependencies import get_current_user
from app.auth.router import router as auth_router
from app.auth.schemas import UserInfo
from app.auth.security import ensure_default_admin
from app.automation.scheduler import AutomationScheduler
from app.db.models import Base, McpConnection
from app.db.session import build_session_factory, ensure_database_schema
from app.deps import get_db, init_session_factory
from app.env import Settings
from app.integrations.mcp_client import McpError, market_connection
from app.memory.factory import build_memory_service
from app.rag.config import VECTOR_DB_DIR
from app.rag.embeddings import try_build_cloud_embedding_service
from app.rag.rag_engine import RAGEngine
from app.rag.vector_store import VectorStore
from app.services.workbench_kb import sync_builtin_knowledge
from app.routes import (
    ad_reports,
    automation,
    business_plans,
    task_center,
    permissions,
    chat,
    competitors,
    investigations,
    operations,
    rag,
    selection,
    settings as mcp_settings,
    skills,
    workbench,
)
from app.services.workbench import ensure_workbench_tables, text_model_config
from app.services.chat_tasks import ChatTaskManager
from app.services.business_plans import serve as serve_plans

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).with_name("static")
FRONTEND_DIST_DIR = STATIC_DIR / "dist"


def _init_database_and_admin(sessions, settings: Settings) -> None:
    engine = sessions.kw["bind"]
    try:
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql("PRAGMA journal_mode = WAL")
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(connection)
            ensure_database_schema(connection)
            ensure_workbench_tables(connection)
    except OperationalError as exc:
        raise RuntimeError("数据库初始化失败，请检查数据库连接配置及权限") from exc

    with sessions() as db:
        ensure_default_admin(
            db,
            username=settings.admin_username,
            password=settings.admin_password,
        )


def _build_hybrid_rag_engine(sessions, llm_client, settings=None) -> RAGEngine:
    settings = settings or Settings.from_env()
    embedding_service = try_build_cloud_embedding_service(settings)
    vector_store = None
    if embedding_service is not None:
        try:
            vector_store = VectorStore(
                persist_dir=settings.rag_vector_db_dir or VECTOR_DB_DIR, embedding_service=embedding_service
            )
        except Exception:
            logger.warning("Qdrant 向量库初始化失败，已自动回退到 SQLite 检索模式", exc_info=True)
            vector_store = None
    engine = RAGEngine(
        vector_store=vector_store,
        embedding_service=embedding_service,
        llm_client=llm_client,
        session_factory=sessions,
    )
    if embedding_service is not None and vector_store is None:
        engine.index_error = "向量库初始化失败"
    rag.init_rag_engine(engine)
    return engine


def create_app(*, settings: Settings | None = None, llm=None) -> FastAPI:
    settings = settings or Settings.from_env()
    sessions = build_session_factory(settings.database_url)
    _init_database_and_admin(sessions, settings)
    init_session_factory(sessions)

    sessions.configure(info={"model_env": settings})
    with sessions() as db:
        model = llm or build_llm_client(text_model_config(db))
    memory = build_memory_service(session_factory=sessions, env=os.environ)
    listing_agent = ProductListingAgent(llm_client=model)
    research_agent = ProductResearchAgent(llm_client=model)
    operations_agent = OperationsAgent(llm_client=model)
    chat_graph = ChatGraph(sessions, model, memory_service=memory)
    chat_graph.plans_enabled = settings.investigations_enabled and settings.ad_reports_enabled
    orchestrator = OrchestratorGraph(
        chat_graph=chat_graph,
        sessions=sessions,
        llm=model,
        memory_service=memory,
        operations_agent=operations_agent,
        listing_agent=listing_agent,
        research_agent=research_agent,
    )
    rag_engine = _build_hybrid_rag_engine(sessions, model, settings)
    ops_for_scheduler = operations_agent if getattr(model, "api_key", True) else None
    scheduler = AutomationScheduler(sessions, settings, ops_for_scheduler)
    chat_tasks = ChatTaskManager(session_factory=sessions, memory_service=memory)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        init_session_factory(sessions)
        with sessions() as db:
            try:
                sync_builtin_knowledge(rag_engine, db)
            except Exception:
                logger.exception("内置知识同步失败")
        worker = None
        stop_plans = asyncio.Event()
        plan_worker = (
            asyncio.create_task(serve_plans(sessions, stop_plans))
            if chat_graph.plans_enabled and ":memory:" not in str(settings.database_url)
            else None
        )
        try:
            if settings.scheduler_enabled:
                worker = asyncio.create_task(scheduler.run())
            yield
        finally:
            try:
                if plan_worker:
                    # to_thread 取消后 SQL 线程仍能运行。先等只读事务结束，再释放连接池。
                    stop_plans.set()
                    await plan_worker
                if worker:
                    worker.cancel()
                    with suppress(asyncio.CancelledError):
                        await worker
                await chat_tasks.shutdown()
            finally:
                try:
                    if rag_engine.vector_store is not None:
                        rag_engine.vector_store.close()
                finally:
                    sessions.kw["bind"].dispose()

    application = FastAPI(title="电商 Agent 运营工作台", version="2.0.0", lifespan=lifespan)
    application.state.settings = settings
    application.state.sessions = sessions
    application.state.llm = model
    application.state.memory = memory
    application.state.listing_agent = listing_agent
    application.state.research_agent = research_agent
    application.state.operations_agent = operations_agent
    application.state.chat_graph = chat_graph
    application.state.chat = orchestrator
    application.state.rag_engine = rag_engine
    application.state.scheduler = scheduler
    application.state.chat_tasks = chat_tasks

    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"],
    )

    @application.middleware("http")
    async def local_writes(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            own_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if origin != own_origin:
                return JSONResponse({"detail": "此操作需从本地工作台发起"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/static/") and request.url.path.endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    if (FRONTEND_DIST_DIR / "assets").is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=FRONTEND_DIST_DIR / "assets"),
            name="frontend-assets",
        )
    for router in (
        auth_router,
        chat.router,
        permissions.router,
        competitors.router,
        operations.router,
        rag.router,
        selection.router,
        mcp_settings.router,
        skills.router,
        automation.router,
        workbench.router,
    ):
        application.include_router(router)
    if settings.investigations_enabled:
        application.include_router(investigations.router)
        if settings.ad_reports_enabled:
            application.include_router(ad_reports.router)
            application.include_router(business_plans.router)
            application.include_router(task_center.router)

    @application.exception_handler(ModelError)
    @application.exception_handler(McpError)
    async def service_error(_: Request, exc):
        payload = {"detail": str(exc)}
        diagnostic = getattr(exc, "diagnostic", None)
        if isinstance(exc, McpError) and diagnostic is not None:
            payload["ok"] = False
            payload["diagnostic"] = diagnostic
        return JSONResponse(payload, status_code=503)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if not request.url.path.startswith("/api/settings/mcp"):
            return await request_validation_exception_handler(request, exc)
        details = [{field: issue[field] for field in ("loc", "msg", "type")} for issue in exc.errors()]
        return JSONResponse({"detail": details}, status_code=422)

    def _spa_index():
        dist_index = FRONTEND_DIST_DIR / "index.html"
        if not dist_index.is_file():
            raise HTTPException(
                503,
                "前端尚未构建，请先运行 `npm --prefix frontend run build`。",
            )
        return FileResponse(dist_index, headers={"Cache-Control": "no-cache"})

    @application.get("/", include_in_schema=False)
    @application.get("/workbench", include_in_schema=False)
    @application.get("/overview", include_in_schema=False)
    @application.get("/login", include_in_schema=False)
    @application.get("/competitors", include_in_schema=False)
    @application.get("/tasks", include_in_schema=False)
    @application.get("/research", include_in_schema=False)
    @application.get("/market", include_in_schema=False)
    @application.get("/consumer", include_in_schema=False)
    @application.get("/copy", include_in_schema=False)
    @application.get("/assistant", include_in_schema=False)
    @application.get("/rag", include_in_schema=False)
    @application.get("/settings", include_in_schema=False)
    @application.get("/users", include_in_schema=False)
    def spa_routes():
        return _spa_index()

    @application.get("/api/status")
    def status(
        user: UserInfo = Depends(get_current_user),
        db=Depends(get_db),
    ):
        source = market_connection(db)
        enabled_mcp = db.scalar(
            select(func.count(McpConnection.id)).where(McpConnection.enabled.is_(True))
        )
        bind = db.get_bind()
        database_dialect = (
            bind.dialect.name if bind is not None else sessions.kw["bind"].dialect.name
        )
        stores = investigations.allowed_stores(db, user) if settings.investigations_enabled else {}
        return {
            "investigations_enabled": bool(stores),
            "jd_limited_ai": getattr(application.state, "jd_limited_ai", False),
            "live_demo": getattr(application.state, "live_demo", False),
            "ad_reports_enabled": bool(stores) and settings.ad_reports_enabled,
            "investigation_stores": sorted(stores),
            "database": database_dialect,
            "model": bool(getattr(application.state.llm, "api_key", "")),
            "market_source": source.name if source else None,
            "daily_hour": settings.daily_hour,
            "scheduler": settings.scheduler_enabled,
            "mcp_enabled": enabled_mcp,
            "auto_competitor": bool(settings.scheduler_enabled and enabled_mcp),
            "rag_mode": rag_engine.mode,
            "user": {
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
            },
        }

    return application


app = create_app()
