"""Automation router (/api/v1/automation)."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.automation import service
from app.models.auth import User
from app.models.automation import AutomationActionLog, AutomationRule
from app.utils.guards import member_up
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/automation", tags=["automation"])


class GlobalConfigUpdate(BaseModel):
    kill_switch_enabled: bool | None = None
    freeze_on_selfcheck_unhealthy: bool | None = None
    max_daily_ops_per_account: int | None = Field(default=None, ge=1, le=500)
    max_daily_budget_delta_pct: float | None = Field(default=None, ge=1.0, le=200.0)


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    engine_type: str = Field(default="ALL", pattern="^(ALL|AD_V3|QIANCHUAN)$")
    target_scope: str = Field(default="PROMOTION", pattern="^(PROMOTION|PROJECT|MATERIAL)$")
    metric_name: str = Field(default="cost_no_valid_lead")
    operator: str = Field(default="GT", pattern="^(GT|LT|GTE|LTE)$")
    threshold_value: float
    min_cost_guard: float = Field(default=200.0, ge=0.0)
    action_type: str = Field(default="PAUSE", pattern="^(PAUSE|INCREASE_BUDGET|DECREASE_BUDGET|ADJUST_ROI|CLEAN_MATERIAL)$")
    action_param_pct: float = Field(default=15.0, ge=1.0, le=50.0)
    # 铁律：新建默认 DRY_RUN
    execution_mode: str = Field(default="DRY_RUN", pattern="^(DRY_RUN|APPROVAL|AUTO)$")
    cooldown_minutes: int = Field(default=90, ge=5, le=1440)


class RuleUpdate(BaseModel):
    name: str | None = None
    threshold_value: float | None = None
    execution_mode: str | None = Field(default=None, pattern="^(DRY_RUN|APPROVAL|AUTO)$")
    is_enabled: bool | None = None


@router.get("/config")
def get_config(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    cfg = service.get_or_create_global_config(db, data_uid(user))
    return {
        "kill_switch_enabled": cfg.kill_switch_enabled,
        "freeze_on_selfcheck_unhealthy": cfg.freeze_on_selfcheck_unhealthy,
        "max_daily_ops_per_account": cfg.max_daily_ops_per_account,
        "max_daily_budget_delta_pct": cfg.max_daily_budget_delta_pct,
        "updated_at": cfg.updated_at.isoformat() + "Z",
    }


@router.put("/config")
def update_config(req: GlobalConfigUpdate, user: User = Depends(member_up), db: Session = Depends(get_db)):
    cfg = service.get_or_create_global_config(db, data_uid(user))
    if req.kill_switch_enabled is not None:
        cfg.kill_switch_enabled = req.kill_switch_enabled
    if req.freeze_on_selfcheck_unhealthy is not None:
        cfg.freeze_on_selfcheck_unhealthy = req.freeze_on_selfcheck_unhealthy
    if req.max_daily_ops_per_account is not None:
        cfg.max_daily_ops_per_account = req.max_daily_ops_per_account
    if req.max_daily_budget_delta_pct is not None:
        cfg.max_daily_budget_delta_pct = req.max_daily_budget_delta_pct
    cfg.updated_by_user_id = user.id
    db.commit()
    db.refresh(cfg)
    return {
        "kill_switch_enabled": cfg.kill_switch_enabled,
        "freeze_on_selfcheck_unhealthy": cfg.freeze_on_selfcheck_unhealthy,
        "max_daily_ops_per_account": cfg.max_daily_ops_per_account,
        "max_daily_budget_delta_pct": cfg.max_daily_budget_delta_pct,
    }


@router.get("/rules")
def list_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(AutomationRule).where(AutomationRule.owner_user_id == data_uid(user)).order_by(AutomationRule.id.asc())
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "engine_type": r.engine_type,
                "target_scope": r.target_scope,
                "metric_name": r.metric_name,
                "operator": r.operator,
                "threshold_value": r.threshold_value,
                "min_cost_guard": r.min_cost_guard,
                "action_type": r.action_type,
                "action_param_pct": r.action_param_pct,
                "execution_mode": r.execution_mode,
                "cooldown_minutes": r.cooldown_minutes,
                "is_enabled": r.is_enabled,
                "last_evaluated_at": r.last_evaluated_at.isoformat() + "Z" if r.last_evaluated_at else None,
            }
            for r in rows
        ]
    }


@router.post("/rules")
def create_rule(req: RuleCreate, user: User = Depends(member_up), db: Session = Depends(get_db)):
    rule = AutomationRule(
        owner_user_id=data_uid(user),
        name=req.name.strip(),
        engine_type=req.engine_type,
        target_scope=req.target_scope,
        metric_name=req.metric_name,
        operator=req.operator,
        threshold_value=req.threshold_value,
        min_cost_guard=req.min_cost_guard,
        action_type=req.action_type,
        action_param_pct=req.action_param_pct,
        execution_mode=req.execution_mode,
        cooldown_minutes=req.cooldown_minutes,
        is_enabled=True,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return {"id": rule.id, "name": rule.name, "execution_mode": rule.execution_mode}


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: int, req: RuleUpdate, user: User = Depends(member_up), db: Session = Depends(get_db)):
    rule = db.get(AutomationRule, rule_id)
    if not rule or rule.owner_user_id != data_uid(user):
        raise HTTPException(status_code=404, detail="规则不存在")
    if req.name is not None:
        rule.name = req.name.strip()
    if req.threshold_value is not None:
        rule.threshold_value = req.threshold_value
    if req.execution_mode is not None:
        rule.execution_mode = req.execution_mode
    if req.is_enabled is not None:
        rule.is_enabled = req.is_enabled
    db.commit()
    return {"id": rule.id, "execution_mode": rule.execution_mode, "is_enabled": rule.is_enabled}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, user: User = Depends(member_up), db: Session = Depends(get_db)):
    rule = db.get(AutomationRule, rule_id)
    if not rule or rule.owner_user_id != data_uid(user):
        raise HTTPException(status_code=404, detail="规则不存在")
    # 审计日志永久保留，删除规则时仅解除外键关联（保留历史快照）
    for log in db.execute(select(AutomationActionLog).where(AutomationActionLog.rule_id == rule_id)).scalars().all():
        log.rule_id = None
    db.flush()
    db.delete(rule)
    db.commit()
    return {"ok": True}


@router.post("/evaluate")
def run_evaluation(user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.evaluate_automation_rules(db, data_uid(user))


@router.get("/logs")
def list_logs(
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(AutomationActionLog)
        .where(AutomationActionLog.owner_user_id == data_uid(user))
        .order_by(AutomationActionLog.id.desc())
        .limit(limit)
    ).scalars().all()
    return {
        "items": [
            {
                "id": l.id,
                "rule_id": l.rule_id,
                "account_id": l.account_id,
                "target_object_type": l.target_object_type,
                "target_object_id": l.target_object_id,
                "target_object_name": l.target_object_name,
                "action_type": l.action_type,
                "mode": l.mode,
                "status": l.status,
                "before_snapshot": json.loads(l.before_snapshot_json or "{}"),
                "after_snapshot": json.loads(l.after_snapshot_json or "{}"),
                "reason": json.loads(l.reason_json or "{}"),
                "platform_request_id": l.platform_request_id,
                "created_at": l.created_at.isoformat() + "Z",
                "executed_at": l.executed_at.isoformat() + "Z" if l.executed_at else None,
            }
            for l in rows
        ]
    }


@router.post("/logs/{log_id}/approve")
def approve_log(log_id: int, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.decide_action_log(db, data_uid(user), user.id, log_id, approve=True)


@router.post("/logs/{log_id}/reject")
def reject_log(log_id: int, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.decide_action_log(db, data_uid(user), user.id, log_id, approve=False)


class BatchBuildRequest(BaseModel):
    name: str = Field(default="跨户批量基建", min_length=1, max_length=120)
    engine_type: str = Field(default="AD_V3", pattern="^(AD_V3|QIANCHUAN)$")
    mode: Literal["DRY_RUN", "EXECUTE"] = "DRY_RUN"
    account_ids: list[int] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    daily_budget_yuan: float = Field(default=1000.0, ge=100.0, le=500000.0)
    bid_yuan: float = Field(default=55.0, ge=1.0, le=10000.0)
    target_roi: float | None = Field(default=None, ge=0.1, le=50.0)


@router.post("/batch/preview")
def batch_preview(req: BatchBuildRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.preview_batch_build(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        name=req.name,
        engine_type=req.engine_type,
        account_ids=req.account_ids,
        material_ids=req.material_ids,
        daily_budget_yuan=req.daily_budget_yuan,
        bid_yuan=req.bid_yuan,
        target_roi=req.target_roi,
    )


@router.post("/batch/execute")
def batch_execute(req: BatchBuildRequest, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.execute_batch_build(
        db,
        data_uid(user),
        actor_name=user.display_name or user.email,
        perm_scope=clamp_accounts(user),
        name=req.name,
        engine_type=req.engine_type,
        mode=req.mode,
        account_ids=req.account_ids,
        material_ids=req.material_ids,
        daily_budget_yuan=req.daily_budget_yuan,
        bid_yuan=req.bid_yuan,
        target_roi=req.target_roi,
    )


@router.get("/batch/tasks")
def batch_tasks(
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.list_batch_tasks(db, data_uid(user), limit=limit)
