"""Daily offline reports (T-1), realtime snapshots (T), and sync task observability models."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReportAccountDaily(Base):
    __tablename__ = "report_account_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    data_topic: Mapped[str] = mapped_column(String(48), default="BASIC_DATA", nullable=False)
    caliber_tag: Mapped[str] = mapped_column(
        String(32),
        default="ALL",
    )  # ALL | QIANCHUAN_OVERALL | QIANCHUAN_CHENGFANG
    cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conversions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_leads: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_gmv: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "stat_date", "data_topic", name="uq_rep_acct_date_topic"),
    )


class ReportProjectDaily(Base):
    __tablename__ = "report_project_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    platform_project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    data_topic: Mapped[str] = mapped_column(String(48), default="BASIC_DATA", nullable=False)
    cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conversions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_leads: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_gmv: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "platform_project_id", "stat_date", "data_topic", name="uq_rep_proj_daily"),
    )


class ReportMaterialDaily(Base):
    __tablename__ = "report_material_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    material_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    platform_project_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    data_topic: Mapped[str] = mapped_column(String(48), default="MATERIAL_DATA", nullable=False)
    cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    play_3s: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    play_over: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conversions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_leads: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_gmv: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    likes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shares: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "material_id",
            "platform_project_id",
            "stat_date",
            "data_topic",
            name="uq_rep_mat_daily",
        ),
    )


class ReportRealtimeSnapshot(Base):
    """Today (T) intraday snapshots; NEVER mix with offline T-1 daily tables (Handbook 05 §3)."""

    __tablename__ = "report_realtime_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("ad_accounts.id"), nullable=False, index=True)
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    sampled_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(24), default="POLL", nullable=False)  # POLL | RDS_PUSH
    cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conversions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    platform_gmv: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class SyncTask(Base):
    __tablename__ = "sync_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ad_accounts.id"), nullable=True, index=True)
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)  # DAILY | BACKFILL | REALTIME | CRM
    trigger_source: Mapped[str] = mapped_column(
        String(40),
        default="manual",
        nullable=False,
    )  # startup | daily | patrol | bind | manual | rds
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)  # pending | running | success | failed
    rows_written: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
