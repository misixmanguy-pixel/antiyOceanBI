"""Operation history timeline, cross-account batch build tasks, and LLM config models."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OperationHistory(Base):
    __tablename__ = "operation_histories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ad_accounts.id"), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(
        String(32),
        default="PLATFORM_MANUAL",
        nullable=False,
    )  # PLATFORM_MANUAL | AUTOMATION_ENGINE | BATCH_BUILDER
    operator_name: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), default="PROMOTION", nullable=False)
    object_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    detail_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    operated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class BatchBuildTask(Base):
    __tablename__ = "batch_build_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    engine_type: Mapped[str] = mapped_column(String(24), default="AD_V3", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="DRY_RUN", nullable=False)  # DRY_RUN | EXECUTE
    account_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    material_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    quota_check_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    planned_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="dry_run", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class LlmConfig(Base):
    __tablename__ = "llm_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    api_key_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
