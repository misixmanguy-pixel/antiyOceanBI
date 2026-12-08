"""Automation safety rules engine enforcing 5 redlines (Dry-Run, Unhealthy Freeze, Cooldown/Cap, Dual Snapshot, Kill Switch)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.sync.service import compute_selfcheck
from app.models.ads import AdPromotion
from app.models.automation import AutomationActionLog, AutomationGlobalConfig, AutomationRule
from app.models.crm_leads import UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportAccountDaily

STOP_LOSS_ACTIONS = {"PAUSE", "DECREASE_BUDGET"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_or_create_global_config(db: Session, owner_uid: int) -> AutomationGlobalConfig:
    cfg = db.execute(
        select(AutomationGlobalConfig).where(AutomationGlobalConfig.owner_user_id == owner_uid)
    ).scalars().first()
    if cfg is None:
        cfg = AutomationGlobalConfig(owner_user_id=owner_uid)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _compare(val: float, op: str, threshold: float) -> bool:
    if op == "GT":
        return val > threshold
    if op == "GTE":
        return val >= threshold
    if op == "LT":
        return val < threshold
    if op == "LTE":
        return val <= threshold
    return False


def evaluate_automation_rules(
    db: Session,
    owner_uid: int,
    *,
    force_selfcheck_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Evaluate all enabled automation rules against account/promotion/lead metrics.
    Enforces 5 mandatory safety redlines:
    1. Kill Switch: blocks all non-Dry-Run writes.
    2. Selfcheck circuit-breaker: if freeze_stop_loss is True and cfg.freeze_on_selfcheck_unhealthy is True,
       blocks PAUSE and DECREASE_BUDGET executions (status='blocked_unhealthy').
    3. Daily op limit & cooldown minutes per rule/target.
    4. Default DRY_RUN logs suggested actions without executing platform writes.
    5. Dual snapshots (before_snapshot_json & after_snapshot_json) saved on every log.
    """
    now = _utcnow()
    cfg = get_or_create_global_config(db, owner_uid)
    selfcheck = force_selfcheck_override if force_selfcheck_override is not None else compute_selfcheck(db, owner_uid)
    unhealthy_freeze = bool(cfg.freeze_on_selfcheck_unhealthy and selfcheck.get("freeze_stop_loss"))

    rules = db.execute(
        select(AutomationRule)
        .where(AutomationRule.owner_user_id == owner_uid, AutomationRule.is_enabled.is_(True))
        .order_by(AutomationRule.id.asc())
    ).scalars().all()

    accounts = db.execute(
        select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    ).scalars().all()
    acct_map = {a.id: a for a in accounts}

    # Aggregate last-7-days cost and valid leads per account
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=7)

    cost_rows = db.execute(
        select(ReportAccountDaily.account_id, func.coalesce(func.sum(ReportAccountDaily.cost), 0.0))
        .where(
            ReportAccountDaily.account_id.in_(list(acct_map.keys()) or [-1]),
            ReportAccountDaily.stat_date >= start_dt,
        )
        .group_by(ReportAccountDaily.account_id)
    ).all()
    cost_by_acct = {int(aid): float(c) for aid, c in cost_rows}

    lead_rows = db.execute(
        select(
            UnifiedLead.account_id,
            func.count(UnifiedLead.id).filter(UnifiedLead.is_valid_lead.is_(True)),
            func.count(UnifiedLead.id).filter(UnifiedLead.is_wecom_added.is_(True)),
        )
        .where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(list(acct_map.keys()) or [-1]),
            UnifiedLead.lead_date >= start_dt,
        )
        .group_by(UnifiedLead.account_id)
    ).all()
    leads_by_acct = {int(aid): (int(vl), int(wc)) for aid, vl, wc in lead_rows if aid is not None}

    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    generated_logs: list[dict[str, Any]] = []

    for rule in rules:
        rule.last_evaluated_at = now
        for aid, acct in acct_map.items():
            if rule.engine_type != "ALL" and rule.engine_type != acct.engine_type:
                continue

            acct_cost = cost_by_acct.get(aid, 0.0)
            if acct_cost < rule.min_cost_guard:
                continue

            vl_cnt, wc_cnt = leads_by_acct.get(aid, (0, 0))
            metric_val = 0.0
            if rule.metric_name == "cost_no_valid_lead":
                metric_val = acct_cost if vl_cnt == 0 else (acct_cost / max(1, vl_cnt))
            elif rule.metric_name == "valid_lead_cost":
                if vl_cnt <= 0:
                    metric_val = acct_cost
                else:
                    metric_val = acct_cost / vl_cnt
            elif rule.metric_name == "wecom_cost":
                metric_val = acct_cost / max(1, wc_cnt)
            else:
                metric_val = acct_cost

            if not _compare(metric_val, rule.operator, rule.threshold_value):
                continue

            # Target promotion snapshot (or account level fallback)
            promo = db.execute(
                select(AdPromotion).where(AdPromotion.account_id == aid).order_by(AdPromotion.id.asc())
            ).scalars().first()
            target_id = promo.platform_promotion_id if promo else acct.advertiser_id
            target_name = promo.name if promo else (acct.internal_name or acct.advertiser_name)
            before_snap = {
                "status": promo.status if promo else ("ENABLE" if acct.is_enabled else "DISABLE"),
                "budget_yuan": promo.daily_budget_yuan if hasattr(promo, "daily_budget_yuan") else (promo.budget_yuan if promo else 0.0),
                "target_roi": promo.target_roi if promo else None,
            }
            after_snap = dict(before_snap)
            if rule.action_type == "PAUSE":
                after_snap["status"] = "DISABLE"
            elif rule.action_type == "INCREASE_BUDGET":
                after_snap["budget_yuan"] = round(float(before_snap["budget_yuan"]) * (1.0 + rule.action_param_pct / 100.0), 2)
            elif rule.action_type == "DECREASE_BUDGET":
                after_snap["budget_yuan"] = round(float(before_snap["budget_yuan"]) * (1.0 - rule.action_param_pct / 100.0), 2)

            # Check cooldown & daily ops cap
            cooldown_since = now - timedelta(minutes=rule.cooldown_minutes)
            recent_hit = db.execute(
                select(func.count(AutomationActionLog.id)).where(
                    AutomationActionLog.rule_id == rule.id,
                    AutomationActionLog.account_id == aid,
                    AutomationActionLog.created_at >= cooldown_since,
                )
            ).scalar() or 0

            daily_ops = db.execute(
                select(func.count(AutomationActionLog.id)).where(
                    AutomationActionLog.account_id == aid,
                    AutomationActionLog.status == "executed",
                    AutomationActionLog.created_at >= today_start,
                )
            ).scalar() or 0

            status = "dry_run"
            executed_at = None
            if rule.execution_mode == "DRY_RUN":
                status = "dry_run"
            elif cfg.kill_switch_enabled:
                status = "blocked_kill_switch"
            elif unhealthy_freeze and rule.action_type in STOP_LOSS_ACTIONS:
                status = "blocked_unhealthy"
            elif recent_hit > 0 or daily_ops >= cfg.max_daily_ops_per_account:
                status = "blocked_rate_limit"
            elif rule.execution_mode == "APPROVAL":
                status = "pending_approval"
            elif rule.execution_mode == "AUTO":
                status = "executed"
                executed_at = now
                if promo:
                    promo.status = after_snap["status"]
                    promo.budget_yuan = after_snap["budget_yuan"]

            reason = {
                "metric": rule.metric_name,
                "observed_value": round(metric_val, 2),
                "operator": rule.operator,
                "threshold": rule.threshold_value,
                "window_cost": round(acct_cost, 2),
                "valid_leads": vl_cnt,
                "wecom_added": wc_cnt,
                "selfcheck_level": selfcheck.get("level"),
            }
            log = AutomationActionLog(
                owner_user_id=owner_uid,
                rule_id=rule.id,
                account_id=aid,
                target_object_type=rule.target_scope,
                target_object_id=target_id,
                target_object_name=target_name,
                action_type=rule.action_type,
                mode=rule.execution_mode,
                status=status,
                before_snapshot_json=json.dumps(before_snap, ensure_ascii=False),
                after_snapshot_json=json.dumps(after_snap, ensure_ascii=False),
                reason_json=json.dumps(reason, ensure_ascii=False),
                platform_request_id="simulated-local" if status == "executed" else "",
                executed_at=executed_at,
            )
            db.add(log)
            db.flush()
            generated_logs.append(
                {
                    "log_id": log.id,
                    "rule_id": rule.id,
                    "account_id": aid,
                    "status": status,
                    "action_type": rule.action_type,
                    "reason": reason,
                }
            )

    db.commit()
    return {
        "kill_switch_enabled": cfg.kill_switch_enabled,
        "unhealthy_freeze": unhealthy_freeze,
        "selfcheck_level": selfcheck.get("level"),
        "evaluated_rules": len(rules),
        "generated_actions": len(generated_logs),
        "actions": generated_logs,
    }


def decide_action_log(db: Session, owner_uid: int, actor_id: int, log_id: int, approve: bool) -> dict[str, Any]:
    log = db.get(AutomationActionLog, log_id)
    if not log or log.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="调控记录不存在")
    if log.status != "pending_approval":
        raise HTTPException(status_code=400, detail=f"当前状态 {log.status} 不可审批")

    cfg = get_or_create_global_config(db, owner_uid)
    if approve:
        if cfg.kill_switch_enabled:
            raise HTTPException(status_code=409, detail="全局急停开关（Kill Switch）已开启，禁止执行写入操作")
        log.status = "executed"
        log.approved_by_user_id = actor_id
        log.executed_at = _utcnow()
        log.platform_request_id = "approved-exec"
    else:
        log.status = "rejected"
        log.approved_by_user_id = actor_id
    db.commit()
    return {"id": log.id, "status": log.status}
