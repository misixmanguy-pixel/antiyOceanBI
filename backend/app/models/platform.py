"""Platform credentials, OAuth tokens (single-writer rotation), projects, and ad accounts."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("owner_user_id", "name", name="uq_project_owner_name"),)


class AppCredential(Base):
    __tablename__ = "app_credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    platform_type: Mapped[str] = mapped_column(
        String(32),
        default="OCEAN_AD",
        nullable=False,
    )  # OCEAN_AD | QIANCHUAN | DOUYIN_OPEN | FEIYU
    app_id: Mapped[str] = mapped_column(String(64), nullable=False)
    app_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_verify_status: Mapped[str] = mapped_column(String(40), default="unverified", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    credential_id: Mapped[int] = mapped_column(ForeignKey("app_credentials.id"), nullable=False, index=True)
    subject_key: Mapped[str] = mapped_column(String(80), default="default", nullable=False)
    access_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    rotation_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_refresh_error: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("credential_id", "subject_key", name="uq_oauth_cred_subject"),)


class AdAccount(Base):
    __tablename__ = "ad_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("app_credentials.id"), nullable=True)
    advertiser_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    advertiser_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    engine_type: Mapped[str] = mapped_column(String(24), default="AD_V3", nullable=False)  # AD_V3 | QIANCHUAN
    internal_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    manager_name: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    balance_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    active_quota_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_quota_limit: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_balance_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("owner_user_id", "advertiser_id", name="uq_account_owner_adv"),)


class TokenKeepaliveConfig(Base):
    __tablename__ = "token_keepalive_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    auto_refresh_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    check_interval_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    access_refresh_ahead_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    refresh_token_ahead_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    max_retry_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_run_summary: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TokenRefreshLog(Base):
    __tablename__ = "token_refresh_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("app_credentials.id"), nullable=True)
    credential_name: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    platform_type: Mapped[str] = mapped_column(String(32), default="OCEAN_AD", nullable=False)
    trigger_source: Mapped[str] = mapped_column(String(32), default="scheduler", nullable=False)
    action: Mapped[str] = mapped_column(String(32), default="refreshed", nullable=False)
    rotation_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    message: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)

