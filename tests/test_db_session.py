"""E5-S1 离线单元测试：SQLite / PostgreSQL 双后端会话工厂与方言兼容层。"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.routing import APIRoute
from sqlalchemy import text
from sqlalchemy.dialects import postgresql as pg_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.dialects.postgresql.dml import Insert as PgInsert
from sqlalchemy.dialects.sqlite.dml import Insert as SqliteInsert
from sqlalchemy.engine import URL
from sqlalchemy.pool import StaticPool

from app.agents.llm import StaticLLMClient
from app.auth.schemas import UserInfo
from app.env import Settings
from app.db.models import (
    Base,
    DailyReport,
    Evidence,
    KnowledgeDocument,
    StoreDaily,
    Watch,
    WatchProductSearch,
)
from app.db.repository import save_daily_report, upsert_operating_rows
from app.db.session import (
    begin_immediate,
    build_session_factory,
    dialect_insert,
    ensure_sqlite_dev_schema,
)
from app.main import create_app


class _DummyLLM(StaticLLMClient):
    api_key = ""


class DatabaseSessionTests(unittest.TestCase):
    def test_sqlite_memory_and_file_session_factory(self) -> None:
        mem_sessions = build_session_factory("sqlite:///:memory:")
        mem_engine = mem_sessions.kw["bind"]
        try:
            self.assertIsInstance(mem_engine.pool, StaticPool)
            Base.metadata.create_all(mem_engine)
            ensure_sqlite_dev_schema(mem_engine)
            with mem_sessions() as db:
                fk_enabled = db.execute(text("PRAGMA foreign_keys")).scalar()
                self.assertEqual(fk_enabled, 1)
                begin_immediate(db)
                db.commit()
        finally:
            mem_engine.dispose()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            file_url = URL.create(
                "sqlite+pysqlite",
                database=str(Path(tmp_dir) / "unit_sqlite.db"),
            )
            file_sessions = build_session_factory(file_url)
            file_engine = file_sessions.kw["bind"]
            try:
                self.assertNotIsInstance(file_engine.pool, StaticPool)
                Base.metadata.create_all(file_engine)
                with file_engine.begin() as conn:
                    ensure_sqlite_dev_schema(conn)
                with file_sessions() as db:
                    fk_enabled = db.execute(text("PRAGMA foreign_keys")).scalar()
                    self.assertEqual(fk_enabled, 1)
            finally:
                file_engine.dispose()

        # 非 SQLite 目标调用 ensure_sqlite_dev_schema 应直接跳过且不执行 PRAGMA
        pg_engine = MagicMock()
        pg_engine.dialect.name = "postgresql"
        ensure_sqlite_dev_schema(pg_engine)
        pg_engine.begin.assert_not_called()

    def test_postgresql_session_factory_options_and_no_sqlite_args(self) -> None:
        pg_urls = [
            "postgresql://ecommerce:ecommerce@localhost:5432/ecommerce_agent",
            "postgresql+psycopg://ecommerce:ecommerce@localhost:5432/ecommerce_agent",
        ]
        for raw_url in pg_urls:
            with self.subTest(url=raw_url):
                fake_engine = MagicMock()
                with (
                    patch("app.db.session.create_engine", return_value=fake_engine) as mock_create,
                    patch("app.db.session.event.listens_for") as mock_listen,
                ):
                    sessions = build_session_factory(raw_url)
                self.assertIs(sessions.kw["bind"], fake_engine)
                mock_create.assert_called_once()
                args, kwargs = mock_create.call_args
                self.assertEqual(args[0].get_backend_name(), "postgresql")
                self.assertTrue(kwargs.get("pool_pre_ping"))
                self.assertEqual(kwargs.get("pool_size"), 5)
                self.assertEqual(kwargs.get("max_overflow"), 10)
                self.assertNotIn("connect_args", kwargs)
                self.assertNotIn("poolclass", kwargs)
                mock_listen.assert_not_called()

    def test_unknown_backend_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            build_session_factory("mysql+pymysql://user:pass@localhost:3306/db")

    def test_begin_immediate_skips_non_sqlite(self) -> None:
        pg_db = MagicMock()
        pg_db.get_bind.return_value.dialect.name = "postgresql"
        begin_immediate(pg_db)
        pg_db.execute.assert_not_called()

        unbound_db = MagicMock()
        unbound_db.get_bind.return_value = None
        begin_immediate(unbound_db)
        unbound_db.execute.assert_not_called()

    def test_dialect_insert_compiles_for_sqlite_and_postgresql(self) -> None:
        sqlite_sessions = build_session_factory("sqlite:///:memory:")
        sqlite_engine = sqlite_sessions.kw["bind"]
        Base.metadata.create_all(sqlite_engine)

        pg_db = MagicMock()
        pg_db.get_bind.return_value.dialect.name = "postgresql"

        try:
            with sqlite_sessions() as sqlite_db:
                self.assertIsInstance(dialect_insert(sqlite_db, StoreDaily), SqliteInsert)
                self.assertIsInstance(dialect_insert(pg_db, StoreDaily), PgInsert)

                for db, compiled_dialect in (
                    (sqlite_db, sqlite_dialect.dialect()),
                    (pg_db, pg_dialect.dialect()),
                ):
                    store_stmt = dialect_insert(db, StoreDaily).values(
                        day=date(2026, 5, 1),
                        store="demo",
                        sku="SKU-1",
                        sales=Decimal("99.50"),
                    )
                    store_upsert = store_stmt.on_conflict_do_update(
                        index_elements=["day", "store", "sku"],
                        set_={"sales": store_stmt.excluded["sales"]},
                    )
                    sql_text = str(store_upsert.compile(dialect=compiled_dialect))
                    self.assertIn("ON CONFLICT (day, store, sku) DO UPDATE SET", sql_text)

                    report_stmt = dialect_insert(db, DailyReport).values(
                        day=date(2026, 5, 1),
                        summary="ok",
                    )
                    report_upsert = report_stmt.on_conflict_do_update(
                        index_elements=["day"],
                        set_={"summary": report_stmt.excluded.summary},
                    )
                    report_sql = str(report_upsert.compile(dialect=compiled_dialect))
                    self.assertIn("ON CONFLICT (day) DO UPDATE SET", report_sql)

                    for model, conflict_cols, payload in (
                        (
                            WatchProductSearch,
                            ["id"],
                            {"id": "s1", "keyword": "k", "connection": {}, "credits": 1},
                        ),
                        (
                            Watch,
                            ["platform", "product_id"],
                            {
                                "product_type": "t",
                                "name": "n",
                                "platform": "jd",
                                "product_id": "1001",
                                "url": "https://item.jd.com/1001.html",
                            },
                        ),
                        (
                            Evidence,
                            ["research_id", "request_key"],
                            {
                                "research_id": 1,
                                "request_key": "rk",
                                "kind": "market",
                                "platform": "jd",
                                "request": {},
                            },
                        ),
                        (
                            KnowledgeDocument,
                            ["digest"],
                            {"name": "doc.txt", "digest": "abc"},
                        ),
                    ):
                        nothing_stmt = (
                            dialect_insert(db, model)
                            .values(**payload)
                            .on_conflict_do_nothing(index_elements=conflict_cols)
                        )
                        nothing_sql = str(nothing_stmt.compile(dialect=compiled_dialect))
                        self.assertIn("ON CONFLICT", nothing_sql)
                        self.assertIn("DO NOTHING", nothing_sql)

                # 实际执行一次 SQLite upsert 仓储方法确保无回归
                upsert_operating_rows(
                    sqlite_db,
                    [
                        {
                            "day": date(2026, 5, 1),
                            "store": "demo",
                            "sku": "SKU-1",
                            "sales": Decimal("100.00"),
                        }
                    ],
                )
                save_daily_report(sqlite_db, date(2026, 5, 1), {"alerts": []})
                sqlite_db.commit()
        finally:
            sqlite_engine.dispose()

    def test_status_endpoint_returns_dynamic_database_dialect(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            settings = Settings(
                database_url=URL.create(
                    "sqlite+pysqlite",
                    database=str(Path(tmp_dir) / "status_test.db"),
                ),
                llm_provider="deepseek",
                deepseek_key="",
                scheduler_enabled=False,
            )
            with patch("app.main.try_build_embedding_service", return_value=None):
                application = create_app(settings=settings, llm=_DummyLLM())
            status_route = next(
                route
                for route in application.routes
                if isinstance(route, APIRoute) and route.path == "/api/status"
            )
            admin_user = UserInfo(
                username="admin",
                display_name="管理员",
                role="admin",
                is_active=True,
            )
            sqlite_sessions = application.state.sessions
            try:
                with sqlite_sessions() as sqlite_db:
                    sqlite_payload = status_route.endpoint(user=admin_user, db=sqlite_db)
                self.assertEqual(sqlite_payload["database"], "sqlite")

                # 模拟 PostgreSQL 会话绑定，验证 /api/status 动态返回 postgresql
                fake_pg_db = MagicMock()
                fake_pg_db.scalar.return_value = 0
                fake_pg_db.scalars.return_value.all.return_value = []
                fake_pg_db.get_bind.return_value.dialect.name = "postgresql"
                pg_payload = status_route.endpoint(user=admin_user, db=fake_pg_db)
                self.assertEqual(pg_payload["database"], "postgresql")
            finally:
                sqlite_sessions.kw["bind"].dispose()


if __name__ == "__main__":
    unittest.main()
