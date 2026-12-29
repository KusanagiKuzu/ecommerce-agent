from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class WorkbenchItemCache(Base):
    __tablename__ = "workbench_item_cache"
    __table_args__ = (UniqueConstraint("platform", "product_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    product_id: Mapped[str] = mapped_column(String(128), index=True)
    last_list_title: Mapped[str | None] = mapped_column(Text)
    last_list_price: Mapped[float | None] = mapped_column(Float)
    detail_json: Mapped[dict | None] = mapped_column(JSON)
    detail_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviews_json: Mapped[dict | None] = mapped_column(JSON)
    reviews_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    vision_image_url: Mapped[str | None] = mapped_column(Text)
    vision_json: Mapped[dict | None] = mapped_column(JSON)
    vision_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


# ==================== 用户认证 ====================


class User(Base):
    """企业用户 —— 管理员预设账号，不开放自主注册。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(256))
    display_name: Mapped[str] = mapped_column(String(64), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")  # admin / user
    is_active: Mapped[bool] = mapped_column(default=True)
    feishu_open_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UserSkill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("owner", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16))
    definition: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)
    __mapper_args__ = {"version_id_col": revision}


class SkillRevision(Base):
    __tablename__ = "skill_versions"

    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class SkillPreference(Base):
    __tablename__ = "skill_preferences"

    owner: Mapped[str] = mapped_column(ForeignKey("users.username", ondelete="CASCADE"), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    auto_select: Mapped[bool]


# ==================== 经营监控与异常任务 ====================


class StoreDaily(Base):
    __tablename__ = "store_daily"
    __table_args__ = (UniqueConstraint("day", "store", "sku"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    store: Mapped[str] = mapped_column(String(100), index=True)
    sku: Mapped[str] = mapped_column(String(100), index=True)
    platform: Mapped[str | None] = mapped_column(String(32), nullable=True)
    units: Mapped[int | None]
    sales: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    product_cost: Mapped[Decimal | None] = mapped_column(Numeric(15, 2), nullable=True)
    ad_spend: Mapped[Decimal | None] = mapped_column(Numeric(15, 2), nullable=True)
    platform_fee: Mapped[Decimal | None] = mapped_column(Numeric(15, 2), nullable=True)
    logistics_fee: Mapped[Decimal | None] = mapped_column(Numeric(15, 2), nullable=True)
    refund_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2), nullable=True)
    visitors: Mapped[int | None]
    orders: Mapped[int | None]
    refunds: Mapped[int | None]
    stock: Mapped[int | None]
    review: Mapped[str | None] = mapped_column(Text)


class SkuMetricsDaily(Base):
    __tablename__ = "sku_metrics_daily"
    __table_args__ = (
        UniqueConstraint("store", "sku", "date", name="uq_metrics_daily_store_sku_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    store: Mapped[str] = mapped_column(String(100), default="", index=True)
    sku: Mapped[str] = mapped_column(String(128), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)


class AlertTask(Base):
    __tablename__ = "alert_tasks"
    __table_args__ = (
        UniqueConstraint("date", "store", "sku", "alert_type", name="uq_alert_date_store_sku_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    store: Mapped[str] = mapped_column(String(100), default="", index=True)
    sku: Mapped[str] = mapped_column(String(128), index=True)
    alert_type: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="medium")
    reason: Mapped[str] = mapped_column(String(512), default="")
    rule_context: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    agent_result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class StoreMembership(Base):
    """人工核对过的旧店名与平台。未授权的存量记录默认隔离。"""

    __tablename__ = "store_memberships"
    store: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    platform: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        UniqueConstraint("store", "date", "sku", "alert_type"),
        UniqueConstraint("store", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    store: Mapped[str] = mapped_column(String(100))
    platform: Mapped[str] = mapped_column(String(32))
    date: Mapped[date] = mapped_column(Date)
    sku: Mapped[str] = mapped_column(String(128))
    alert_type: Mapped[str] = mapped_column(String(64))
    owner: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    version: Mapped[int] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class EvidenceSnapshot(Base):
    __tablename__ = "evidence_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(["store", "investigation_id"], ["investigations.store", "investigations.id"]),
    )
    investigation_id: Mapped[int] = mapped_column(primary_key=True)
    store: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[int] = mapped_column()
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    severity: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(512))
    rule_context: Mapped[dict] = mapped_column(JSON)


class CaseEvent(Base):
    __tablename__ = "case_events"
    __table_args__ = (
        ForeignKeyConstraint(["store", "investigation_id"], ["investigations.store", "investigations.id"]),
    )
    investigation_id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    store: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class AdImport(Base):
    """预览时冻结解析结果，确认后保留每行的处理决定。"""

    __tablename__ = "ad_imports"
    __table_args__ = (UniqueConstraint("store", "platform", "id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    store: Mapped[str] = mapped_column(String(100))
    platform: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    rows: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)


class AdFact(Base):
    """模拟广告日报。相同业务键的最高修订号为当前值。"""

    __tablename__ = "ad_facts"
    __table_args__ = (
        ForeignKeyConstraint(["store", "platform", "batch_id"],
                             ["ad_imports.store", "ad_imports.platform", "ad_imports.id"]),
        UniqueConstraint("batch_id", "line"),
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36))
    line: Mapped[int] = mapped_column()
    store: Mapped[str] = mapped_column(String(100), index=True)
    platform: Mapped[str] = mapped_column(String(32))
    account: Mapped[str] = mapped_column(String(64))
    site: Mapped[str] = mapped_column(String(64))
    timezone: Mapped[str] = mapped_column(String(64))
    day: Mapped[date] = mapped_column(Date)
    campaign: Mapped[str] = mapped_column(String(64))
    ad_type: Mapped[str] = mapped_column(String(64))
    window_days: Mapped[int] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3))
    level: Mapped[str] = mapped_column(String(16))
    object_id: Mapped[str] = mapped_column(String(64))
    as_of: Mapped[datetime] = mapped_column(DateTime)
    spend: Mapped[Decimal] = mapped_column(Numeric(15, 2))
    attributed_sales: Mapped[Decimal] = mapped_column(Numeric(15, 2))
    clicks: Mapped[int] = mapped_column()
    orders: Mapped[int] = mapped_column()


class DailyReport(Base):
    __tablename__ = "daily_reports"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    summary: Mapped[str] = mapped_column(String(2048), default="")
    risk_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, default=0)
    report_data: Mapped[dict] = mapped_column(JSON, default=dict)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


# ==================== 市场商品动态 & 竞品监控 ====================


class Watch(Base):
    __tablename__ = "competitor_watches"
    __table_args__ = (UniqueConstraint("platform", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store: Mapped[str] = mapped_column(String(120), default="")
    product_type: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(180))
    platform: Mapped[str] = mapped_column(String(20))
    product_id: Mapped[str] = mapped_column(String(120))
    url: Mapped[str] = mapped_column(String(1000), default="")
    active: Mapped[bool] = mapped_column(default=True)
    last_error: Mapped[str | None] = mapped_column(String(500))


class WatchSnapshot(Base):
    __tablename__ = "competitor_snapshots"
    __table_args__ = (UniqueConstraint("watch_id", "source_ref"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(
        ForeignKey("competitor_watches.id", ondelete="CASCADE"), index=True
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    source: Mapped[str] = mapped_column(String(20))
    source_ref: Mapped[str | None] = mapped_column(String(150))
    data: Mapped[dict] = mapped_column(JSON)
    raw: Mapped[dict | None] = mapped_column(JSON)


class CollectionReview(Base):
    """本地采集接管记录。归档不发起采集或恢复监控。"""
    __tablename__ = "collection_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("competitor_watches.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    request_key: Mapped[str | None] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_by: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str | None] = mapped_column(String(32))


class ManualCollection(Base):
    """每个关注商品只允许一个未核实的手动采集。"""
    __tablename__ = "manual_collections"

    watch_id: Mapped[int] = mapped_column(
        ForeignKey("competitor_watches.id", ondelete="CASCADE"), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(32), unique=True)
    connection: Mapped[dict] = mapped_column(JSON)
    task_ref: Mapped[str | None] = mapped_column(Text)
    blocked: Mapped[bool] = mapped_column(default=False)


class WatchProductSearch(Base):
    __tablename__ = "competitor_product_searches"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    keyword: Mapped[str] = mapped_column(String(128))
    connection: Mapped[dict] = mapped_column(JSON)
    credits: Mapped[int]
    items: Mapped[list[dict] | None] = mapped_column(JSON)


class WatchPoll(Base):
    __tablename__ = "competitor_polls"

    day: Mapped[date] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(
        ForeignKey("competitor_watches.id", ondelete="CASCADE"), primary_key=True
    )
    credits: Mapped[int] = mapped_column(default=0)
    done: Mapped[bool] = mapped_column(default=False)
    claimed_at: Mapped[datetime | None]


class WatchProviderTask(Base):
    __tablename__ = "watch_provider_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ("day", "watch_id"),
            ("competitor_polls.day", "competitor_polls.watch_id"),
            ondelete="CASCADE",
        ),
    )

    day: Mapped[date] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(primary_key=True)
    connection: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON, default=dict)


# ==================== 市场趋势与商品开发研究 ====================


class Research(Base):
    __tablename__ = "research"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), default="default", index=True)
    kind: Mapped[str] = mapped_column(String(20), default="market")
    topic: Mapped[str] = mapped_column(String(180))
    # 市场趋势与推广报告（兼容历史 report_text 字段）
    report_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_distribution: Mapped[list] = mapped_column(JSON, default=list)
    report_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 商品开发洞察报告（与市场趋势报告独立存储，共享同一份研究证据）
    dev_report_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    dev_report_distribution: Mapped[list] = mapped_column(JSON, default=list)
    dev_report_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class Evidence(Base):
    __tablename__ = "research_evidence"
    __table_args__ = (UniqueConstraint("research_id", "request_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    research_id: Mapped[int] = mapped_column(
        ForeignKey("research.id", ondelete="CASCADE"), index=True
    )
    request_key: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(20))
    platform: Mapped[str] = mapped_column(String(20))
    request: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now)


# ==================== MCP 对接 ====================


class McpConnection(Base):
    __tablename__ = "mcp_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    endpoint: Mapped[str] = mapped_column(Text, default="")
    transport: Mapped[str] = mapped_column(String(24))
    command: Mapped[str] = mapped_column(String(256), default="")
    args: Mapped[list] = mapped_column(JSON, default=list)
    env: Mapped[dict] = mapped_column(JSON, default=dict)
    api_key: Mapped[str] = mapped_column(Text, default="")
    headers: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(default=True)
    priority: Mapped[int] = mapped_column(default=10, server_default="10")
    capabilities: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    market_source: Mapped[bool] = mapped_column(default=False)
    watch_daily_credits: Mapped[int] = mapped_column(default=0)
    revision: Mapped[str] = mapped_column(String(32))


# ==================== 业务知识库 (RAG) ====================


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    namespace: Mapped[str] = mapped_column(String(32), default="user", index=True)
    owner_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    source_key: Mapped[str] = mapped_column(String(255), default="", index=True)
    readonly: Mapped[bool] = mapped_column(default=False)
    index_status: Mapped[str] = mapped_column(String(32), default="pending")
    embedding_model: Mapped[str] = mapped_column(String(120), default="")
    indexed_at: Mapped[datetime | None] = mapped_column(default=None)
    file_type: Mapped[str] = mapped_column(String(32), default="file")
    source_url: Mapped[str] = mapped_column(String(1024), default="")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    vector_indexed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (UniqueConstraint("document_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    content: Mapped[str] = mapped_column(Text)


# ==================== 会话与长短期记忆 ====================


class ConversationSession(Base):
    """聊天会话正本。"""

    __tablename__ = "conversation_sessions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), default="default", index=True)
    title: Mapped[str] = mapped_column(String(256), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, index=True
    )


class ConversationMessage(Base):
    """聊天消息与工具调用摘要。"""

    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversation_sessions.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32), index=True)
    content: Mapped[str] = mapped_column(Text, default="")
    sources: Mapped[list] = mapped_column(JSON, default=list)
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    tool_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class ConversationContext(Base):
    """会话内多轮工作流上下文（报价确认、平台追问、文案草稿、研究上下文）。"""

    __tablename__ = "conversation_contexts"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversation_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class MemoryItem(Base):
    """长期记忆正本；向量库只保存它的可检索副本。"""

    __tablename__ = "memory_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), default="user", index=True)
    entity_type: Mapped[str] = mapped_column(String(64), default="user", index=True)
    entity_id: Mapped[str] = mapped_column(String(128), default="default", index=True)
    memory_type: Mapped[str] = mapped_column(String(64), default="preference", index=True)
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(64), default="user_explicit", index=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    vector_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, index=True
    )


class CategoryAlias(Base):
    """口语词/简称到平台标准类目字段与原值的同义词映射表。"""

    __tablename__ = "category_aliases"
    __table_args__ = (
        UniqueConstraint("platform", "user_term", name="uq_category_alias_platform_term"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    user_term: Mapped[str] = mapped_column(String(120), index=True)
    field: Mapped[str] = mapped_column(String(32))
    canonical_value: Mapped[str] = mapped_column(String(200))
    confirmed: Mapped[bool] = mapped_column(default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, index=True
    )


class McpQueryCache(Base):
    """KlearData 月度大盘只读查询本地快照缓存（仅缓存已结束自然月数据）。"""

    __tablename__ = "mcp_query_cache"
    __table_args__ = (
        UniqueConstraint(
            "dataset",
            "normalized_params_hash",
            "data_through",
            name="uq_mcp_query_cache_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset: Mapped[str] = mapped_column(String(64), index=True)
    operation: Mapped[str] = mapped_column(String(64), index=True)
    normalized_params_hash: Mapped[str] = mapped_column(String(64), index=True)
    data_through: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now
    )


class CopyDraft(Base):
    """商品文案生成历史记录表。"""

    __tablename__ = "copy_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), default="default", index=True)
    platform: Mapped[str] = mapped_column(String(32), default="通用")
    keywords: Mapped[str] = mapped_column(Text, default="")
    product: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(Text, default="")
    bullets: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    search_terms: Mapped[str] = mapped_column(Text, default="")
    quality_score: Mapped[dict] = mapped_column(JSON, default=dict)
    keyword_coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)


class BusinessPlan(Base):
    """每个成员在每条调查上拥有独立计划，步骤随计划版本原子提交。"""
    __tablename__ = "business_plans"
    __table_args__ = (UniqueConstraint("case_id", "owner_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("investigations.id"))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    owner: Mapped[str] = mapped_column(String(64))
    conversation: Mapped[str] = mapped_column(String(128))
    scope: Mapped[dict] = mapped_column(JSON)
    steps: Mapped[list] = mapped_column(JSON)
    version: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(24))
    wake_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    approval_id: Mapped[str] = mapped_column(String(36))


class PlanEvent(Base):
    __tablename__ = "business_plan_events"
    plan_id: Mapped[int] = mapped_column(ForeignKey("business_plans.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    detail: Mapped[dict] = mapped_column(JSON)


class ReportRead(Base):
    """计划归属单一发起人。阅读回执绑定不可变的复查事件，不推进计划版本。"""
    __tablename__ = "business_report_reads"
    __table_args__ = (ForeignKeyConstraint(
        ["plan_id", "version"], ["business_plan_events.plan_id", "business_plan_events.version"],
        ondelete="CASCADE",
    ),)
    plan_id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime)
