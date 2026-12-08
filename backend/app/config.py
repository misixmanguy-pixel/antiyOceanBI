"""Centralized environment-driven configuration (zero hardcoded credentials or table IDs)."""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_EPHEMERAL_DEV_KEY = secrets.token_urlsafe(48)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # 运行角色：api（无状态，禁刷 token/禁定时任务）、worker（唯一 TokenKeeper + 同步 + 盯盘）、standalone（本地单进程开发调试）
    bi_role: Literal["api", "worker", "standalone"] = Field(
        default="standalone",
        description="Runtime process role; only 'worker' or 'standalone' may run TokenKeeper and background jobs.",
    )
    app_display_name: str = Field(
        default="antiyOceanBI 巨量全链路BI",
        description="System display name returned via meta/health endpoints.",
    )
    app_env: Literal["development", "test", "production"] = Field(
        default="development",
        description="Environment mode; production enforces explicit SECRET_KEY and disables ephemeral fallbacks.",
    )

    # 数据库与 Redis（默认从环境变量读取，绝不在代码里写死生产账号密码）
    database_url: str = Field(
        default="sqlite:///./antiy_ocean_dev.db",
        description="SQLAlchemy database URL (PostgreSQL recommended in Docker/prod; SQLite for local dev/smoke).",
    )
    redis_url: str = Field(
        default="",
        description="Redis URL for distributed single-flight TokenKeeper/sync locks; empty falls back to in-process lock.",
    )

    # 安全密钥与 JWT 周期（Handbook 12 §2 & §5）
    secret_key: str = Field(
        default="",
        description="Master secret for JWT signing and Fernet token encryption; MUST be >=32 chars in production.",
    )
    jwt_access_minutes: int = Field(default=30, ge=5, le=1440)
    jwt_refresh_days: int = Field(default=7, ge=1, le=90)

    # 首次启动管理员引导变量（仅当库内无任何管理员且显式传入时使用，代码本身不含任何默认密码）
    bootstrap_admin_email: str = Field(default="")
    bootstrap_admin_password: str = Field(default="")

    # 巨量/千川同步参数（Handbook 05 §8 & 14 §2.2）
    sync_daily_enabled: bool = Field(default=True)
    sync_daily_time: str = Field(default="07:30", description="Daily T-1 report sync schedule (HH:MM).")
    sync_check_interval_minutes: int = Field(default=60, ge=5)
    sync_backfill_days: int = Field(default=30, ge=1, le=180)
    sync_lookback_days: int = Field(default=3, ge=1, le=14, description="Overlap days per sync for platform restatement.")
    sync_stale_days: int = Field(default=2, ge=1, description="data_gap_days threshold to mark stale.")
    sync_pending_max_attempts: int = Field(default=20, ge=1)
    sync_active_days: int = Field(default=7, ge=1)
    sync_page_size: int = Field(
        default=100,
        ge=10,
        le=100,
        description="Ocean Engine v3 custom report max page_size is 100 (Handbook 14 §2.1).",
    )
    sync_retry_times: int = Field(default=2, ge=0, le=5)
    sync_retry_backoff_seconds: float = Field(default=1.5, ge=0.2)

    # Token 保活（Handbook 04 §3.2）
    token_keepalive_at: str = Field(default="06:00")
    token_refresh_ahead_seconds: int = Field(default=1800, ge=300)

    # 实时快照节流（Handbook 05 §3）
    realtime_ttl_seconds: int = Field(default=60, ge=10)
    realtime_min_interval_seconds: int = Field(default=30, ge=5)
    realtime_retention_hours: int = Field(default=72, ge=24)

    # 飞鱼 CRM AES-256-GCM 密钥（从环境变量注入）
    feiyu_aes_key: str = Field(default="")

    # 自动化投放五大安全红线参数
    automation_kill_switch_default: bool = Field(
        default=False,
        description="Initial kill switch flag when GlobalConfig row is first created.",
    )
    automation_freeze_on_unhealthy: bool = Field(
        default=True,
        description="Auto-freeze stop-loss/decrease-budget rules whenever selfcheck is unhealthy.",
    )
    automation_max_daily_ops_per_account: int = Field(default=30, ge=1, le=500)
    automation_max_daily_budget_delta_pct: float = Field(default=40.0, ge=1.0, le=200.0)

    # HTTP / CORS / Cookie
    cookie_secure: bool = Field(default=False)
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8002")

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, value: str, info) -> str:
        env = info.data.get("app_env", "development")
        cleaned = (value or "").strip()
        if not cleaned:
            if env == "production":
                raise ValueError("SECRET_KEY must be explicitly configured in production")
            return _EPHEMERAL_DEV_KEY
        if env == "production" and len(cleaned) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters in production")
        return cleaned

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def can_run_token_refresh(self) -> bool:
        """Only dedicated worker or local standalone process may rotate platform refresh tokens."""
        return self.bi_role in ("worker", "standalone")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
