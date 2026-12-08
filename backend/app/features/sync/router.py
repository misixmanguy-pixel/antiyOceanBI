"""Sync, Reports Overview, Realtime, Health, and System Selfcheck routers."""

from __future__ import annotations

import math
import subprocess
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import as_date_str, get_db
from app.features.sync import service as sync_service
from app.models.ads import CreativeMaterial
from app.models.auth import User
from app.models.automation import AutomationGlobalConfig
from app.models.crm_leads import CrmOrder, UnifiedLead
from app.models.platform import AdAccount, Project
from app.models.reports import ReportAccountDaily, ReportMaterialDaily, ReportRealtimeSnapshot, SyncTask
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


def _pivot_bucket(dt: Any, granularity: str) -> str:
    d_obj = sync_service.as_date_obj(dt)
    if d_obj is None:
        return "unknown"
    if granularity == "day":
        return d_obj.isoformat()
    if granularity == "week":
        iso = d_obj.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if granularity == "month":
        return d_obj.strftime("%Y-%m")
    return "全部汇总"


@reports_router.get("/pivot")
def reports_pivot(
    granularity: str = Query(default="day", pattern="^(day|week|month|total)$"),
    row_dim: str = Query(default="account", pattern="^(account|project|engine|director|material)$"),
    metric: str = Query(default="cost", pattern="^(cost|impressions|clicks|valid_leads|conversions|platform_gmv|first_amount)$"),
    days: int = Query(default=30, ge=1, le=365),
    accounts: list[int] | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, accounts)
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if acct_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(acct_scope))
    acct_rows = db.execute(acct_stmt.order_by(AdAccount.id.asc())).scalars().all()
    acct_ids = [a.id for a in acct_rows] or [-1]
    acct_map = {a.id: a for a in acct_rows}
    proj_map = {
        p.id: p.name
        for p in db.execute(select(Project).where(Project.owner_user_id == owner_uid)).scalars().all()
    }

    latest_str = as_date_str(
        db.execute(select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids))).scalar()
    )
    if not latest_str:
        return {
            "granularity": granularity,
            "row_dim": row_dim,
            "metric": metric,
            "window": {"start": None, "end": None, "days": 0},
            "columns": [],
            "rows": [],
            "grand_total": 0.0,
            "mom_warning": None,
        }

    end_dt = sync_service.as_date_obj(latest_str)
    start_dt = end_dt - timedelta(days=days - 1)

    def _acct_row_key_label(aid: int | None) -> tuple[str, str]:
        a = acct_map.get(aid or -1)
        if row_dim == "project":
            pid = a.project_id if a and a.project_id else 0
            return f"proj:{pid}", proj_map.get(pid, "未分项目") if pid else "未分项目"
        if row_dim == "engine":
            eng = a.engine_type if a else "AD_V3"
            return f"eng:{eng}", ("巨量千川" if eng == "QIANCHUAN" else "巨量营销 AD")
        return f"acct:{aid}", (a.internal_name or a.advertiser_name) if a else str(aid)

    mat_meta_map: dict[str, CreativeMaterial] = {}
    if row_dim in ("director", "material"):
        for m in db.execute(select(CreativeMaterial).where(CreativeMaterial.owner_user_id == owner_uid)).scalars().all():
            mat_meta_map[m.material_id] = m

    def _mat_row_key_label(mid: str) -> tuple[str, str]:
        m = mat_meta_map.get(mid)
        if row_dim == "director":
            d_name = (m.director if m and m.director else "") or "未标注编导"
            return f"dir:{d_name}", d_name
        return f"mat:{mid}", ((m.title or mid) if m else (mid or "未归因素材"))

    matrix: dict[str, dict[str, float]] = {}
    row_labels: dict[str, str] = {}
    col_dates: dict[str, set] = {}

    def _add_val(rk: str, rlabel: str, dt_val: Any, val: float) -> None:
        d_obj = sync_service.as_date_obj(dt_val)
        if d_obj is None:
            return
        ck = _pivot_bucket(d_obj, granularity)
        row_labels[rk] = rlabel
        col_dates.setdefault(ck, set()).add(d_obj)
        bucket_map = matrix.setdefault(rk, {})
        bucket_map[ck] = bucket_map.get(ck, 0.0) + float(val or 0.0)

    if metric == "valid_leads":
        leads = db.execute(
            select(UnifiedLead).where(
                UnifiedLead.owner_user_id == owner_uid,
                UnifiedLead.account_id.in_(acct_ids),
                UnifiedLead.lead_date >= start_dt,
                UnifiedLead.lead_date <= end_dt,
                UnifiedLead.is_valid_lead.is_(True),
            )
        ).scalars().all()
        for l in leads:
            rk, rlabel = (
                _mat_row_key_label(l.material_id or "UNATTRIBUTED")
                if row_dim in ("director", "material")
                else _acct_row_key_label(l.account_id)
            )
            _add_val(rk, rlabel, l.lead_date, 1.0)
    elif metric == "first_amount":
        orders = db.execute(
            select(CrmOrder).where(
                CrmOrder.owner_user_id == owner_uid,
                CrmOrder.account_id.in_(acct_ids),
                CrmOrder.buy_date >= start_dt,
                CrmOrder.buy_date <= end_dt,
                CrmOrder.is_first_order.is_(True),
                CrmOrder.amount_yuan > 0,
            )
        ).scalars().all()
        for o in orders:
            rk, rlabel = (
                _mat_row_key_label(o.material_id or "UNATTRIBUTED")
                if row_dim in ("director", "material")
                else _acct_row_key_label(o.account_id)
            )
            _add_val(rk, rlabel, o.buy_date, o.amount_yuan)
    elif row_dim in ("director", "material"):
        mrows = db.execute(
            select(ReportMaterialDaily).where(
                ReportMaterialDaily.account_id.in_(acct_ids),
                ReportMaterialDaily.stat_date >= start_dt,
                ReportMaterialDaily.stat_date <= end_dt,
            )
        ).scalars().all()
        for r in mrows:
            rk, rlabel = _mat_row_key_label(r.material_id)
            _add_val(rk, rlabel, r.stat_date, float(getattr(r, metric, 0.0) or 0.0))
    else:
        arows = db.execute(
            select(ReportAccountDaily).where(
                ReportAccountDaily.account_id.in_(acct_ids),
                ReportAccountDaily.stat_date >= start_dt,
                ReportAccountDaily.stat_date <= end_dt,
            )
        ).scalars().all()
        for r in arows:
            rk, rlabel = _acct_row_key_label(r.account_id)
            _add_val(rk, rlabel, r.stat_date, float(getattr(r, metric, 0.0) or 0.0))

    col_keys = sorted(col_dates.keys())
    max_cell = 0.0
    for rmap in matrix.values():
        for v in rmap.values():
            if v > max_cell:
                max_cell = v

    columns: list[dict[str, Any]] = []
    mom_warning: str | None = None
    for idx, ck in enumerate(col_keys):
        d_cnt = len(col_dates[ck])
        prev_cnt = len(col_dates[col_keys[idx - 1]]) if idx > 0 else d_cnt
        comparable = True
        if granularity in ("week", "month") and idx > 0 and prev_cnt > 0 and d_cnt < max(1, int(math.ceil(prev_cnt * 0.8))):
            comparable = False
            if idx == len(col_keys) - 1:
                mom_warning = f"周期 {ck} 仅覆盖 {d_cnt} 天（上期 {prev_cnt} 天），环比口径不可直接对比"
        col_sum = round(sum(matrix[rk].get(ck, 0.0) for rk in matrix), 2)
        columns.append({"key": ck, "days_covered": d_cnt, "comparable": comparable, "total": col_sum})

    last_ck = col_keys[-1] if col_keys else None
    prev_ck = col_keys[-2] if len(col_keys) >= 2 else None
    last_comparable = columns[-1]["comparable"] if columns else True

    rows_out: list[dict[str, Any]] = []
    for rk, cells in matrix.items():
        row_total = round(sum(cells.values()), 2)
        cell_objs: dict[str, dict[str, float]] = {}
        for ck in col_keys:
            val = round(cells.get(ck, 0.0), 2)
            heat = round(math.log1p(max(0.0, val)) / math.log1p(max_cell), 4) if (max_cell > 0 and val > 0) else 0.0
            cell_objs[ck] = {"value": val, "heat_score": heat}
        mom_pct = None
        if last_ck and prev_ck:
            pv = cells.get(prev_ck, 0.0)
            cv = cells.get(last_ck, 0.0)
            if pv > 0:
                mom_pct = round(((cv - pv) / pv) * 100.0, 1)
        rows_out.append(
            {
                "key": rk,
                "label": row_labels.get(rk, rk),
                "total": row_total,
                "mom_pct": mom_pct,
                "comparable": last_comparable,
                "cells": cell_objs,
            }
        )
    rows_out.sort(key=lambda r: r["total"], reverse=True)

    return {
        "granularity": granularity,
        "row_dim": row_dim,
        "metric": metric,
        "window": {"start": start_dt.isoformat(), "end": end_dt.isoformat(), "days": (end_dt - start_dt).days + 1},
        "columns": columns,
        "rows": rows_out,
        "grand_total": round(sum(r["total"] for r in rows_out), 2),
        "mom_warning": mom_warning,
    }


@reports_router.get("/timeline")
def reports_timeline(
    object_keys: list[str] | None = Query(default=None),
    row_dim: str = Query(default="account", pattern="^(account|project|engine|material)$"),
    metric: str = Query(default="cost", pattern="^(cost|impressions|clicks|valid_leads|platform_gmv)$"),
    days: int = Query(default=14, ge=1, le=90),
    accounts: list[int] | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, accounts)
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if acct_scope is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(acct_scope))
    acct_rows = db.execute(acct_stmt.order_by(AdAccount.id.asc())).scalars().all()
    acct_ids = [a.id for a in acct_rows] or [-1]
    acct_map = {a.id: a for a in acct_rows}
    proj_map = {
        p.id: p.name
        for p in db.execute(select(Project).where(Project.owner_user_id == owner_uid)).scalars().all()
    }

    latest_str = as_date_str(
        db.execute(select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids))).scalar()
    )
    if not latest_str:
        return {"dates": [], "series": [], "max_objects": 4}

    end_dt = sync_service.as_date_obj(latest_str)
    start_dt = end_dt - timedelta(days=days - 1)
    date_list = [(start_dt + timedelta(days=i)).isoformat() for i in range((end_dt - start_dt).days + 1)]

    requested_keys: list[str] = []
    for raw_item in object_keys or []:
        for part in str(raw_item).split(","):
            p = part.strip()
            if p and p not in requested_keys:
                requested_keys.append(p)
    requested_keys = requested_keys[:4]

    mat_meta_map: dict[str, CreativeMaterial] = {}
    if row_dim == "material":
        for m in db.execute(select(CreativeMaterial).where(CreativeMaterial.owner_user_id == owner_uid)).scalars().all():
            mat_meta_map[m.material_id] = m

    def _obj_key_label(aid: int | None, mid: str = "") -> tuple[str, str]:
        if row_dim == "material":
            m = mat_meta_map.get(mid)
            return f"mat:{mid}", (m.title or mid) if m else mid
        a = acct_map.get(aid or -1)
        if row_dim == "project":
            pid = a.project_id if a and a.project_id else 0
            return f"proj:{pid}", proj_map.get(pid, "未分项目") if pid else "未分项目"
        if row_dim == "engine":
            eng = a.engine_type if a else "AD_V3"
            return f"eng:{eng}", ("巨量千川" if eng == "QIANCHUAN" else "巨量营销 AD")
        return f"acct:{aid}", (a.internal_name or a.advertiser_name) if a else str(aid)

    by_obj_date: dict[str, dict[str, float]] = {}
    labels: dict[str, str] = {}
    if metric == "valid_leads":
        for l in db.execute(
            select(UnifiedLead).where(
                UnifiedLead.owner_user_id == owner_uid,
                UnifiedLead.account_id.in_(acct_ids),
                UnifiedLead.lead_date >= start_dt,
                UnifiedLead.lead_date <= end_dt,
                UnifiedLead.is_valid_lead.is_(True),
            )
        ).scalars().all():
            ok, ol = _obj_key_label(l.account_id, l.material_id)
            labels[ok] = ol
            d_str = as_date_str(l.lead_date) or ""
            if d_str:
                m = by_obj_date.setdefault(ok, {})
                m[d_str] = m.get(d_str, 0.0) + 1.0
    elif row_dim == "material":
        for r in db.execute(
            select(ReportMaterialDaily).where(
                ReportMaterialDaily.account_id.in_(acct_ids),
                ReportMaterialDaily.stat_date >= start_dt,
                ReportMaterialDaily.stat_date <= end_dt,
            )
        ).scalars().all():
            ok, ol = _obj_key_label(r.account_id, r.material_id)
            labels[ok] = ol
            d_str = as_date_str(r.stat_date) or ""
            if d_str:
                m = by_obj_date.setdefault(ok, {})
                m[d_str] = m.get(d_str, 0.0) + float(getattr(r, metric, 0.0) or 0.0)
    else:
        for r in db.execute(
            select(ReportAccountDaily).where(
                ReportAccountDaily.account_id.in_(acct_ids),
                ReportAccountDaily.stat_date >= start_dt,
                ReportAccountDaily.stat_date <= end_dt,
            )
        ).scalars().all():
            ok, ol = _obj_key_label(r.account_id)
            labels[ok] = ol
            d_str = as_date_str(r.stat_date) or ""
            if d_str:
                m = by_obj_date.setdefault(ok, {})
                m[d_str] = m.get(d_str, 0.0) + float(getattr(r, metric, 0.0) or 0.0)

    if requested_keys:
        selected = [k for k in requested_keys if k in by_obj_date][:4]
        if not selected:
            selected = requested_keys[:4]
    else:
        selected = sorted(by_obj_date.keys(), key=lambda k: sum(by_obj_date[k].values()), reverse=True)[:4]

    series = []
    for k in selected:
        dmap = by_obj_date.get(k, {})
        points = [{"date": d, "value": round(dmap.get(d, 0.0), 2)} for d in date_list]
        series.append(
            {
                "key": k,
                "label": labels.get(k, k),
                "total": round(sum(p["value"] for p in points), 2),
                "points": points,
            }
        )
    return {
        "row_dim": row_dim,
        "metric": metric,
        "dates": date_list,
        "max_objects": 4,
        "series": series,
    }
