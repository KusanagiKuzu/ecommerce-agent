import re
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.auth.dependencies import get_current_user
from app.db.models import McpConnection
from app.db.session import begin_immediate
from app.deps import get_db
from app.integrations.mcp_client import McpClient, ToolCall, listed_tools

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


class CapabilityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tool: str = Field(min_length=1, max_length=255)
    argument_map: dict[str, str] | None = None
    field_mapping: dict[str, str] | None = None
    timeout: float | None = Field(default=None, gt=0, le=300)


class McpSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    endpoint: str = Field(min_length=8, max_length=2048)
    transport: str = Field(default="streamable_http", pattern=r"^(streamable_http|sse)$")
    api_key: SecretStr | None = Field(default=None, max_length=4000)
    headers: dict[str, str] | None = None
    priority: int | None = Field(default=None, gt=0, le=1000000)
    capabilities: dict[str, CapabilityConfig] | None = Field(default=None, max_length=64)
    enabled: bool = True
    market_source: bool | None = None

    @field_validator("endpoint")
    @classmethod
    def check_endpoint(cls, value):
        try:
            url = urlsplit(value)
            if (
                url.scheme in {"https", "http"}
                and url.hostname
                and not url.username
                and not url.password
                and not url.fragment
                and not any(c.isspace() for c in value)
                and (url.port is None or 1 <= url.port <= 65535)
            ):
                return value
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
    retain_auth = previous is not None and previous.endpoint == body.endpoint
    retain_usage = retain_auth and previous.transport == body.transport
    market_source = (
        body.market_source
        if body.market_source is not None
        else (previous.market_source if retain_usage else False)
    )
    api_key = body.api_key.get_secret_value() if body.api_key is not None else None
    return {
        **body.model_dump(
            exclude={"api_key", "headers", "market_source", "priority", "capabilities"}
        ),
        "api_key": api_key
        if api_key is not None
        else (previous.api_key if retain_auth else ""),
        "headers": body.headers
        if body.headers is not None
        else (previous.headers if retain_auth else {}),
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
    return {
        "id": row.id,
        "name": row.name,
        "endpoint": row.endpoint,
        "transport": row.transport,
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
            for key in ("endpoint", "transport", "api_key", "headers", "capabilities")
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
def create_connection(body: McpSettings, db=Depends(get_db)):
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


@router.put("/{connection_id}")
def update_connection(connection_id: int, body: McpSettings, db=Depends(get_db)):
    return save_connection(db, body, connection_id)


@router.delete("/{connection_id}", status_code=204)
def delete_connection(connection_id: int, db=Depends(get_db)):
    begin_immediate(db)
    db.delete(get_connection(db, connection_id))
    db.commit()


async def test_client(connection):
    async with McpClient(connection).session(25) as session:
        tools = await listed_tools(session)
    names = {tool.name for tool in tools}
    missing = [
        f"{name} → {mapping['tool']}"
        for name, mapping in connection.capabilities.items()
        if mapping["tool"] not in names
    ]
    return {
        "tools": [
            tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in tools
        ],
        "missing_mappings": missing,
    }


@router.post("/test")
async def test_draft(
    body: McpSettings, connection_id: int | None = None, db=Depends(get_db)
):
    previous = get_connection(db, connection_id) if connection_id is not None else None
    record = SimpleNamespace(**connection_fields(body, previous))
    db.rollback()
    return await test_client(record)


@router.post("/{connection_id}/test")
async def test_saved(connection_id: int, db=Depends(get_db)):
    row = get_connection(db, connection_id)
    db.expunge(row)
    db.rollback()
    return await test_client(row)


@router.post("/{connection_id}/tools/call")
async def call_tool(connection_id: int, body: ToolCall, db=Depends(get_db)):
    row = get_connection(db, connection_id)
    if not row.enabled:
        raise HTTPException(409, "请先启用这个 MCP 连接")
    client = McpClient(row)
    db.rollback()
    async with client.session() as session:
        result = await session.call_tool(body.tool, body.arguments)
    return result.model_dump(by_alias=True, exclude_none=True, mode="json")
