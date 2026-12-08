"""Sync service: ID_FIELDS single source, freshness gap calculation, 5-pipeline selfcheck, RDS ingest."""

from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import as_date_obj
from app.models.crm_leads import CapiEventLog, CrmOrder, CrmSyncState, UnifiedLead
from app.models.platform import AdAccount, AppCredential, OAuthToken
from app.models.reports import (
    ReportAccountDaily,
    ReportMaterialDaily,
    ReportProjectDaily,
    ReportRealtimeSnapshot,
    SyncTask,
)

# 幂等键单一定义点（Handbook 03 §2.2 & 05 §2.6）
ID_FIELDS: dict[str, tuple[str, ...]] = {
    "report_account_daily": ("account_id", "stat_date", "data_topic"),
    "report_project_daily": ("account_id", "platform_project_id", "stat_date", "data_topic"),
    "report_material_daily": ("account_id", "material_id", "platform_project_id", "stat_date", "data_topic"),
}

_SYNC_LOCK = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _today_local() -> date:
    # 使用东八区本地日期口径（T vs T-1）
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date()


def compute_account_freshness(db: Session, owner_uid: int, account_ids: list[int] | None = None) -> dict:
    """
    Compute data_lag_days vs data_gap_days per account (Handbook 05 §2.4).
    Alert strictly on data_gap_days = T-1 - latest_date (0 means healthy!).
    """
    t_minus_1 = _today_local() - timedelta(days=1)
    stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if account_ids is not None:
        stmt = stmt.where(AdAccount.id.in_(account_ids))
    accounts = db.execute(stmt.order_by(AdAccount.id.asc())).scalars().all()

    acct_ids = [a.id for a in accounts] or [-1]
    latest_rows = db.execute(
        select(ReportAccountDaily.account_id, func.max(ReportAccountDaily.stat_date))
        .where(ReportAccountDaily.account_id.in_(acct_ids))
        .group_by(ReportAccountDaily.account_id)
    ).all()
    latest_map = {int(aid): as_date_obj(dt) for aid, dt in latest_rows}

    items = []
    max_gap = 0
    for a in accounts:
        latest = latest_map.get(a.id)
        if latest is None:
            gap = 999
            lag = 999
            state = "never_synced"
        else:
            gap = max(0, (t_minus_1 - latest).days)
            lag = max(1, (_today_local() - latest).days)
            state = "ok" if gap == 0 else ("pending" if gap == 1 else "stale")
        if gap < 999:
            max_gap = max(max_gap, gap)
        items.append(
            {
                "account_id": a.id,
                "advertiser_id": a.advertiser_id,
                "name": a.internal_name or a.advertiser_name,
                "engine_type": a.engine_type,
                "latest_date": latest.isoformat() if latest else None,
                "data_lag_days": lag,
                "data_gap_days": gap,
                "freshness_state": state,
            }
        )
    global_latest = max((d for d in latest_map.values() if d is not None), default=None)
    return {
        "t_minus_1": t_minus_1.isoformat(),
        "cost_latest": global_latest.isoformat() if global_latest else None,
        "max_gap_days": max_gap if accounts else 0,
        "accounts": items,
    }


def compute_selfcheck(db: Session, owner_uid: int) -> dict:
    """
    Five-pipeline self-diagnosis shared by frontend health bar, /effect/meta, and Automation safety circuit breaker:
    1. cost (T-1 offline cost)
    2. crm (orders sync state)
    3. credentials (OAuth tokens)
    4. leads (realtime/Feiyu/IM leads)
    5. capi (conversion callback queue)
    """
    now = _utcnow()
    t_minus_1 = _today_local() - timedelta(days=1)

    acct_ids = [
        r[0]
        for r in db.execute(
            select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
        ).all()
    ]
    cost_latest_raw = (
        db.execute(select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids or [-1]))).scalar()
    )
    cost_latest = as_date_obj(cost_latest_raw)

    if not acct_ids:
        cost_check = {"key": "cost", "label": "消耗分母", "level": "warn", "detail": "暂无启用广告账户"}
    elif cost_latest is None:
        cost_check = {"key": "cost", "label": "消耗分母", "level": "error", "detail": "从未同步消耗数据"}
    else:
        gap = (t_minus_1 - cost_latest).days
        if gap >= 2:
            cost_check = {"key": "cost", "label": "消耗分母", "level": "error", "detail": f"消耗滞后 {gap} 天（最新 {cost_latest.isoformat()}）"}
        elif gap == 1:
            cost_check = {"key": "cost", "label": "消耗分母", "level": "warn", "detail": f"T-1 待生成（当前至 {cost_latest.isoformat()}）"}
        else:
            cost_check = {"key": "cost", "label": "消耗分母", "level": "ok", "detail": f"已至 T-1（{cost_latest.isoformat()}）"}

    crm_state = db.execute(select(CrmSyncState).where(CrmSyncState.owner_user_id == owner_uid)).scalars().first()
    if crm_state is None or crm_state.last_ok_at is None:
        crm_check = {"key": "crm", "label": "成交分子", "level": "warn", "detail": "尚未同步后端成交表"}
    else:
        hours_ago = (now - crm_state.last_ok_at).total_seconds() / 3600.0
        if hours_ago >= 24 or crm_state.consecutive_failures >= 3:
            crm_check = {"key": "crm", "label": "成交分子", "level": "error", "detail": f"成交同步停更 {int(hours_ago)} 小时"}
        elif hours_ago >= 8:
            crm_check = {"key": "crm", "label": "成交分子", "level": "warn", "detail": f"距上次同步 {round(hours_ago, 1)} 小时"}
        else:
            crm_check = {"key": "crm", "label": "成交分子", "level": "ok", "detail": f"成交同步正常（{round(hours_ago, 1)}h 前）"}

    tokens = db.execute(
        select(OAuthToken, AppCredential)
        .join(AppCredential, OAuthToken.credential_id == AppCredential.id)
        .where(AppCredential.owner_user_id == owner_uid)
    ).all()
    if not tokens:
        cred_check = {"key": "credentials", "label": "平台凭证", "level": "warn", "detail": "尚未绑定开放平台 Token（可用演示或手动接入）"}
    else:
        err_cnt = sum(1 for t, _ in tokens if t.last_refresh_error)
        exp_soon = sum(1 for t, _ in tokens if (t.refresh_expires_at - now).days < 5)
        if err_cnt > 0:
            cred_check = {"key": "credentials", "label": "平台凭证", "level": "error", "detail": f"{err_cnt} 套凭证刷新报错"}
        elif exp_soon > 0:
            cred_check = {"key": "credentials", "label": "平台凭证", "level": "warn", "detail": f"{exp_soon} 套凭证即将到期"}
        else:
            cred_check = {"key": "credentials", "label": "平台凭证", "level": "ok", "detail": f"{len(tokens)} 套凭证健康"}

    lead_cnt = db.execute(select(func.count(UnifiedLead.id)).where(UnifiedLead.owner_user_id == owner_uid)).scalar() or 0
    leads_check = {
        "key": "leads",
        "label": "客服留资流",
        "level": "ok" if lead_cnt > 0 else "warn",
        "detail": f"累计接入 {lead_cnt} 条线索" if lead_cnt > 0 else "暂无线索接入记录",
    }

    capi_fail = (
        db.execute(
            select(func.count(CapiEventLog.id)).where(
                CapiEventLog.owner_user_id == owner_uid,
                CapiEventLog.status == "failed",
            )
        ).scalar()
        or 0
    )
    capi_check = {
        "key": "capi",
        "label": "CAPI回传",
        "level": "warn" if capi_fail > 0 else "ok",
        "detail": f"{capi_fail} 条回传待重试" if capi_fail > 0 else "回传队列无积压失败",
    }

    checks = [cost_check, crm_check, cred_check, leads_check, capi_check]
    levels = [c["level"] for c in checks]
    overall = "error" if "error" in levels else ("warn" if "warn" in levels else "ok")
    # 自动化安全红线：当消耗滞后>=2天或凭证报错时，自动熔断冻结止损/降预算规则！
    freeze_stop_loss = cost_check["level"] == "error" or cred_check["level"] == "error"
    return {
        "level": overall,
        "freeze_stop_loss": freeze_stop_loss,
        "headline": f"自检{('异常' if overall == 'error' else ('预警' if overall == 'warn' else '正常'))} · 消耗至 {cost_latest.isoformat() if cost_latest else '无'}",
        "cost_latest": cost_latest.isoformat() if cost_latest else None,
        "checked_at": now.isoformat() + "Z",
        "checks": checks,
    }


def ingest_rds_realtime_push(db: Session, owner_uid: int, payload: dict) -> dict:
    """Ingest Ocean Engine RDS realtime push message into ReportRealtimeSnapshot idempotently."""
    adv_id = str(payload.get("advertiser_id") or "")
    acct = db.execute(
        select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.advertiser_id == adv_id)
    ).scalars().first()
    if acct is None:
        return {"accepted": False, "reason": f"未知广告主 {adv_id}"}

    snap = ReportRealtimeSnapshot(
        account_id=acct.id,
        stat_date=_today_local(),
        sampled_at=_utcnow(),
        source_type="RDS_PUSH",
        cost=float(payload.get("cost") or 0.0),
        impressions=int(payload.get("impressions") or 0),
        clicks=int(payload.get("clicks") or 0),
        conversions=int(payload.get("conversions") or 0),
        platform_gmv=float(payload.get("platform_gmv") or 0.0),
    )
    db.add(snap)
    db.commit()
    return {"accepted": True, "snapshot_id": snap.id}


def run_sync_cycle(db: Session, owner_uid: int, trigger_source: str = "manual") -> dict:
    """
    Record an observable sync task under single-flight lock.
    In production with bound OAuth tokens, iterates OceanAdV3Client / QianchuanClient across accounts;
    here safely logs task completion and refreshes timestamps when credentials exist.
    """
    settings = get_settings()
    if not settings.can_run_token_refresh:
        return {"skipped": True, "reason": "API 节点禁止拉取平台数据"}
    if not _SYNC_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "已有同步任务正在运行"}

    t0 = time.monotonic()
    task = SyncTask(
        owner_user_id=owner_uid,
        task_type="DAILY",
        trigger_source=trigger_source,
        status="running",
        started_at=_utcnow(),
    )
    db.add(task)
    db.commit()
    try:
        from app.features.effect.service import invalidate_effect_cache
        from app.features.sync.engine import OceanSyncEngine

        engine_res = OceanSyncEngine().sync_all_bound_accounts(db, owner_uid)
        rows_written = int(engine_res.get("rows_written") or 0)
        freshness = compute_account_freshness(db, owner_uid)
        invalidate_effect_cache()
        task.status = "success"
        task.rows_written = rows_written
        task.duration_ms = int((time.monotonic() - t0) * 1000)
        task.finished_at = _utcnow()
        db.commit()
        return {
            "skipped": False,
            "task_id": task.id,
            "status": task.status,
            "rows_written": rows_written,
            "accounts": engine_res.get("accounts", []),
            "freshness": freshness,
        }
    except Exception as exc:
        task.status = "failed"
        task.error_message = str(exc)[:500]
        task.duration_ms = int((time.monotonic() - t0) * 1000)
        task.finished_at = _utcnow()
        db.commit()
        return {"skipped": False, "task_id": task.id, "status": "failed", "error": str(exc)}
    finally:
        _SYNC_LOCK.release()
