"""Unified advertising objects: projects, promotions, and cross-account creative materials."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AdProject(Base):
    __tablename__ = "ad_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    platform_project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    engine_type: Mapped[str] = mapped_column(String(24), default="AD_V3", nullable=False)
    delivery_mode: Mapped[str] = mapped_column(
        String(32),
        default="STANDARD",
    )  # STANDARD | UBL | ALL_IN_ONE (全域) | CHENGFANG (乘方)
    status: Mapped[str] = mapped_column(String(32), default="ENABLE", nullable=False)
    daily_budget_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    target_roi: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("account_id", "platform_project_id", name="uq_adproj_acct_pid"),)


class AdPromotion(Base):
    __tablename__ = "ad_promotions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    ad_project_id: Mapped[int | None] = mapped_column(ForeignKey("ad_projects.id"), nullable=True, index=True)
    platform_promotion_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ENABLE", nullable=False)
    learning_status: Mapped[str] = mapped_column(String(32), default="DEFAULT", nullable=False)
    budget_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    bid_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    target_roi: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("account_id", "platform_promotion_id", name="uq_adpromo_acct_pid"),)


class CreativeMaterial(Base):
    __tablename__ = "creative_materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    material_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    material_md5: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    media_type: Mapped[str] = mapped_column(String(24), default="VIDEO", nullable=False)  # VIDEO | LIVE | IMAGE
    cover_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    preview_url: Mapped[str] = mapped_column(Text, default="", nullable=False)
    douyin_item_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    director: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    editor: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    actor: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    manual_tag: Mapped[str] = mapped_column(String(40), default="", nullable=False)  # 值得复制 / 不算爆款
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("owner_user_id", "material_id", name="uq_mat_owner_mid"),)
