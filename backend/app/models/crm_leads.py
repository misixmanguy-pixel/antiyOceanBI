"""Unified leads, CRM orders (first + renewal), CAPI dispatch logs, and CRM sync state."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UnifiedLead(Base):
    __tablename__ = "unified_leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    external_lead_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    channel_source: Mapped[str] = mapped_column(
        String(32),
        default="feiyu",
        nullable=False,
    )  # feiyu | douyin_im | cs_saas | wecom
    clue_id: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    click_id: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    advertiser_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ad_accounts.id"), nullable=True, index=True)
    platform_project_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    platform_promotion_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    material_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)

    # 客户关联键（脱敏展示 + 哈希索引）
    customer_id: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    contact_masked: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    contact_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)

    # 客服承接与漏斗阶段字段
    cs_agent_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    cs_agent_name: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_ai_handled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    first_response_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_opened: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_valid_lead: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_wecom_added: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    intention_level: Mapped[str] = mapped_column(String(24), default="normal", nullable=False)  # low | normal | high

    lead_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_lead_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    wecom_added_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("owner_user_id", "external_lead_id", name="uq_lead_owner_ext"),)


class CrmOrder(Base):
    __tablename__ = "crm_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    external_order_id: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    contact_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    material_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ad_accounts.id"), nullable=True, index=True)
    attribution_type: Mapped[str] = mapped_column(
        String(24),
        default="paid",
        nullable=False,
    )  # paid (历史投过钱的素材) | organic (自然流) | unattributed (未归因)
    lead_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    buy_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount_yuan: Mapped[float] = mapped_column(Float, nullable=False)
    is_first_order: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("owner_user_id", "external_order_id", name="uq_order_owner_ext"),)


class CapiEventLog(Base):
    __tablename__ = "capi_event_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("unified_leads.id"), nullable=True, index=True)
    dedup_key: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    target_channel: Mapped[str] = mapped_column(String(32), default="EVENT_MANAGER", nullable=False)  # FEIYU | EVENT_MANAGER
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)  # consult_clue | wechat | pay | valid_clue
    click_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    clue_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    value_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="DRY_RUN", nullable=False)  # DRY_RUN | LIVE
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)  # pending | dry_run | success | failed
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_request_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CrmSyncState(Base):
    __tablename__ = "crm_sync_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_order_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
