from __future__ import annotations

from typing import Any

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL, Connection, Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def build_session_factory(database_url: str | URL) -> sessionmaker[Session]:
    """根据 DATABASE_URL 构建 SQLite 或 PostgreSQL 会话工厂。"""
    url = make_url(database_url)
    backend = url.get_backend_name()

    if backend == "sqlite":
        memory = not url.database or url.database == ":memory:"
        options = {"poolclass": StaticPool} if memory else {}
        engine = create_engine(
            url,
            connect_args={"timeout": 15, "check_same_thread": False},
            **options,
        )

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys = ON").close()

        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    if backend == "postgresql":
        engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    raise ValueError(
        f"不支持的数据库后端: {backend!r}，DATABASE_URL 需使用 SQLite 或 PostgreSQL"
    )


def begin_immediate(db: Session) -> None:
    """Reserve the SQLite writer slot before reading state that the transaction will update."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))


def dialect_insert(db: Session, table: Any):
    """返回适配当前会话方言的 INSERT 语句对象，统一支持 ON CONFLICT upsert。"""
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "sqlite"
    if dialect_name == "postgresql":
        return pg_insert(table)
    if dialect_name == "sqlite":
        return sqlite_insert(table)
    raise ValueError(f"不支持的数据库方言: {dialect_name!r}")


def ensure_mcp_settings_schema(connection: Connection) -> None:
    """兼容旧版数据库并无损补齐新增字段（支持 SQLite 与 PostgreSQL）。"""
    ensure_database_schema(connection)


def ensure_sqlite_dev_schema(target: Engine | Connection) -> None:
    """向后兼容别名：对 SQLite 与 PostgreSQL 均执行幂等增量列迁移。"""
    ensure_database_schema(target)


def ensure_database_schema(target: Engine | Connection) -> None:
    """对已存在的 SQLite / PostgreSQL 数据库幂等补齐新增字段与表。"""
    if isinstance(target, Engine):
        if target.dialect.name not in {"sqlite", "postgresql"}:
            return
        with target.begin() as connection:
            _apply_schema_migrations(connection)
        return
    if target.dialect.name not in {"sqlite", "postgresql"}:
        return
    _apply_schema_migrations(target)


def _apply_schema_migrations(connection: Connection) -> None:
    # mcp_connections
    _add_column_if_missing(
        connection, "mcp_connections", "priority", "INTEGER NOT NULL DEFAULT 10"
    )
    _add_column_if_missing(
        connection, "mcp_connections", "capabilities", "JSON NOT NULL DEFAULT '{}'"
    )
    _add_column_if_missing(
        connection, "mcp_connections", "command", "TEXT NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "mcp_connections", "args", "JSON NOT NULL DEFAULT '[]'"
    )
    _add_column_if_missing(
        connection, "mcp_connections", "env", "JSON NOT NULL DEFAULT '{}'"
    )

    # daily_reports
    _add_column_if_missing(
        connection, "daily_reports", "summary", "VARCHAR(2048) NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "daily_reports", "risk_count", "INTEGER NOT NULL DEFAULT 0"
    )
    _add_column_if_missing(
        connection, "daily_reports", "pending_count", "INTEGER NOT NULL DEFAULT 0"
    )
    _add_column_if_missing(
        connection, "daily_reports", "report_data", "JSON NOT NULL DEFAULT '{}'"
    )

    # research
    _add_column_if_missing(
        connection, "research", "user_id", "VARCHAR(64) NOT NULL DEFAULT 'default'"
    )
    _add_column_if_missing(
        connection, "research", "report_text", "TEXT"
    )
    _add_column_if_missing(
        connection, "research", "report_distribution", "JSON NOT NULL DEFAULT '[]'"
    )
    _add_column_if_missing(
        connection, "research", "report_updated_at", "DATETIME"
    )
    _add_column_if_missing(
        connection, "research", "dev_report_text", "TEXT"
    )
    _add_column_if_missing(
        connection, "research", "dev_report_distribution", "JSON NOT NULL DEFAULT '[]'"
    )
    _add_column_if_missing(
        connection, "research", "dev_report_updated_at", "DATETIME"
    )

    if _table_columns(connection, "knowledge_documents"):
        for column, definition in (
            ("namespace", "VARCHAR(32) NOT NULL DEFAULT 'user'"),
            ("owner_id", "VARCHAR(128) NOT NULL DEFAULT ''"),
            ("source_key", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("readonly", "BOOLEAN NOT NULL DEFAULT 0"),
            ("index_status", "VARCHAR(32) NOT NULL DEFAULT 'pending'"),
            ("embedding_model", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("indexed_at", "DATETIME"),
        ):
            _add_column_if_missing(connection, "knowledge_documents", column, definition)
        for column in ("namespace", "owner_id", "source_key"):
            connection.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_knowledge_documents_{column} "
                f"ON knowledge_documents ({column})"
            ))

    # knowledge_documents
    _add_column_if_missing(
        connection, "knowledge_documents", "file_type", "VARCHAR(32) NOT NULL DEFAULT 'file'"
    )
    _add_column_if_missing(
        connection, "knowledge_documents", "source_url", "VARCHAR(1024) NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "knowledge_documents", "chunk_count", "INTEGER NOT NULL DEFAULT 0"
    )
    _add_column_if_missing(
        connection, "knowledge_documents", "vector_indexed", "BOOLEAN NOT NULL DEFAULT 0"
    )

    # conversation_sessions
    _add_column_if_missing(
        connection, "conversation_sessions", "user_id", "VARCHAR(128) NOT NULL DEFAULT 'default'"
    )
    _add_column_if_missing(
        connection, "conversation_sessions", "summary", "TEXT NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "conversation_sessions", "metadata_json", "JSON NOT NULL DEFAULT '{}'"
    )
    _add_column_if_missing(
        connection,
        "conversation_sessions",
        "created_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )
    if "created_at" in _table_columns(connection, "conversation_sessions"):
        connection.execute(
            text(
                "UPDATE conversation_sessions "
                "SET created_at = COALESCE(updated_at, CURRENT_TIMESTAMP) "
                "WHERE created_at IS NULL OR created_at = '1970-01-01 00:00:00'"
            )
        )

    # conversation_messages
    _add_column_if_missing(
        connection, "conversation_messages", "sources", "JSON NOT NULL DEFAULT '[]'"
    )
    _add_column_if_missing(
        connection, "conversation_messages", "tool_name", "VARCHAR(128)"
    )
    _add_column_if_missing(
        connection, "conversation_messages", "tool_result", "JSON"
    )
    _add_column_if_missing(
        connection, "conversation_messages", "metadata_json", "JSON NOT NULL DEFAULT '{}'"
    )
    _add_column_if_missing(
        connection,
        "conversation_messages",
        "created_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )
    if "created_at" in _table_columns(connection, "conversation_messages"):
        connection.execute(
            text(
                "UPDATE conversation_messages "
                "SET created_at = CURRENT_TIMESTAMP "
                "WHERE created_at IS NULL OR created_at = '1970-01-01 00:00:00'"
            )
        )

    # store_daily
    _add_column_if_missing(
        connection, "store_daily", "platform", "VARCHAR(32)"
    )
    _add_column_if_missing(
        connection, "store_daily", "product_cost", "NUMERIC(15, 2)"
    )
    _add_column_if_missing(
        connection, "store_daily", "ad_spend", "NUMERIC(15, 2)"
    )
    _add_column_if_missing(
        connection, "store_daily", "platform_fee", "NUMERIC(15, 2)"
    )
    _add_column_if_missing(
        connection, "store_daily", "logistics_fee", "NUMERIC(15, 2)"
    )
    _add_column_if_missing(
        connection, "store_daily", "refund_amount", "NUMERIC(15, 2)"
    )

    # alert_tasks & sku_metrics_daily
    _add_column_if_missing(
        connection, "alert_tasks", "store", "VARCHAR(100) NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "alert_tasks", "rule_context", "JSON NOT NULL DEFAULT '{}'"
    )
    _add_column_if_missing(
        connection, "sku_metrics_daily", "store", "VARCHAR(100) NOT NULL DEFAULT ''"
    )

    # memory_items 旧表主键为 content 时迁移为完整长期记忆表
    memory_cols = _table_columns(connection, "memory_items")
    if memory_cols and "id" not in memory_cols:
        rows = connection.execute(
            text("SELECT content, updated_at FROM memory_items")
        ).all()
        connection.execute(text("DROP TABLE memory_items"))
        from app.db.models import MemoryItem

        MemoryItem.__table__.create(connection)
        for content, updated_at in rows:
            connection.execute(
                text(
                    "INSERT INTO memory_items "
                    "(scope, entity_type, entity_id, memory_type, content, source, "
                    "confidence, vector_status, metadata_json, created_at, updated_at) "
                    "VALUES ('user', 'user', 'default', 'preference', :content, "
                    "'user_explicit', 1.0, 'pending', '{}', :ts, :ts)"
                ),
                {"content": content, "ts": updated_at},
            )

    # category_aliases
    from app.db.models import CategoryAlias

    CategoryAlias.__table__.create(connection, checkfirst=True)
    _add_column_if_missing(
        connection, "category_aliases", "confirmed", "BOOLEAN NOT NULL DEFAULT 1"
    )
    _add_column_if_missing(
        connection,
        "category_aliases",
        "created_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )
    _add_column_if_missing(
        connection,
        "category_aliases",
        "updated_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )

    # mcp_query_cache
    from app.db.models import McpQueryCache

    McpQueryCache.__table__.create(connection, checkfirst=True)
    _add_column_if_missing(
        connection, "mcp_query_cache", "operation", "VARCHAR(64) NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "mcp_query_cache", "data_through", "VARCHAR(32) NOT NULL DEFAULT ''"
    )
    _add_column_if_missing(
        connection, "mcp_query_cache", "payload", "JSON NOT NULL DEFAULT '{}'"
    )
    _add_column_if_missing(
        connection,
        "mcp_query_cache",
        "created_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )
    _add_column_if_missing(
        connection,
        "mcp_query_cache",
        "updated_at",
        "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'",
    )

    # copy_drafts（商品文案历史记录表，兼容 SQLite 与 PostgreSQL）
    from app.db.models import CopyDraft

    CopyDraft.__table__.create(connection, checkfirst=True)


def _dialect_column_def(dialect_name: str, definition: str) -> str:
    if dialect_name != "postgresql":
        return definition
    pg_def = definition
    pg_def = pg_def.replace(
        "DATETIME NOT NULL DEFAULT '",
        "TIMESTAMP NOT NULL DEFAULT TIMESTAMP '",
    )
    pg_def = pg_def.replace("DATETIME", "TIMESTAMP")
    pg_def = pg_def.replace(
        "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE"
    )
    pg_def = pg_def.replace(
        "BOOLEAN NOT NULL DEFAULT 1", "BOOLEAN NOT NULL DEFAULT TRUE"
    )
    pg_def = pg_def.replace(
        "JSON NOT NULL DEFAULT '{}'", "JSON NOT NULL DEFAULT '{}'::json"
    )
    pg_def = pg_def.replace(
        "JSON NOT NULL DEFAULT '[]'", "JSON NOT NULL DEFAULT '[]'::json"
    )
    return pg_def


def _table_columns(connection: Connection, table_name: str) -> set[str]:
    if connection.dialect.name == "sqlite":
        return {
            row[1]
            for row in connection.execute(text(f"PRAGMA table_info({table_name})")).all()
        }
    inspector = inspect(connection)
    if not inspector.has_table(table_name):
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


def _add_column_if_missing(
    connection: Connection, table_name: str, column_name: str, definition: str
) -> None:
    existing_columns = _table_columns(connection, table_name)
    if existing_columns and column_name not in existing_columns:
        dialect_name = connection.dialect.name
        col_def = _dialect_column_def(dialect_name, definition)
        if dialect_name == "postgresql":
            connection.execute(
                text(
                    f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {column_name} {col_def}"
                )
            )
        else:
            connection.execute(
                text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {col_def}")
            )
