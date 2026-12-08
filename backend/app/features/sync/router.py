"""Sync, Reports Overview, Realtime, Health, and System Selfcheck routers."""

from __future__ import annotations

import subprocess
import time
from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import as_date_str, get_db
from app.features.sync import service as sync_service
from app.models.auth import User
from app.models.automation import AutomationGlobalConfig
from app.models.crm_leads import UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportAccountDaily, ReportRealtimeSnapshot, SyncTask
from app.utils.guards import admin_only, member_up, require_token_writer
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user
from app.version import APP_VERSION

_BOOT_TIME = time.monotonic()


def _resolve_git_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL, text=True)
        return out.strip()
    except Exception:
        return "unknown"


_GIT_COMMIT = _resolve_git_commit()

system_router = APIRouter(prefix="/api/v1", tags=["system"])
sync_router = APIRouter(prefix="/api/v1/sync", tags=["sync"])
reports_router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@system_router.get("/health")
def health(db: Session = Depends(get_db)):
    settings = get_settings()
    cfg = db.execute(select(AutomationGlobalConfig).order_by(AutomationGlobalConfig.id.asc())).scalars().first()
    return {
        "status": "ok",
        "version": APP_VERSION,
        "commit": _GIT_COMMIT,
        "bi_role": settings.bi_role,
        "app_name": settings.app_display_name,
        "uptime_seconds": int(time.monotonic() - _BOOT_TIME),
        "kill_switch_enabled": bool(cfg.kill_switch_enabled) if cfg else False,
    }


@system_router.get("/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"ready": True}


@system_router.get("/system/selfcheck")
def get_selfcheck(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return sync_service.compute_selfcheck(db, data_uid(user))


@system_router.post("/system/selfcheck/run", dependencies=[Depends(require_token_writer)])
def run_selfcheck(user: User = Depends(member_up), db: Session = Depends(get_db)):
    return sync_service.compute_selfcheck(db, data_uid(user))


@system_router.get("/system/info")
def system_info(_admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    settings = get_settings()
    return {
        "version": APP_VERSION,
        "commit": _GIT_COMMIT,
        "bi_role": settings.bi_role,
        "app_env": settings.app_env,
        "sync_page_size": settings.sync_page_size,
        "sync_lookback_days": settings.sync_lookback_days,
        "id_fields": sync_service.ID_FIELDS,
        "db_dialect": db.bind.dialect.name if db.bind else "unknown",
    }


@sync_router.get("")
def list_sync_tasks(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    rows = db.execute(
        select(SyncTask).where(SyncTask.owner_user_id == owner_uid).order_by(SyncTask.id.desc()).limit(100)
    ).scalars().all()
    return {
        "items": [
            {
                "id": t.id,
                "account_id": t.account_id,
                "task_type": t.task_type,
                "trigger_source": t.trigger_source,
                "status": t.status,
                "rows_written": t.rows_written,
                "duration_ms": t.duration_ms,
                "error_message": t.error_message,
                "started_at": t.started_at.isoformat() + "Z",
                "finished_at": t.finished_at.isoformat() + "Z" if t.finished_at else None,
            }
            for t in rows
        ]
    }


@sync_router.get("/freshness")
def sync_freshness(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user)
    return sync_service.compute_account_freshness(db, owner_uid, acct_scope)


@sync_router.post("/run-now", dependencies=[Depends(require_token_writer)])
def run_sync_now(user: User = Depends(member_up), db: Session = Depends(get_db)):
    return sync_service.run_sync_cycle(db, data_uid(user), trigger_source="manual")


@sync_router.post("/rds-push")
def receive_rds_push(payload: dict, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return sync_service.ingest_rds_realtime_push(db, data_uid(user), payload)


@reports_router.get("/overview")
def reports_overview(
    days: int = Query(default=7, ge=1, le=90),
    accounts: list[int] | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, accounts)
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if acct_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(acct_scope))
    acct_rows = db.execute(acct_stmt).scalars().all()
    acct_ids = [a.id for a in acct_rows] or [-1]
    engine_map = {a.id: a.engine_type for a in acct_rows}

    latest_str = as_date_str(
        db.execute(select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids))).scalar()
    )
    if not latest_str:
        return {
            "cost_latest": None,
            "summary": {"cost": 0.0, "impressions": 0, "clicks": 0, "ctr": None, "valid_leads": 0, "valid_lead_cost": None, "platform_gmv": 0.0},
            "trend": [],
            "engine_breakdown": [],
            "realtime_today": None,
        }

    end_dt = sync_service.as_date_obj(latest_str)
    start_dt = end_dt - timedelta(days=days - 1)

    daily_rows = db.execute(
        select(ReportAccountDaily)
        .where(
            ReportAccountDaily.account_id.in_(acct_ids),
            ReportAccountDaily.stat_date >= start_dt,
            ReportAccountDaily.stat_date <= end_dt,
        )
        .order_by(ReportAccountDaily.stat_date.asc())
    ).scalars().all()

    total_cost = 0.0
    total_imp = 0
    total_clk = 0
    total_gmv = 0.0
    by_day: dict[str, dict] = {}
    by_engine: dict[str, dict] = {}

    for r in daily_rows:
        d_str = r.stat_date.isoformat()
        day_item = by_day.setdefault(d_str, {"date": d_str, "cost": 0.0, "impressions": 0, "clicks": 0, "platform_gmv": 0.0, "valid_leads": 0})
        day_item["cost"] = round(day_item["cost"] + r.cost, 2)
        day_item["impressions"] += r.impressions
        day_item["clicks"] += r.clicks
        day_item["platform_gmv"] = round(day_item["platform_gmv"] + r.platform_gmv, 2)

        eng = engine_map.get(r.account_id, "AD_V3")
        eng_item = by_engine.setdefault(eng, {"engine_type": eng, "cost": 0.0, "impressions": 0, "clicks": 0, "platform_gmv": 0.0})
        eng_item["cost"] = round(eng_item["cost"] + r.cost, 2)
        eng_item["impressions"] += r.impressions
        eng_item["clicks"] += r.clicks
        eng_item["platform_gmv"] = round(eng_item["platform_gmv"] + r.platform_gmv, 2)

        total_cost += r.cost
        total_imp += r.impressions
        total_clk += r.clicks
        total_gmv += r.platform_gmv

    lead_rows = db.execute(
        select(UnifiedLead.lead_date, func.count(UnifiedLead.id))
        .where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(acct_ids),
            UnifiedLead.lead_date >= start_dt,
            UnifiedLead.lead_date <= end_dt,
            UnifiedLead.is_valid_lead.is_(True),
        )
        .group_by(UnifiedLead.lead_date)
    ).all()
    total_valid_leads = 0
    for ld, cnt in lead_rows:
        cnt_i = int(cnt)
        total_valid_leads += cnt_i
        ld_str = as_date_str(ld)
        if ld_str and ld_str in by_day:
            by_day[ld_str]["valid_leads"] += cnt_i

    # T 日实时快照（单独查询、严禁与 T-1 离线混加，Handbook 05 §3）
    today_dt = sync_service._today_local()
    rt_latest_time = db.execute(
        select(func.max(ReportRealtimeSnapshot.sampled_at)).where(
            ReportRealtimeSnapshot.account_id.in_(acct_ids),
            ReportRealtimeSnapshot.stat_date == today_dt,
        )
    ).scalar()
    realtime_today = None
    if rt_latest_time is not None:
        rt_rows = db.execute(
            select(ReportRealtimeSnapshot).where(
                ReportRealtimeSnapshot.account_id.in_(acct_ids),
                ReportRealtimeSnapshot.stat_date == today_dt,
            )
        ).scalars().all()
        # 取每个账户最新一条快照
        latest_per_acct: dict[int, ReportRealtimeSnapshot] = {}
        for snap in rt_rows:
            prev = latest_per_acct.get(snap.account_id)
            if prev is None or snap.sampled_at > prev.sampled_at:
                latest_per_acct[snap.account_id] = snap
        rt_cost = sum(s.cost for s in latest_per_acct.values())
        rt_imp = sum(s.impressions for s in latest_per_acct.values())
        rt_clk = sum(s.clicks for s in latest_per_acct.values())
        rt_gmv = sum(s.platform_gmv for s in latest_per_acct.values())
        realtime_today = {
            "stat_date": today_dt.isoformat(),
            "sampled_at": rt_latest_time.isoformat() + "Z",
            "caliber_note": "今日实时(T) · 不含隔日有效留资与后端成交",
            "cost": round(rt_cost, 2),
            "impressions": rt_imp,
            "clicks": rt_clk,
            "ctr": round(rt_clk / rt_imp, 4) if rt_imp > 0 else None,
            "platform_gmv": round(rt_gmv, 2),
        }

    return {
        "cost_latest": latest_str,
        "window": {"start": start_dt.isoformat(), "end": end_dt.isoformat(), "days": days},
        "summary": {
            "cost": round(total_cost, 2),
            "impressions": total_imp,
            "clicks": total_clk,
            "ctr": round(total_clk / total_imp, 4) if total_imp > 0 else None,
            "cpc": round(total_cost / total_clk, 2) if total_clk > 0 else None,
            "valid_leads": total_valid_leads,
            "valid_lead_cost": round(total_cost / total_valid_leads, 2) if total_valid_leads > 0 else None,
            "platform_gmv": round(total_gmv, 2),
        },
        "trend": list(by_day.values()),
        "engine_breakdown": list(by_engine.values()),
        "realtime_today": realtime_today,
    }


@reports_router.get("/realtime")
def reports_realtime(
    accounts: list[int] | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, accounts)
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if acct_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(acct_scope))
    acct_rows = db.execute(acct_stmt).scalars().all()
    acct_ids = [a.id for a in acct_rows] or [-1]
    acct_map = {a.id: a for a in acct_rows}

    latest_date_str = as_date_str(
        db.execute(select(func.max(ReportRealtimeSnapshot.stat_date)).where(ReportRealtimeSnapshot.account_id.in_(acct_ids))).scalar()
    )
    if not latest_date_str:
        return {"stat_date": None, "is_fallback_snapshot": False, "items": [], "total": None}

    target_date = sync_service.as_date_obj(latest_date_str)
    today_dt = sync_service._today_local()
    snaps = db.execute(
        select(ReportRealtimeSnapshot)
        .where(ReportRealtimeSnapshot.account_id.in_(acct_ids), ReportRealtimeSnapshot.stat_date == target_date)
        .order_by(ReportRealtimeSnapshot.sampled_at.asc())
    ).scalars().all()

    latest_per_acct: dict[int, ReportRealtimeSnapshot] = {}
    for s in snaps:
        latest_per_acct[s.account_id] = s

    items = []
    tot_cost = 0.0
    tot_imp = 0
    tot_clk = 0
    tot_gmv = 0.0
    for aid, s in latest_per_acct.items():
        a = acct_map.get(aid)
        tot_cost += s.cost
        tot_imp += s.impressions
        tot_clk += s.clicks
        tot_gmv += s.platform_gmv
        items.append(
            {
                "account_id": aid,
                "account_name": (a.internal_name or a.advertiser_name) if a else str(aid),
                "engine_type": a.engine_type if a else "AD_V3",
                "sampled_at": s.sampled_at.isoformat() + "Z",
                "cost": round(s.cost, 2),
                "impressions": s.impressions,
                "clicks": s.clicks,
                "ctr": round(s.clicks / s.impressions, 4) if s.impressions > 0 else None,
                "conversions": s.conversions,
                "platform_gmv": round(s.platform_gmv, 2),
            }
        )
    return {
        "stat_date": latest_date_str,
        "is_fallback_snapshot": target_date != today_dt,
        "items": items,
        "total": {
            "cost": round(tot_cost, 2),
            "impressions": tot_imp,
            "clicks": tot_clk,
            "ctr": round(tot_clk / tot_imp, 4) if tot_imp > 0 else None,
            "platform_gmv": round(tot_gmv, 2),
        },
    }
