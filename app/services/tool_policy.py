"""Assistant tool authorization. Persistent decisions are scoped to the authenticated user."""
import asyncio
import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import JSON, DateTime, String, Text, update
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base, McpConnection, utc_now


class PermissionRule(Base):
    __tablename__ = "tool_permission_rules"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64), index=True)
    scope: Mapped[str] = mapped_column(String(128))
    tool: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(String(12))


class Approval(Base):
    __tablename__ = "tool_approval_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64), index=True)
    conversation: Mapped[str] = mapped_column(String(128))
    tool: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    arguments_hash: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    preview: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), index=True)
    execution: Mapped[str] = mapped_column(String(20), default="not_started")
    suggestion: Mapped[str] = mapped_column(Text, default="")
    expires = mapped_column(DateTime, nullable=False)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


SENSITIVE = re.compile(r"password|cookie|secret|api.?key|authorization|access.?token|private.?key", re.I)
EXEC_FIELD = re.compile(r"^(?:bash|shell|cmd|command|powershell|script|executable|javascript|python_code)$", re.I)
DANGEROUS_NAME = re.compile(r"(?:^|[-_.])(?:bash|shell|powershell|exec|execute.command|delete|destroy)(?:$|[-_.])", re.I)
FINANCE = {"query_finance", "query_profit"}


COMMAND_LINE = re.compile(r"^\s*(?:bash|sh|zsh|cmd(?:\.exe)?|powershell(?:\.exe)?|pwsh)\s+(?:-|/)", re.I)


def forbidden(name, args):
    normalized = re.sub(r"([a-z])([A-Z])", r"\1_\2", name)
    if DANGEROUS_NAME.search(normalized):
        return True
    if isinstance(args, dict):
        return any((EXEC_FIELD.search(str(k)) or SENSITIVE.search(str(k))) and bool(v)
                   or (k in ("input", "args", "arguments") and isinstance(v, str) and COMMAND_LINE.match(v))
                   or forbidden("", v) for k, v in args.items())
    if isinstance(args, list):
        return any(forbidden("", v) for v in args)
    return False


def preview(args):
    # Only display bounded business selectors. Arbitrary payloads can contain secrets.
    safe = {"sku", "store", "days", "start_date", "end_date", "platform", "compare_ads", "limit", "maxItems", "actor", "actorId",
            "operation", "dataset", "datasetId", "field", "date", "watch_id", "max_credits"}
    fields = {k: str(v)[:120] for k, v in args.items() if k in safe and isinstance(v, (str, int))}
    hosts = set()

    def inspect(value):
        if isinstance(value, str) and value.startswith(("https://", "http://")):
            try:
                if host := urlsplit(value).hostname:
                    hosts.add(host[:120])
            except ValueError:
                pass
        elif isinstance(value, dict):
            for key, child in value.items():
                if not SENSITIVE.search(key):
                    inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)

    inspect(args)
    if hosts:
        fields["目标站点"] = ", ".join(sorted(hosts))[:250]
    fields["发送字段"] = ", ".join(args)[:250]
    return fields


def descriptor(connection, name, args, definition=None):
    selectors = {k: args[k] for k in ("operation", "actor", "actorId", "actor_id", "actorName")
                 if k in args} if connection else {}
    remote = connection is not None
    source = connection.name if remote else "本地经营工具"
    identity = digest([connection.id if remote else 0, name, selectors])
    version = digest([getattr(connection, "revision", ""), definition, 1])
    label = " · ".join([source, name, *map(str, selectors.values())])
    default = "ask" if remote or name in FINANCE or name in {"confirm_category_alias", "read_mcp_cache"} else "allow"
    schema = (definition or {}).get("inputSchema", {})
    required = schema.get("required", []) if isinstance(schema, dict) else []
    blocked = (forbidden(name, args) or any(forbidden(str(v), {}) for v in selectors.values())
               or any(EXEC_FIELD.fullmatch(str(k)) or SENSITIVE.search(str(k)) for k in required))
    reason = ("包含命令执行、敏感凭据或破坏性操作" if blocked else
              "将业务参数发送到外部服务，费用以服务报价为准" if remote else
              "读取商品成本及利润明细" if name in FINANCE else
              "写入本地类目映射" if name == "confirm_category_alias" else
              "读取已有 MCP 查询结果，不产生新查询费用" if name == "read_mcp_cache" else "读取本地经营记录")
    parent = digest([connection.id, name, {}]) if remote and selectors else None
    return dict(tool=identity, remote=remote, parent=parent, version=version, label=label,
                connection_id=connection.id if remote else None, revision=getattr(connection, "revision", None),
                default="deny" if blocked else default,
                reason=reason)


def rule_id(owner, scope, tool):
    return digest([owner, scope, tool])


def save_rule(db, owner, scope, item, decision):
    from app.db.session import dialect_insert
    values = dict(id=rule_id(owner, scope, item["tool"]), owner=owner, scope=scope,
                  tool=item["tool"], label=item["label"], version=item["version"], decision=decision)
    stmt = dialect_insert(db, PermissionRule).values(**values)
    db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={
        key: values[key] for key in ("decision", "version", "label")}))


@contextmanager
def execution(request_id):
    def mark(status):
        if request_id:
            with current.get().sessions() as db:
                db.execute(update(Approval).where(Approval.id == request_id).values(execution=status))
                db.commit()
    mark("started")
    try:
        yield
    except BaseException:
        mark("interrupted")
        raise
    else:
        mark("finished")


class PermissionDenied(ValueError):
    pass


@dataclass
class Turn:
    sessions: object
    owner: str
    conversation: str
    emit: object = None
    rejected: dict = field(default_factory=dict)
    dataset_grants: set = field(default_factory=set)
    remote_refusals: dict = field(default_factory=dict)


current = ContextVar("assistant_permission_turn", default=None)


@contextmanager
def permission_turn(sessions, owner, conversation, emit=None):
    token = current.set(Turn(sessions, owner, conversation, emit))
    try:
        yield
    finally:
        current.reset(token)


def evaluate(db, turn, item, args_hash):
    tool, version = item["tool"], item["version"]
    if item.get("remote"):
        conn = db.get(McpConnection, item["connection_id"])
        if not conn or not conn.enabled or conn.revision != item["revision"]:
            return "deny"
    preference = db.get(PermissionRule, rule_id(turn.owner, "*", tool))
    parent = db.get(PermissionRule, rule_id(turn.owner, "*", item["parent"])) if item.get("parent") else None
    scoped = db.get(PermissionRule, rule_id(turn.owner, digest([turn.conversation, args_hash]), tool))
    site_rules = []
    if item.get("remote"):
        for key in (tool, item.get("parent")):
            if key:
                site_rules.append(db.get(PermissionRule, rule_id("", "connection", key)))
    for rule in (preference, scoped, parent, *site_rules):
        if rule and rule.decision == "deny":
            return "deny"
    if item["default"] == "deny" or (tool, args_hash) in turn.rejected:
        return "deny"
    if any(r and r.decision == "ask" and r.version == version for r in site_rules):
        return "ask"
    for rule in (scoped, preference, *site_rules[:1]):
        if rule and rule.version == version and rule.decision != "default":
            return rule.decision
    return item["default"]


async def authorize(item, args, *, bundled=False):
    turn = current.get()
    if turn is None:
        return
    fingerprint = digest(args)
    with turn.sessions() as db:
        decision = evaluate(db, turn, item, fingerprint)
        if bundled:
            explicit = [db.get(PermissionRule, rule_id(owner, scope, item["tool"]))
                        for owner, scope in [(turn.owner, "*"), ("", "connection")]]
            bundled = all(not rule or rule.decision == "default" for rule in explicit)
        if decision == "allow" or (bundled and decision == "ask"):
            return
        if decision == "deny":
            raise PermissionDenied(turn.rejected.get((item["tool"], fingerprint)) or "权限规则已拒绝此次调用")
        if item.get("remote"):
            save_rule(db, turn.owner, "catalog", item, item["default"])
        request_id = str(uuid4())
        db.add(Approval(id=request_id, owner=turn.owner, conversation=turn.conversation,
                        tool=item["tool"], version=item["version"], arguments_hash=fingerprint,
                        label=item["label"], reason=item["reason"], preview=preview(args),
                        status="pending", expires=utc_now() + timedelta(minutes=5)))
        db.commit()
    if callable(turn.emit):
        turn.emit({"type": "approval_required", "id": request_id, "tool": item["label"]})
    try:
        while True:
            await asyncio.sleep(0.4)
            with turn.sessions() as db:
                row = db.get(Approval, request_id)
                if row.status == "allow" and evaluate(db, turn, item, fingerprint) != "deny":
                    row.status = "consumed"
                    db.commit()
                    return request_id
                if row.status != "pending" or utc_now() >= row.expires:
                    message = row.suggestion or "用户未授权此次工具调用"
                    turn.rejected[item["tool"], fingerprint] = message
                    raise PermissionDenied(message)
    finally:
        with turn.sessions() as db:
            db.execute(update(Approval).where(Approval.id == request_id,
                       Approval.status.in_(["pending", "allow"])).values(status="cancelled"))
            db.commit()
