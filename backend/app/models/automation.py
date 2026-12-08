"""Automation rules, global safety guardrails (Kill Switch), and dual-snapshot action logs."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AutomationGlobalConfig(Base):
    __tablename__ = "automation_global_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    kill_switch_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    freeze_on_selfcheck_unhealthy: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_daily_ops_per_account: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    max_daily_budget_delta_pct: Mapped[float] = mapped_column(Float, default=40.0, nullable=False)
    updated_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class AutomationRule(Base):
    __tablename__ = "automation_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    engine_type: Mapped[str] = mapped_column(String(24), default="ALL", nullable=False)  # ALL | AD_V3 | QIANCHUAN
    target_scope: Mapped[str] = mapped_column(String(32), default="PROMOTION", nullable=False)  # PROMOTION | PROJECT | MATERIAL
    metric_name: Mapped[str] = mapped_column(
        String(48),
        default="cost_no_valid_lead",
        nullable=False,
    )  # cost_no_valid_lead | valid_lead_cost | wecom_cost | roi | quota_zero_cost
    operator: Mapped[str] = mapped_column(String(16), default="GT", nullable=False)  # GT | LT | GTE | LTE
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    min_cost_guard: Mapped[float] = mapped_column(Float, default=200.0, nullable=False)
    action_type: Mapped[str] = mapped_column(
        String(32),
        default="PAUSE",
        nullable=False,
    )  # PAUSE | INCREASE_BUDGET | DECREASE_BUDGET | ADJUST_ROI | CLEAN_MATERIAL
    action_param_pct: Mapped[float] = mapped_column(Float, default=15.0, nullable=False)
    # 铁律：默认 DRY_RUN，绝不默认开启自动真执行
    execution_mode: Mapped[str] = mapped_column(
        String(20),
        default="DRY_RUN",
        nullable=False,
    )  # DRY_RUN | APPROVAL | AUTO
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AutomationActionLog(Base):
    __tablename__ = "automation_action_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("automation_rules.id"), nullable=True, index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("ad_accounts.id"), nullable=True, index=True)
    target_object_type: Mapped[str] = mapped_column(String(32), default="PROMOTION", nullable=False)
    target_object_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    target_object_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="DRY_RUN", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        default="dry_run",
        nullable=False,
    )  # dry_run | pending_approval | executed | blocked_unhealthy | blocked_kill_switch | blocked_rate_limit | rejected
    before_snapshot_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    after_snapshot_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    reason_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    platform_request_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    approved_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
