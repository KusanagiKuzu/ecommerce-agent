from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = URL.create(
    "sqlite+pysqlite", database=str(PROJECT_ROOT / "electric_agent.db")
)


def load_env_file(path: Path, *, override: bool = False) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        if not key or (os.environ.get(key) and not override):
            continue

        os.environ[key] = _strip_optional_quotes(value.strip())


def _strip_optional_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _positive_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    text = raw.strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError:
        return default
    if value <= 0 or value != value or value in (float("inf"), float("-inf")):
        return default
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str | URL = DEFAULT_DATABASE_URL
    llm_provider: str = "deepseek"
    deepseek_key: str = field(default="", repr=False)
    deepseek_model: str = "deepseek-chat"
    deepseek_url: str = "https://api.deepseek.com"
    deepseek_timeout_seconds: float = 75.0
    redis_url: str = ""
    jwt_secret: str = field(default="electric-agent-dev-secret-change-in-production", repr=False)
    jwt_expire_hours: int = 24
    admin_username: str = "admin"
    admin_password: str = field(default="admin123", repr=False)
    daily_hour: int = 9
    scheduler_enabled: bool = True
    investigations_enabled: bool = True
    ad_reports_enabled: bool = True
    mcp_connect_timeout: float = 20.0
    mcp_read_timeout: float = 60.0
    mcp_session_timeout: float = 90.0
    mcp_trust_env: bool = False
    qwen_api_key: str = field(default="", repr=False)
    qwen_base_url: str = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1"
    qwen_vision_model: str = "qwen4-max"
    qwen_asr_model: str = "qwen3-asr-flash"

    rag_embedding_api_key: str = field(default="", repr=False)
    rag_embedding_provider: str = ""
    rag_embedding_model: str = ""
    rag_embedding_base_url: str = ""
    rag_vector_db_dir: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file(PROJECT_ROOT / ".env", override=False)
        if Path.cwd().resolve() != PROJECT_ROOT:
            load_env_file(Path.cwd() / ".env", override=False)

        database_url = os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL
        hour = int(os.environ.get("DAILY_REPORT_HOUR", "9"))
        if not 0 <= hour <= 23:
            raise ValueError("日报时间需在 0–23 点内")

        deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
        if not provider:
            provider = "deepseek" if deepseek_key else "missing"

        return cls(
            database_url=database_url,
            llm_provider=provider,
            deepseek_key=deepseek_key,
            rag_embedding_api_key=os.environ.get("RAG_EMBEDDING_API_KEY", "").strip(),
            rag_embedding_provider=os.environ.get("RAG_EMBEDDING_PROVIDER", "").strip(),
            rag_embedding_model=os.environ.get("RAG_EMBEDDING_MODEL", "").strip(),
            rag_embedding_base_url=os.environ.get("RAG_EMBEDDING_BASE_URL", "").strip(),
            rag_vector_db_dir=os.environ.get("RAG_VECTOR_DB_DIR", "").strip(),
            qwen_api_key=os.environ.get("QWEN_API_KEY", "").strip(),
            qwen_base_url=os.environ.get("QWEN_BASE_URL", "").strip() or cls.qwen_base_url,
            qwen_vision_model=os.environ.get("QWEN_VISION_MODEL", "").strip() or cls.qwen_vision_model,
            qwen_asr_model=os.environ.get("QWEN_ASR_MODEL", "").strip() or cls.qwen_asr_model,
            deepseek_model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat",
            deepseek_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
            or "https://api.deepseek.com",
            deepseek_timeout_seconds=float(os.environ.get("DEEPSEEK_TIMEOUT_SECONDS", "75")),
            redis_url=os.environ.get("REDIS_URL", "").strip(),
            jwt_secret=os.environ.get(
                "JWT_SECRET", "electric-agent-dev-secret-change-in-production"
            ),
            jwt_expire_hours=int(os.environ.get("JWT_EXPIRE_HOURS", "24")),
            admin_username=os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin",
            admin_password=os.environ.get("ADMIN_DEFAULT_PASSWORD", "admin123"),
            daily_hour=hour,
            scheduler_enabled=os.environ.get("SCHEDULER_ENABLED", "1").lower()
            not in {"0", "false"},
            investigations_enabled=os.environ.get("INVESTIGATIONS_ENABLED", "1").lower()
            in {"1", "true", "yes", "on"},
            ad_reports_enabled=os.environ.get("AD_REPORTS_ENABLED", "1").lower()
            in {"1", "true", "yes", "on"},
            mcp_connect_timeout=_positive_float_env("MCP_CONNECT_TIMEOUT", 20.0),
            mcp_read_timeout=_positive_float_env("MCP_READ_TIMEOUT", 60.0),
            mcp_session_timeout=_positive_float_env("MCP_SESSION_TIMEOUT", 90.0),
            mcp_trust_env=os.environ.get("MCP_TRUST_ENV", "").strip().lower()
            in {"1", "true", "yes", "on"},
        )
