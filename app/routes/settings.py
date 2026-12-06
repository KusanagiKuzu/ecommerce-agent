import os
import re
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.auth.dependencies import get_current_admin, get_current_user
from app.db.models import CategoryAlias, McpConnection, McpQueryCache
from app.db.session import begin_immediate
from app.deps import get_db
from app.integrations.mcp_client import (
    McpClient,
    McpError,
    ToolCall,
    ensure_stdio_tool_allowed,
    listed_tools,
)

router = APIRouter(
    prefix="/api/settings/mcp",
    tags=["MCP 对接"],
    dependencies=[Depends(get_current_user)],
)

RESERVED_HEADERS = {
    "accept",
    "connection",
    "content-length",
    "content-type",
    "host",
    "mcp-protocol-version",
    "mcp-session-id",
    "transfer-encoding",
}

STDIO_ALLOWED_COMMANDS = frozenset(
    {"npx", "uvx", "node", "python", "python3", "asklear-local"}
)
STDIO_FORBIDDEN_ARGS = frozenset({"-c", "-e", "--eval", "/c", "/k"})
STDIO_MAX_ARGS = 32
STDIO_MAX_ARG_LENGTH = 512
STDIO_MAX_ENV_ITEMS = 32
STDIO_MAX_ENV_VALUE_LENGTH = 2048
STDIO_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _normalize_stdio_command_name(command: str) -> str:
    base = os.path.basename(command.replace("\\", "/")).lower()
    for suffix in (".exe", ".cmd"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base


def _require_admin_for_stdio(transport: str, current_user) -> None:
    if transport == "stdio" and getattr(current_user, "role", None) != "admin":
        raise HTTPException(403, "仅管理员可配置、测试或调用 stdio MCP 连接")


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _mcp_error_diagnostic_response(exc: McpError) -> JSONResponse:
    if isinstance(exc.diagnostic, dict):
        diagnostic = dict(exc.diagnostic)
        diagnostic.setdefault(
            "error_code", getattr(exc, "error_code", None) or "mcp_connection_error"
        )
        diagnostic.setdefault("stage", getattr(exc, "stage", None) or "unknown")
        diagnostic.setdefault("http_status", None)
        diagnostic.setdefault("retry_count", 0)
        diagnostic.setdefault("hint", str(exc))
    else:
        hint = (
            exc.diagnostic
            if isinstance(exc.diagnostic, str) and exc.diagnostic
            else str(exc)
        )
        diagnostic = {
            "error_code": getattr(exc, "error_code", None) or "mcp_connection_error",
            "stage": getattr(exc, "stage", None) or "unknown",
            "http_status": None,
            "retry_count": 0,
            "hint": hint,
        }
    return JSONResponse(
        status_code=503,
        content={
            "ok": False,
            "detail": str(exc),
            "diagnostic": diagnostic,
        },
    )


class CapabilityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tool: str = Field(min_length=1, max_length=255)
    argument_map: dict[str, str] | None = None
    field_mapping: dict[str, str] | None = None
    timeout: float | None = Field(default=None, gt=0, le=300)


class McpSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    endpoint: str = Field(default="", max_length=2048)
    transport: str = Field(default="streamable_http", pattern=r"^(streamable_http|sse|stdio)$")
    command: str = Field(default="", max_length=256)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] | None = None
    api_key: SecretStr | None = Field(default=None, max_length=4000)
    headers: dict[str, str] | None = None
    priority: int | None = Field(default=None, gt=0, le=1000000)
    capabilities: dict[str, CapabilityConfig] | None = Field(default=None, max_length=64)
    enabled: bool = True
    market_source: bool | None = None

    @field_validator("args")
    @classmethod
    def check_args(cls, value):
        if len(value) > STDIO_MAX_ARGS:
            raise ValueError(f"args 最多允许 {STDIO_MAX_ARGS} 项")
        cleaned = []
        for item in value:
            if (
                not isinstance(item, str)
                or len(item) > STDIO_MAX_ARG_LENGTH
                or "\x00" in item
            ):
                raise ValueError(
                    f"args 每项必须为不超过 {STDIO_MAX_ARG_LENGTH} 字符且不含空字符的字符串"
                )
            cleaned.append(item)
        return cleaned

    @field_validator("env")
    @classmethod
    def check_env(cls, value):
        if value is None:
            return None
        if len(value) > STDIO_MAX_ENV_ITEMS:
            raise ValueError(f"env 最多允许 {STDIO_MAX_ENV_ITEMS} 个环境变量")
        cleaned = {}
        for key, content in value.items():
            if not isinstance(key, str) or not STDIO_ENV_KEY_RE.fullmatch(key):
                raise ValueError("env 键名需符合 ^[A-Za-z_][A-Za-z0-9_]{0,127}$")
            if (
                not isinstance(content, str)
                or len(content) > STDIO_MAX_ENV_VALUE_LENGTH
                or "\x00" in content
            ):
                raise ValueError(
                    f"env 值必须为不超过 {STDIO_MAX_ENV_VALUE_LENGTH} 字符且不含空字符的字符串"
                )
            cleaned[key] = content
        return cleaned

    @model_validator(mode="after")
    def check_transport_fields(self):
        if self.transport == "stdio":
            cmd = self.command.strip()
            if not cmd:
                raise ValueError("stdio 传输方式必须填写可执行命令（command）")
            if any(ord(c) < 32 or ord(c) == 127 for c in cmd):
                raise ValueError("command 不能包含换行符或控制字符")
            normalized = _normalize_stdio_command_name(cmd)
            if normalized not in STDIO_ALLOWED_COMMANDS:
                raise ValueError(
                    f"stdio command 不在允许的白名单中：{normalized or cmd}"
                )
            for arg in self.args:
                lowered = arg.strip().lower()
                if lowered in STDIO_FORBIDDEN_ARGS or lowered.startswith("--eval="):
                    raise ValueError(f"stdio args 禁止包含内联代码执行参数：{arg}")
            self.command = cmd
            return self
        value = self.endpoint
        try:
            url = urlsplit(value)
            if (
                len(value) >= 8
                and url.scheme in {"https", "http"}
                and url.hostname
                and not url.username
                and not url.password
                and not url.fragment
                and not any(c.isspace() for c in value)
                and (url.port is None or 1 <= url.port <= 65535)
            ):
                return self
        except ValueError:
            pass
        raise ValueError("填写 HTTP 或 HTTPS 的 MCP 服务地址，鉴权信息请填在单独字段")

    @field_validator("headers")
    @classmethod
    def check_headers(cls, value):
        if value is None:
            return None
        headers = {}
        for name, content in value.items():
            key = name.lower()
            if (
                not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name)
                or key in RESERVED_HEADERS
                or key in headers
                or not content.isascii()
                or any(ord(c) < 32 or ord(c) == 127 for c in content)
            ):
                raise ValueError("请求头名称或值无效，协议请求头由工作台管理")
            headers[key] = content
        return headers

    @field_validator("api_key")
    @classmethod
    def check_token(cls, value):
        if value is None:
            return None
        token = value.get_secret_value()
        if "\r" in token or "\n" in token:
            raise ValueError("Bearer 密钥必须填在同一行")
        token = re.sub(r"^Bearer[ \t]+", "", token.strip(), count=1, flags=re.IGNORECASE)
        if any(not 33 <= ord(c) <= 126 for c in token):
            raise ValueError("Bearer 密钥不能包含空格或非 ASCII 字符")
        return SecretStr(token)


class AutomationSettings(BaseModel):
    connection_id: int | None = None


def connection_fields(body, previous=None):
    if previous is None:
        retain_auth = False
    elif body.transport == "stdio":
        retain_auth = (
            previous.transport == "stdio"
            and getattr(previous, "command", "") == body.command
        )
    else:
        retain_auth = previous.transport != "stdio" and previous.endpoint == body.endpoint
    retain_usage = retain_auth and previous.transport == body.transport
    market_source = (
        body.market_source
        if body.market_source is not None
        else (previous.market_source if retain_usage else False)
    )
    api_key = body.api_key.get_secret_value() if body.api_key is not None else None
    return {
        **body.model_dump(
            exclude={"api_key", "headers", "env", "market_source", "priority", "capabilities"}
        ),
        "api_key": api_key
        if api_key is not None
        else (previous.api_key if retain_auth else ""),
        "headers": body.headers
        if body.headers is not None
        else (previous.headers if retain_auth else {}),
        "env": dict(body.env)
        if body.env is not None
        else (dict(getattr(previous, "env", None) or {}) if retain_auth else {}),
        "market_source": market_source,
        "priority": body.priority
        if body.priority is not None
        else previous.priority
        if previous
        else 10,
        "capabilities": (
            {
                name: mapping.model_dump(exclude_none=True)
                for name, mapping in body.capabilities.items()
            }
            if body.capabilities is not None
            else previous.capabilities
            if retain_usage
            else {}
        ),
    }


def connection_payload(row):
    env_map = getattr(row, "env", None) or {}
    return {
        "id": row.id,
        "name": row.name,
        "endpoint": row.endpoint,
        "transport": row.transport,
        "command": getattr(row, "command", "") or "",
        "args": list(getattr(row, "args", None) or []),
        "has_env": bool(env_map),
        "env_keys": sorted(env_map.keys()),
        "enabled": row.enabled,
        "market_source": row.market_source,
        "priority": row.priority,
        "capabilities": row.capabilities,
        "has_api_key": bool(row.api_key),
        "has_headers": bool(row.headers),
    }


def get_connection(db, connection_id):
    row = db.get(McpConnection, connection_id)
    if row is None:
        raise HTTPException(404, "MCP 连接不存在")
    return row


def save_connection(db, body, connection_id=None):
    begin_immediate(db)
    row = get_connection(db, connection_id) if connection_id is not None else None
    fields = connection_fields(body, row)
    if fields["market_source"]:
        other = update(McpConnection).where(McpConnection.market_source.is_(True))
        if row is not None:
            other = other.where(McpConnection.id != row.id)
        db.execute(other.values(market_source=False))
    if row is None:
        row = McpConnection(**fields, revision=uuid4().hex)
        db.add(row)
    else:
        if any(
            fields[key] != getattr(row, key)
            for key in (
                "endpoint",
                "transport",
                "command",
                "args",
                "env",
                "api_key",
                "headers",
                "capabilities",
            )
        ):
            row.revision = uuid4().hex
        for key, value in fields.items():
            setattr(row, key, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "MCP 服务名称已存在") from None
    return connection_payload(row)


@router.get("")
def list_connections(db=Depends(get_db)):
    return [
        connection_payload(row)
        for row in db.scalars(
            select(McpConnection).order_by(McpConnection.priority, McpConnection.id)
        )
    ]


@router.post("")
def create_connection(
    body: McpSettings,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    _require_admin_for_stdio(body.transport, current_user)
    return save_connection(db, body)


@router.put("/automation")
def configure_automation(body: AutomationSettings, db=Depends(get_db)):
    begin_immediate(db)
    row = get_connection(db, body.connection_id) if body.connection_id is not None else None
    if row is not None and not row.enabled:
        raise HTTPException(409, "请先启用该 MCP 连接")
    current = update(McpConnection).where(McpConnection.market_source.is_(True))
    if row is not None:
        current = current.where(McpConnection.id != row.id)
    db.execute(current.values(market_source=False))
    if row is not None:
        row.market_source = True
    db.commit()
    return {"connection_id": row.id if row is not None else None}


@router.get("/cache")
def get_mcp_cache(
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    total_entries = int(db.scalar(select(func.count(McpQueryCache.id))) or 0)
    by_dataset_rows = db.execute(
        select(McpQueryCache.dataset, func.count(McpQueryCache.id))
        .group_by(McpQueryCache.dataset)
        .order_by(func.count(McpQueryCache.id).desc(), McpQueryCache.dataset.asc())
    ).all()
    by_operation_rows = db.execute(
        select(McpQueryCache.operation, func.count(McpQueryCache.id))
        .group_by(McpQueryCache.operation)
        .order_by(func.count(McpQueryCache.id).desc(), McpQueryCache.operation.asc())
    ).all()
    latest_updated = db.scalar(select(func.max(McpQueryCache.updated_at)))
    latest_data_through = db.scalar(select(func.max(McpQueryCache.data_through)))
    recent_rows = db.scalars(
        select(McpQueryCache)
        .order_by(McpQueryCache.updated_at.desc(), McpQueryCache.id.desc())
        .limit(50)
    ).all()

    result = {
        "total_entries": total_entries,
        "by_dataset": {str(ds): int(cnt) for ds, cnt in by_dataset_rows},
        "by_operation": {str(op): int(cnt) for op, cnt in by_operation_rows},
        "latest_updated_at": latest_updated.isoformat() if latest_updated else None,
        "latest_data_through": latest_data_through,
        "items": [
            {
                "id": row.id,
                "dataset": row.dataset,
                "operation": row.operation,
                "data_through": row.data_through,
                "normalized_params_hash": row.normalized_params_hash,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
            for row in recent_rows
        ],
    }
    if hasattr(McpQueryCache, "hit_count"):
        hit_sum = db.scalar(select(func.coalesce(func.sum(McpQueryCache.hit_count), 0)))
        result["hit_count"] = int(hit_sum or 0)
    return result


@router.delete("/cache")
def clear_mcp_cache(
    dataset: str | None = None,
    db=Depends(get_db),
    current_user=Depends(get_current_admin),
):
    begin_immediate(db)
    stmt = delete(McpQueryCache)
    clean_dataset = (dataset or "").strip().lower()
    if clean_dataset:
        stmt = stmt.where(func.lower(McpQueryCache.dataset) == clean_dataset)
    res = db.execute(stmt)
    db.commit()
    return {"deleted": int(res.rowcount or 0)}


@router.get("/aliases")
def list_category_aliases(
    platform: str | None = None,
    q: str | None = None,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    stmt = select(CategoryAlias).order_by(
        CategoryAlias.created_at.desc(), CategoryAlias.id.desc()
    )
    clean_platform = (platform or "").strip().lower()
    if clean_platform:
        stmt = stmt.where(func.lower(CategoryAlias.platform) == clean_platform)
    clean_q = (q or "").strip()
    if clean_q:
        pattern = f"%{_escape_like(clean_q)}%"
        stmt = stmt.where(
            or_(
                CategoryAlias.user_term.ilike(pattern, escape="\\"),
                CategoryAlias.canonical_value.ilike(pattern, escape="\\"),
                CategoryAlias.field.ilike(pattern, escape="\\"),
            )
        )
    rows = db.scalars(stmt).all()
    return [
        {
            "id": row.id,
            "platform": row.platform,
            "user_term": row.user_term,
            "field": row.field,
            "canonical_value": row.canonical_value,
            "confirmed": bool(row.confirmed),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.delete("/aliases/{alias_id}")
def delete_category_alias(
    alias_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_admin),
):
    begin_immediate(db)
    row = db.get(CategoryAlias, alias_id)
    if row is None:
        db.rollback()
        raise HTTPException(404, "类目别名不存在")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": alias_id}


@router.put("/{connection_id}")
def update_connection(
    connection_id: int,
    body: McpSettings,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    existing = get_connection(db, connection_id)
    if existing.transport == "stdio" or body.transport == "stdio":
        _require_admin_for_stdio("stdio", current_user)
    return save_connection(db, body, connection_id)


@router.delete("/{connection_id}", status_code=204)
def delete_connection(
    connection_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    begin_immediate(db)
    row = get_connection(db, connection_id)
    _require_admin_for_stdio(row.transport, current_user)
    db.delete(row)
    db.commit()


async def test_client(connection):
    started = time.perf_counter()
    async with McpClient(connection).session(25) as session:
        tools = await listed_tools(session)
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    names = {tool.name for tool in tools}
    missing = [
        f"{name} → {mapping['tool']}"
        for name, mapping in connection.capabilities.items()
        if mapping["tool"] not in names
    ]
    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "tools": [
            tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in tools
        ],
        "missing_mappings": missing,
        "diagnostic": {
            "ok": True,
            "stage": "listed_tools",
            "transport": getattr(connection, "transport", ""),
            "tool_count": len(tools),
            "elapsed_ms": elapsed_ms,
        },
    }


@router.post("/test")
async def test_draft(
    body: McpSettings,
    connection_id: int | None = None,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    previous = get_connection(db, connection_id) if connection_id is not None else None
    if body.transport == "stdio" or (previous is not None and previous.transport == "stdio"):
        _require_admin_for_stdio("stdio", current_user)
    record = SimpleNamespace(**connection_fields(body, previous))
    db.rollback()
    try:
        return await test_client(record)
    except McpError as exc:
        return _mcp_error_diagnostic_response(exc)


@router.post("/{connection_id}/test")
async def test_saved(
    connection_id: int,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = get_connection(db, connection_id)
    _require_admin_for_stdio(row.transport, current_user)
    db.expunge(row)
    db.rollback()
    try:
        return await test_client(row)
    except McpError as exc:
        return _mcp_error_diagnostic_response(exc)


@router.post("/{connection_id}/tools/call")
async def call_tool(
    connection_id: int,
    body: ToolCall,
    db=Depends(get_db),
    current_user=Depends(get_current_user),
):
    row = get_connection(db, connection_id)
    _require_admin_for_stdio(row.transport, current_user)
    if not row.enabled:
        raise HTTPException(409, "请先启用这个 MCP 连接")
    if row.transport == "stdio":
        try:
            ensure_stdio_tool_allowed(body.tool)
        except McpError as exc:
            raise HTTPException(403, str(exc)) from None
    client = McpClient(row)
    db.rollback()
    blocked_reason: str | None = None
    async with client.session() as session:
        if row.transport == "stdio":
            remote_tools = await listed_tools(session)
            matched = next((t for t in remote_tools if t.name == body.tool), None)
            read_only_hint = (
                matched.annotations.readOnlyHint
                if matched is not None and matched.annotations
                else None
            )
            try:
                ensure_stdio_tool_allowed(body.tool, read_only_hint=read_only_hint)
            except McpError as exc:
                blocked_reason = str(exc)
        if blocked_reason is None:
            result = await session.call_tool(body.tool, body.arguments)
    if blocked_reason is not None:
        raise HTTPException(403, blocked_reason)
    return result.model_dump(by_alias=True, exclude_none=True, mode="json")
