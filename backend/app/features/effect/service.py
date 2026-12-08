"""Four-caliber ROI service: ROI_META single source, reconciliation, P90 maturity, server pagination."""

from __future__ import annotations

import copy
import csv
import io
import math
import threading
import time
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import as_date_obj, as_date_str
from app.features.sync.service import compute_selfcheck
from app.models.ads import CreativeMaterial
from app.models.crm_leads import CrmOrder, UnifiedLead
from app.models.platform import AdAccount, Project
from app.models.reports import ReportAccountDaily, ReportMaterialDaily
from app.utils.guards import escape_csv_cell

# 口径唯一定义点（Handbook 03 §2.2 & 07 §3）：接口、页面口径弹层、验收脚本共用
ROI_META: list[dict[str, Any]] = [
    {
        "key": "first",
        "name": "首次 ROI",
        "numerator": "窗口内【首单】成交金额（仅历史投放过素材）",
        "denominator": "窗口内投放消耗",
        "period_rule": "按成交日归期",
        "cross_period_additive": True,
        "question": "这期新成交客户回本没有？",
    },
    {
        "key": "all",
        "name": "综合 ROI",
        "numerator": "窗口内【全部】成交金额（首单 + 追加/续费，仅历史投放过素材）",
        "denominator": "窗口内投放消耗",
        "period_rule": "按成交日归期",
        "cross_period_additive": True,
        "question": "这期总共收回多少钱？",
    },
    {
        "key": "cur",
        "name": "当期 ROI",
        "numerator": "进线日【和】成交日均在窗口内的成交金额（双日期约束）",
        "denominator": "窗口内投放消耗",
        "period_rule": "进线日 & 成交日双约束",
        "cross_period_additive": False,
        "question": "这期投的钱当期立刻收回多少？（跨周不可相加，分段之和 ≤ 整段）",
    },
    {
        "key": "mature",
        "name": "成熟 ROI",
        "numerator": "窗口内【进线】客户的全部历史/后续成交金额，不限成交日",
        "denominator": "窗口内投放消耗",
        "period_rule": "按进线日归期",
        "cross_period_additive": True,
        "question": "这期进线人群长期变现质量如何？（参考指标）",
    },
]

DIMENSIONS_META: list[dict[str, str]] = [
    {"key": "material", "label": "创意素材 (MD5/ID)"},
    {"key": "account", "label": "广告账户"},
    {"key": "project", "label": "所属项目"},
    {"key": "engine", "label": "投放引擎 (AD/千川)"},
]

MAX_DIMS = 2


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 1)
    idx = (len(sorted_vals) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 1)
    val = sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)
    return round(val, 1)


def _compute_mature_after_days(db: Session, owner_uid: int, cost_latest: date | None) -> int:
    """90-day fixed lookback P90 conversion days for paid first orders (Handbook 07 §6.1)."""
    anchor = cost_latest or date.today()
    lookback_start = anchor - timedelta(days=90)
    rows = db.execute(
        select(CrmOrder.lead_date, CrmOrder.buy_date).where(
            CrmOrder.owner_user_id == owner_uid,
            CrmOrder.attribution_type == "paid",
            CrmOrder.is_first_order.is_(True),
            CrmOrder.lead_date.is_not(None),
            CrmOrder.buy_date >= lookback_start,
            CrmOrder.buy_date <= anchor,
        )
    ).all()
    days_list = sorted(float(max(0, (b - l).days)) for l, b in rows if l and b)
    if len(days_list) < 3:
        return 18
    p90 = _percentile(days_list, 0.90)
    return max(1, int(round(p90 or 18)))


def _resolve_scoped_accounts(
    db: Session,
    owner_uid: int,
    requested_accounts: list[int] | None,
    project_id: int | None,
    perm_scope: list[int] | None,
) -> tuple[list[AdAccount], list[int]]:
    """
    Resolve effective accounts cleanly.
    Empty filter selection MUST yield [-1] (0 rows), NEVER fall back to all accounts (Handbook 03 §2.4).
    """
    stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if perm_scope is not None:
        stmt = stmt.where(AdAccount.id.in_(perm_scope))
    if requested_accounts is not None:
        if len(requested_accounts) == 0:
            return [], [-1]
        stmt = stmt.where(AdAccount.id.in_(requested_accounts))
    if project_id is not None:
        stmt = stmt.where(AdAccount.project_id == project_id)

    accts = db.execute(stmt.order_by(AdAccount.id.asc())).scalars().all()
    ids = [a.id for a in accts] if accts else [-1]
    return accts, ids


def get_effect_meta(db: Session, owner_uid: int, user_perm_accounts: list[int] | None) -> dict[str, Any]:
    acct_stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if user_perm_accounts is not None:
        acct_stmt = acct_stmt.where(AdAccount.id.in_(user_perm_accounts))
    accts = db.execute(acct_stmt.order_by(AdAccount.id.asc())).scalars().all()
    acct_ids = [a.id for a in accts] or [-1]

    cost_latest_raw = db.execute(
        select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids))
    ).scalar()
    cost_latest = as_date_obj(cost_latest_raw)

    order_latest_raw = db.execute(
        select(func.max(CrmOrder.buy_date)).where(CrmOrder.owner_user_id == owner_uid)
    ).scalar()
    lead_latest_raw = db.execute(
        select(func.max(UnifiedLead.lead_date)).where(UnifiedLead.owner_user_id == owner_uid)
    ).scalar()

    projects = db.execute(
        select(Project).where(Project.owner_user_id == owner_uid).order_by(Project.id.asc())
    ).scalars().all()

    return {
        "roi": ROI_META,
        "dimensions": DIMENSIONS_META,
        "max_dims": MAX_DIMS,
        "cost_latest": as_date_str(cost_latest_raw),
        "lead_latest": as_date_str(lead_latest_raw),
        "order_latest": as_date_str(order_latest_raw),
        "mature_after_days": _compute_mature_after_days(db, owner_uid, cost_latest),
        "candidate_accounts": [
            {
                "id": a.id,
                "name": a.internal_name or a.advertiser_name,
                "advertiser_id": a.advertiser_id,
                "engine_type": a.engine_type,
                "project_id": a.project_id,
            }
            for a in accts
        ],
        "candidate_projects": [{"id": p.id, "name": p.name} for p in projects],
        "selfcheck": compute_selfcheck(db, owner_uid),
    }


def _compute_effect_summary(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    start_date: date | None = None,
    end_date: date | None = None,
    days: int = 7,
    truncate_to_cost_latest: bool = True,
    accounts: list[int] | None = None,
    project_id: int | None = None,
    dims: list[str] | None = None,
    zero_order: str = "all",
    q: str = "",
    sort_by: str = "cost",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    valid_dim_keys = {d["key"] for d in DIMENSIONS_META}
    clean_dims = [d for d in (dims or ["material"]) if d in valid_dim_keys]
    if not clean_dims:
        clean_dims = ["material"]
    if len(clean_dims) > MAX_DIMS:
        raise HTTPException(status_code=400, detail=f"交叉维度最多选择 {MAX_DIMS} 个")

    # Deduplicate preserving order
    seen_d: set[str] = set()
    final_dims: list[str] = []
    for d in clean_dims:
        if d not in seen_d:
            seen_d.add(d)
            final_dims.append(d)

    # Validate explicit illegal account IDs (Handbook 07 §11 #20)
    if accounts:
        existing_ids = {
            r[0]
            for r in db.execute(select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid)).all()
        }
        bad = [aid for aid in accounts if aid not in existing_ids]
        if bad:
            raise HTTPException(status_code=400, detail=f"存在非法账户 ID: {bad}")

    scoped_accts, scoped_acct_ids = _resolve_scoped_accounts(db, owner_uid, accounts, project_id, perm_scope)
    acct_map = {a.id: a for a in scoped_accts}
    proj_map = {
        p.id: p.name
        for p in db.execute(select(Project).where(Project.owner_user_id == owner_uid)).scalars().all()
    }

    cost_latest_raw = db.execute(
        select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(scoped_acct_ids))
    ).scalar()
    cost_latest = as_date_obj(cost_latest_raw)
    effective_latest = cost_latest or date.today()

    if end_date is None:
        win_end = effective_latest
        win_start = win_end - timedelta(days=max(1, days) - 1)
    else:
        win_end = min(end_date, effective_latest) if (truncate_to_cost_latest and cost_latest) else end_date
        win_start = start_date if start_date else (win_end - timedelta(days=max(1, days) - 1))

    if win_start > win_end:
        win_start = win_end

    missing_cost_days = 0
    if cost_latest and end_date and end_date > cost_latest and not truncate_to_cost_latest:
        missing_cost_days = (end_date - cost_latest).days

    mature_after_days = _compute_mature_after_days(db, owner_uid, cost_latest)

    # 1) Historical paid materials (never drift with window! Handbook 07 §4.1)
    all_owner_acct_ids = [
        r[0]
        for r in db.execute(select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))).all()
    ] or [-1]
    paid_mat_rows = db.execute(
        select(
            ReportMaterialDaily.material_id,
            func.min(ReportMaterialDaily.stat_date),
            func.sum(ReportMaterialDaily.cost),
        )
        .where(ReportMaterialDaily.account_id.in_(all_owner_acct_ids), ReportMaterialDaily.cost > 0)
        .group_by(ReportMaterialDaily.material_id)
    ).all()
    paid_material_first_date: dict[str, date] = {}
    for mid, min_dt, _ in paid_mat_rows:
        dt_obj = as_date_obj(min_dt)
        if dt_obj:
            paid_material_first_date[str(mid)] = dt_obj

    # Fallback top account per material for orders missing account_id
    mat_top_acct_rows = db.execute(
        select(
            ReportMaterialDaily.material_id,
            ReportMaterialDaily.account_id,
            func.sum(ReportMaterialDaily.cost).label("tot"),
        )
        .where(ReportMaterialDaily.account_id.in_(all_owner_acct_ids))
        .group_by(ReportMaterialDaily.material_id, ReportMaterialDaily.account_id)
    ).all()
    mat_top_acct: dict[str, int] = {}
    mat_best_cost: dict[str, float] = {}
    for mid, aid, tot in mat_top_acct_rows:
        t_val = float(tot or 0.0)
        if t_val >= mat_best_cost.get(str(mid), -1.0):
            mat_best_cost[str(mid)] = t_val
            mat_top_acct[str(mid)] = int(aid)

    # Material metadata
    mat_meta_rows = db.execute(
        select(CreativeMaterial).where(CreativeMaterial.owner_user_id == owner_uid)
    ).scalars().all()
    mat_meta_map = {m.material_id: m for m in mat_meta_rows}

    # 2) Authoritative account cost in window
    acct_daily_rows = db.execute(
        select(
            ReportAccountDaily.account_id,
            func.sum(ReportAccountDaily.cost),
            func.sum(ReportAccountDaily.impressions),
            func.sum(ReportAccountDaily.clicks),
        )
        .where(
            ReportAccountDaily.account_id.in_(scoped_acct_ids),
            ReportAccountDaily.stat_date >= win_start,
            ReportAccountDaily.stat_date <= win_end,
        )
        .group_by(ReportAccountDaily.account_id)
    ).all()
    acct_total_cost = sum(float(c or 0.0) for _, c, _, _ in acct_daily_rows)

    # 3) Cost atoms based on whether 'material' is in dims
    use_material_table = "material" in final_dims
    atom_metrics: dict[tuple[int, str], dict[str, Any]] = {}

    def _get_atom(aid: int, mid: str) -> dict[str, Any]:
        key = (aid, mid)
        if key not in atom_metrics:
            atom_metrics[key] = {
                "account_id": aid,
                "material_id": mid,
                "cost": 0.0,
                "impressions": 0,
                "clicks": 0,
                "valid_leads": 0,
                "wecom_added": 0,
                "first_amount": 0.0,
                "all_amount": 0.0,
                "cur_amount": 0.0,
                "mature_amount": 0.0,
            }
        return atom_metrics[key]

    if use_material_table:
        mat_win_rows = db.execute(
            select(
                ReportMaterialDaily.account_id,
                ReportMaterialDaily.material_id,
                func.sum(ReportMaterialDaily.cost),
                func.sum(ReportMaterialDaily.impressions),
                func.sum(ReportMaterialDaily.clicks),
            )
            .where(
                ReportMaterialDaily.account_id.in_(scoped_acct_ids),
                ReportMaterialDaily.stat_date >= win_start,
                ReportMaterialDaily.stat_date <= win_end,
            )
            .group_by(ReportMaterialDaily.account_id, ReportMaterialDaily.material_id)
        ).all()
        for aid, mid, c, imp, clk in mat_win_rows:
            atom = _get_atom(int(aid), str(mid))
            atom["cost"] += float(c or 0.0)
            atom["impressions"] += int(imp or 0)
            atom["clicks"] += int(clk or 0)
    else:
        for aid, c, imp, clk in acct_daily_rows:
            atom = _get_atom(int(aid), "__ACCOUNT_LEVEL__")
            atom["cost"] += float(c or 0.0)
            atom["impressions"] += int(imp or 0)
            atom["clicks"] += int(clk or 0)

    # 4) Leads in window
    lead_rows = db.execute(
        select(UnifiedLead).where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.lead_date >= win_start,
            UnifiedLead.lead_date <= win_end,
        )
    ).scalars().all()
    for ld in lead_rows:
        eff_aid = ld.account_id or mat_top_acct.get(ld.material_id)
        if eff_aid is None or eff_aid not in acct_map:
            continue
        atom_mid = ld.material_id if use_material_table and ld.material_id else (
            "__ACCOUNT_LEVEL__" if not use_material_table else (ld.material_id or "__UNKNOWN__")
        )
        if use_material_table and atom_mid not in paid_material_first_date and atom_mid not in mat_meta_map:
            continue
        atom = _get_atom(eff_aid, atom_mid)
        if ld.is_valid_lead:
            atom["valid_leads"] += 1
        if ld.is_wecom_added:
            atom["wecom_added"] += 1

    # 5) Orders & 4-caliber ROI + full reconciliation (Handbook 07 §3 & §5)
    # Fetch all orders for owner within relevant buy_date or lead_date window
    all_orders = db.execute(
        select(CrmOrder).where(CrmOrder.owner_user_id == owner_uid)
    ).scalars().all()

    paid_first = 0.0
    paid_all = 0.0
    paid_cur = 0.0
    paid_mature = 0.0
    organic_first = 0.0
    organic_all = 0.0
    unattributed_first = 0.0
    unattributed_all = 0.0
    conv_days_samples: list[float] = []

    scoped_id_set = set(scoped_acct_ids)
    is_filtered = accounts is not None or project_id is not None or perm_scope is not None

    for ord_row in all_orders:
        eff_aid = ord_row.account_id or (mat_top_acct.get(ord_row.material_id) if ord_row.material_id else None)
        # If account/project filter is active, only include orders belonging to scoped accounts (or unattributed if unfiltered)
        if is_filtered:
            if eff_aid is None or eff_aid not in scoped_id_set:
                continue

        buy_in_win = win_start <= ord_row.buy_date <= win_end
        lead_in_win = (ord_row.lead_date is not None) and (win_start <= ord_row.lead_date <= win_end)
        if not buy_in_win and not lead_in_win:
            continue

        amt = float(ord_row.amount_yuan or 0.0)
        is_paid_mat = (ord_row.attribution_type == "paid") and (ord_row.material_id in paid_material_first_date)

        if is_paid_mat and eff_aid in acct_map:
            atom_mid = ord_row.material_id if use_material_table else "__ACCOUNT_LEVEL__"
            atom = _get_atom(eff_aid, atom_mid)
            if buy_in_win:
                paid_all += amt
                atom["all_amount"] += amt
                if ord_row.is_first_order:
                    paid_first += amt
                    atom["first_amount"] += amt
                    if ord_row.lead_date is not None:
                        conv_days_samples.append(float(max(0, (ord_row.buy_date - ord_row.lead_date).days)))
            if buy_in_win and lead_in_win:
                paid_cur += amt
                atom["cur_amount"] += amt
            if lead_in_win:
                paid_mature += amt
                atom["mature_amount"] += amt
        elif ord_row.attribution_type == "organic" or (ord_row.material_id and not is_paid_mat and ord_row.attribution_type != "unattributed"):
            if buy_in_win:
                organic_all += amt
                if ord_row.is_first_order:
                    organic_first += amt
        else:
            if buy_in_win:
                unattributed_all += amt
                if ord_row.is_first_order:
                    unattributed_first += amt

    # 6) Group atoms by final_dims (preserving conservation)
    def _dim_value_and_label(dim_key: str, aid: int, mid: str) -> tuple[str, str]:
        acct = acct_map.get(aid)
        if dim_key == "account":
            return str(aid), (acct.internal_name or acct.advertiser_name) if acct else str(aid)
        if dim_key == "project":
            pid = acct.project_id if acct and acct.project_id else 0
            return str(pid), proj_map.get(pid, "未分项目") if pid else "未分项目"
        if dim_key == "engine":
            eng = acct.engine_type if acct else "AD_V3"
            return eng, ("巨量千川" if eng == "QIANCHUAN" else "巨量营销 AD")
        if dim_key == "material":
            m = mat_meta_map.get(mid)
            return mid, (m.title or mid) if m else mid
        return "", ""

    grouped: dict[tuple[str, ...], dict[str, Any]] = {}
    for (aid, mid), atom in atom_metrics.items():
        # Filter out pure empty rows so zero_order partition is exact (zero + has_order == all)
        if atom["cost"] <= 0 and atom["all_amount"] <= 0 and atom["cur_amount"] <= 0 and atom["mature_amount"] <= 0:
            continue

        key_parts = []
        dim_labels = {}
        for dk in final_dims:
            val_id, val_name = _dim_value_and_label(dk, aid, mid)
            key_parts.append(val_id)
            dim_labels[dk] = {"id": val_id, "name": val_name}
        g_key = tuple(key_parts)

        if g_key not in grouped:
            row_obj: dict[str, Any] = {
                "row_key": "|".join(key_parts),
                "dims": dim_labels,
                "label": " / ".join(dim_labels[d]["name"] for d in final_dims),
                "cost": 0.0,
                "impressions": 0,
                "clicks": 0,
                "valid_leads": 0,
                "wecom_added": 0,
                "first_amount": 0.0,
                "all_amount": 0.0,
                "cur_amount": 0.0,
                "mature_amount": 0.0,
            }
            if use_material_table:
                m_obj = mat_meta_map.get(mid)
                first_dt = paid_material_first_date.get(mid)
                days_run = max(1, (win_end - first_dt).days + 1) if first_dt and first_dt <= win_end else 0
                row_obj["material_id"] = mid
                row_obj["material_md5"] = m_obj.material_md5 if m_obj else ""
                row_obj["director"] = m_obj.director if m_obj else ""
                row_obj["editor"] = m_obj.editor if m_obj else ""
                row_obj["cover_url"] = m_obj.cover_url if m_obj else ""
                row_obj["first_cost_date"] = first_dt.isoformat() if first_dt else None
                row_obj["days_running"] = days_run if first_dt else None
                row_obj["roi_early"] = bool(first_dt and days_run < mature_after_days)
            grouped[g_key] = row_obj

        g = grouped[g_key]
        g["cost"] += atom["cost"]
        g["impressions"] += atom["impressions"]
        g["clicks"] += atom["clicks"]
        g["valid_leads"] += atom["valid_leads"]
        g["wecom_added"] += atom["wecom_added"]
        g["first_amount"] += atom["first_amount"]
        g["all_amount"] += atom["all_amount"]
        g["cur_amount"] += atom["cur_amount"]
        g["mature_amount"] += atom["mature_amount"]

    all_rows: list[dict[str, Any]] = []
    for g in grouped.values():
        c = round(g["cost"], 2)
        fa = round(g["first_amount"], 2)
        aa = round(g["all_amount"], 2)
        ca = round(g["cur_amount"], 2)
        ma = round(g["mature_amount"], 2)
        g["cost"] = c
        g["first_amount"] = fa
        g["all_amount"] = aa
        g["cur_amount"] = ca
        g["mature_amount"] = ma
        g["ctr"] = round(g["clicks"] / g["impressions"], 4) if g["impressions"] > 0 else None
        g["valid_lead_cost"] = round(c / g["valid_leads"], 2) if g["valid_leads"] > 0 else None
        g["roi_first"] = round(fa / c, 4) if c > 0 else None
        g["roi_all"] = round(aa / c, 4) if c > 0 else None
        g["roi_cur"] = round(ca / c, 4) if c > 0 else None
        g["roi_mature"] = round(ma / c, 4) if c > 0 else None
        all_rows.append(g)

    # Full-text search BEFORE zero_order counts
    q_clean = (q or "").strip().lower()
    if q_clean:
        all_rows = [
            r
            for r in all_rows
            if q_clean in r["label"].lower()
            or q_clean in r["row_key"].lower()
            or q_clean in str(r.get("director") or "").lower()
            or q_clean in str(r.get("editor") or "").lower()
        ]

    # Compute zero_order counts BEFORE filtering (Handbook 07 §8)
    zero_rows = [r for r in all_rows if r["cost"] > 0 and r["all_amount"] <= 0]
    has_order_rows = [r for r in all_rows if r["all_amount"] > 0]
    zero_counts = {
        "all": len(all_rows),
        "zero": len(zero_rows),
        "zero_cost": round(sum(r["cost"] for r in zero_rows), 2),
        "has_order": len(has_order_rows),
    }

    if zero_order == "zero":
        filtered_rows = zero_rows
        # Switching to zero_order automatically sorts by cost desc (Handbook 07 §8)
        eff_sort_by = "cost" if sort_by in ("all_amount", "first_amount", "roi_all", "roi_first") else sort_by
    elif zero_order == "has_order":
        filtered_rows = has_order_rows
        eff_sort_by = sort_by
    else:
        filtered_rows = all_rows
        eff_sort_by = sort_by

    reverse = sort_dir.lower() != "asc"
    filtered_rows.sort(
        key=lambda r: (r.get(eff_sort_by) is not None, r.get(eff_sort_by) if r.get(eff_sort_by) is not None else -1.0),
        reverse=reverse,
    )

    total_rows = len(filtered_rows)
    start_idx = max(0, (page - 1) * page_size)
    paged_rows = filtered_rows[start_idx : start_idx + page_size]

    # Conversion days profile (Handbook 07 §6.2)
    conv_sorted = sorted(conv_days_samples)
    buckets = [
        {"label": "≤3天", "count": sum(1 for d in conv_sorted if d <= 3)},
        {"label": "4–7天", "count": sum(1 for d in conv_sorted if 4 <= d <= 7)},
        {"label": "8–14天", "count": sum(1 for d in conv_sorted if 8 <= d <= 14)},
        {"label": "15–30天", "count": sum(1 for d in conv_sorted if 15 <= d <= 30)},
        {"label": "31+天", "count": sum(1 for d in conv_sorted if d >= 31)},
    ]
    avg_days = round(sum(conv_sorted) / len(conv_sorted), 1) if conv_sorted else None
    days_profile = {
        "n": len(conv_sorted),
        "avg": avg_days,
        "median": _percentile(conv_sorted, 0.50),
        "p90": _percentile(conv_sorted, 0.90),
        "buckets": buckets,
    }

    dim_total_cost = round(sum(r["cost"] for r in all_rows), 2)
    summary_denom = round(acct_total_cost if not use_material_table else dim_total_cost, 2)
    # 无论用账户层还是素材层做分母基准，都显式输出覆盖率对账
    total_first_all_calibers = round(paid_first + organic_first + unattributed_first, 2)
    total_all_all_calibers = round(paid_all + organic_all + unattributed_all, 2)

    return {
        "window": {
            "start": win_start.isoformat(),
            "end": win_end.isoformat(),
            "days": (win_end - win_start).days + 1,
            "cost_latest": cost_latest.isoformat() if cost_latest else None,
            "missing_cost_days": missing_cost_days,
        },
        "dims": final_dims,
        "mature_after_days": mature_after_days,
        "summary": {
            "cost": summary_denom,
            "account_total_cost": round(acct_total_cost, 2),
            "paid_first_amount": round(paid_first, 2),
            "paid_all_amount": round(paid_all, 2),
            "paid_cur_amount": round(paid_cur, 2),
            "paid_mature_amount": round(paid_mature, 2),
            "roi_first": round(paid_first / summary_denom, 4) if summary_denom > 0 else None,
            "roi_all": round(paid_all / summary_denom, 4) if summary_denom > 0 else None,
            "roi_cur": round(paid_cur / summary_denom, 4) if summary_denom > 0 else None,
            "roi_mature": round(paid_mature / summary_denom, 4) if summary_denom > 0 else None,
            "avg_days": avg_days,
            "days_profile": days_profile,
        },
        "reconcile": {
            "total_first_amount": total_first_all_calibers,
            "paid_first_amount": round(paid_first, 2),
            "organic_first_amount": round(organic_first, 2),
            "unattributed_first_amount": round(unattributed_first, 2),
            "total_all_amount": total_all_all_calibers,
            "full_caliber_roi": round(total_first_all_calibers / acct_total_cost, 4) if acct_total_cost > 0 else None,
            "cost_dim_sum": dim_total_cost,
            "account_total_cost": round(acct_total_cost, 2),
            "cost_coverage_pct": round((dim_total_cost / acct_total_cost) * 100.0, 2) if acct_total_cost > 0 else 100.0,
        },
        "zero_counts": zero_counts,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total_rows,
            "items_in_page": len(paged_rows),
        },
        "items": paged_rows,
    }


def export_effect_csv(result: dict[str, Any]) -> bytes:
    """Export UTF-8 with BOM CSV with formula-injection protection (Handbook 03 §2.6)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = [
        "维度对象",
        "消耗(元)",
        "曝光",
        "点击",
        "有效留资",
        "企微加微",
        "首次成交(元)",
        "首次ROI",
        "综合成交(元)",
        "综合ROI",
        "当期成交(元)",
        "当期ROI",
        "成熟成交(元)",
        "成熟ROI",
    ]
    writer.writerow(headers)
    for row in result.get("items", []):
        writer.writerow(
            [
                escape_csv_cell(row.get("label")),
                row.get("cost", 0.0),
                int(row.get("impressions", 0)),
                int(row.get("clicks", 0)),
                int(row.get("valid_leads", 0)),
                int(row.get("wecom_added", 0)),
                row.get("first_amount", 0.0),
                row.get("roi_first") if row.get("roi_first") is not None else "",
                row.get("all_amount", 0.0),
                row.get("roi_all") if row.get("roi_all") is not None else "",
                row.get("cur_amount", 0.0),
                row.get("roi_cur") if row.get("roi_cur") is not None else "",
                row.get("mature_amount", 0.0),
                row.get("roi_mature") if row.get("roi_mature") is not None else "",
            ]
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


EFFECT_CACHE_TTL_SECONDS = 45.0
_EFFECT_CACHE_LOCK = threading.Lock()
_EFFECT_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


def invalidate_effect_cache() -> None:
    with _EFFECT_CACHE_LOCK:
        _EFFECT_CACHE.clear()


def query_effect_summary(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    start_date: date | None = None,
    end_date: date | None = None,
    days: int = 7,
    truncate_to_cost_latest: bool = True,
    accounts: list[int] | None = None,
    project_id: int | None = None,
    dims: list[str] | None = None,
    zero_order: str = "all",
    q: str = "",
    sort_by: str = "cost",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    cache_key = (
        "summary",
        owner_uid,
        tuple(sorted(perm_scope)) if perm_scope is not None else None,
        start_date.isoformat() if start_date else None,
        end_date.isoformat() if end_date else None,
        days,
        bool(truncate_to_cost_latest),
        tuple(sorted(accounts)) if accounts is not None else None,
        project_id,
        tuple(dims) if dims else ("material",),
        zero_order,
        q,
        sort_by,
        sort_dir,
        page,
        page_size,
    )
    now_mono = time.monotonic()
    with _EFFECT_CACHE_LOCK:
        hit = _EFFECT_CACHE.get(cache_key)
        if hit and (now_mono - hit[0]) < EFFECT_CACHE_TTL_SECONDS:
            return copy.deepcopy(hit[1])

    result = _compute_effect_summary(
        db,
        owner_uid,
        perm_scope=perm_scope,
        start_date=start_date,
        end_date=end_date,
        days=days,
        truncate_to_cost_latest=truncate_to_cost_latest,
        accounts=accounts,
        project_id=project_id,
        dims=dims,
        zero_order=zero_order,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )
    with _EFFECT_CACHE_LOCK:
        _EFFECT_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
    return result


def query_weekly_trend(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    accounts: list[int] | None = None,
    project_id: int | None = None,
    weeks: int = 8,
) -> dict[str, Any]:
    cache_key = (
        "weekly",
        owner_uid,
        tuple(sorted(perm_scope)) if perm_scope is not None else None,
        tuple(sorted(accounts)) if accounts is not None else None,
        project_id,
        weeks,
    )
    now_mono = time.monotonic()
    with _EFFECT_CACHE_LOCK:
        hit = _EFFECT_CACHE.get(cache_key)
        if hit and (now_mono - hit[0]) < EFFECT_CACHE_TTL_SECONDS:
            return copy.deepcopy(hit[1])

    _, scoped_acct_ids = _resolve_scoped_accounts(db, owner_uid, accounts, project_id, perm_scope)
    cost_latest_raw = db.execute(
        select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(scoped_acct_ids))
    ).scalar()
    end_dt = as_date_obj(cost_latest_raw) or date.today()
    start_dt = end_dt - timedelta(days=weeks * 7 - 1)

    buckets: dict[str, dict[str, Any]] = {}

    def _get_week(dt_val: Any) -> dict[str, Any] | None:
        d_obj = as_date_obj(dt_val)
        if d_obj is None:
            return None
        iso = d_obj.isocalendar()
        wk_key = f"{iso.year}-W{iso.week:02d}"
        if wk_key not in buckets:
            wk_start = date.fromisocalendar(iso.year, iso.week, 1)
            wk_end = wk_start + timedelta(days=6)
            buckets[wk_key] = {
                "week": wk_key,
                "start": wk_start.isoformat(),
                "end": wk_end.isoformat(),
                "cost": 0.0,
                "valid_leads": 0,
                "first_amount": 0.0,
                "all_amount": 0.0,
            }
        return buckets[wk_key]

    for rep in db.execute(
        select(ReportAccountDaily).where(
            ReportAccountDaily.account_id.in_(scoped_acct_ids),
            ReportAccountDaily.stat_date >= start_dt,
            ReportAccountDaily.stat_date <= end_dt,
        )
    ).scalars().all():
        b = _get_week(rep.stat_date)
        if b is not None:
            b["cost"] += float(rep.cost or 0.0)

    for ld in db.execute(
        select(UnifiedLead).where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(scoped_acct_ids),
            UnifiedLead.lead_date >= start_dt,
            UnifiedLead.lead_date <= end_dt,
            UnifiedLead.is_valid_lead.is_(True),
        )
    ).scalars().all():
        b = _get_week(ld.lead_date)
        if b is not None:
            b["valid_leads"] += 1

    paid_mats = {
        str(r[0])
        for r in db.execute(
            select(ReportMaterialDaily.material_id)
            .where(ReportMaterialDaily.account_id.in_(scoped_acct_ids), ReportMaterialDaily.cost > 0)
            .distinct()
        ).all()
    }
    for ord_row in db.execute(
        select(CrmOrder).where(
            CrmOrder.owner_user_id == owner_uid,
            CrmOrder.buy_date >= start_dt,
            CrmOrder.buy_date <= end_dt,
            CrmOrder.amount_yuan > 0,
        )
    ).scalars().all():
        is_paid = ord_row.attribution_type == "paid" or (bool(ord_row.material_id) and ord_row.material_id in paid_mats)
        if not is_paid:
            continue
        if ord_row.account_id is not None and ord_row.account_id not in scoped_acct_ids:
            continue
        b = _get_week(ord_row.buy_date)
        if b is not None:
            b["all_amount"] += float(ord_row.amount_yuan or 0.0)
            if ord_row.is_first_order:
                b["first_amount"] += float(ord_row.amount_yuan or 0.0)

    items = []
    for wk_key in sorted(buckets.keys())[-weeks:]:
        b = buckets[wk_key]
        c = round(b["cost"], 2)
        fa = round(b["first_amount"], 2)
        aa = round(b["all_amount"], 2)
        items.append(
            {
                "week": wk_key,
                "start": b["start"],
                "end": b["end"],
                "cost": c,
                "valid_leads": b["valid_leads"],
                "first_amount": fa,
                "all_amount": aa,
                "roi_first": round(fa / c, 4) if c > 0 else None,
                "roi_all": round(aa / c, 4) if c > 0 else None,
            }
        )
    payload = {"weeks": weeks, "items": items}
    with _EFFECT_CACHE_LOCK:
        _EFFECT_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(payload))
    return payload


def query_effect_detail(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    row_key: str,
    dims: list[str],
    start_date: date | None = None,
    end_date: date | None = None,
    days: int = 7,
    accounts: list[int] | None = None,
    project_id: int | None = None,
) -> dict[str, Any]:
    scoped_accts, scoped_acct_ids = _resolve_scoped_accounts(db, owner_uid, accounts, project_id, perm_scope)
    acct_map = {a.id: a for a in scoped_accts}
    cost_latest_raw = db.execute(
        select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(scoped_acct_ids))
    ).scalar()
    win_end = end_date or as_date_obj(cost_latest_raw) or date.today()
    win_start = start_date or (win_end - timedelta(days=max(1, days) - 1))

    parts = [p.strip() for p in row_key.split("|")]
    dim_filters = dict(zip(dims, parts))
    filter_aid: int | None = None
    filter_mid: str | None = None
    filter_proj: int | None = None
    filter_engine: str | None = None

    if "account" in dim_filters and dim_filters["account"].lstrip("-").isdigit():
        filter_aid = int(dim_filters["account"])
    if "project" in dim_filters and dim_filters["project"].lstrip("-").isdigit():
        filter_proj = int(dim_filters["project"])
    if "engine" in dim_filters:
        filter_engine = dim_filters["engine"]
    if "material" in dim_filters:
        filter_mid = dim_filters["material"]
    elif len(parts) == 1 and row_key.startswith("MAT_"):
        filter_mid = row_key

    target_accts = [
        a.id
        for a in scoped_accts
        if (filter_aid is None or a.id == filter_aid)
        and (filter_proj is None or (a.project_id or 0) == filter_proj)
        and (filter_engine is None or a.engine_type == filter_engine)
    ] or ([-1] if (filter_aid is not None or filter_proj is not None or filter_engine is not None) else scoped_acct_ids)

    daily_map: dict[str, dict[str, Any]] = {}
    if filter_mid:
        for r in db.execute(
            select(ReportMaterialDaily).where(
                ReportMaterialDaily.account_id.in_(target_accts),
                ReportMaterialDaily.material_id == filter_mid,
                ReportMaterialDaily.stat_date >= win_start,
                ReportMaterialDaily.stat_date <= win_end,
            )
        ).scalars().all():
            d_str = as_date_str(r.stat_date) or ""
            if not d_str:
                continue
            item = daily_map.setdefault(
                d_str,
                {"date": d_str, "cost": 0.0, "impressions": 0, "clicks": 0, "valid_leads": 0, "first_amount": 0.0, "all_amount": 0.0},
            )
            item["cost"] += float(r.cost or 0.0)
            item["impressions"] += int(r.impressions or 0)
            item["clicks"] += int(r.clicks or 0)
    else:
        for r in db.execute(
            select(ReportAccountDaily).where(
                ReportAccountDaily.account_id.in_(target_accts),
                ReportAccountDaily.stat_date >= win_start,
                ReportAccountDaily.stat_date <= win_end,
            )
        ).scalars().all():
            d_str = as_date_str(r.stat_date) or ""
            if not d_str:
                continue
            item = daily_map.setdefault(
                d_str,
                {"date": d_str, "cost": 0.0, "impressions": 0, "clicks": 0, "valid_leads": 0, "first_amount": 0.0, "all_amount": 0.0},
            )
            item["cost"] += float(r.cost or 0.0)
            item["impressions"] += int(r.impressions or 0)
            item["clicks"] += int(r.clicks or 0)

    lead_stmt = select(UnifiedLead).where(
        UnifiedLead.owner_user_id == owner_uid,
        UnifiedLead.account_id.in_(target_accts),
        UnifiedLead.lead_date >= win_start,
        UnifiedLead.lead_date <= win_end,
    )
    if filter_mid:
        lead_stmt = lead_stmt.where(UnifiedLead.material_id == filter_mid)
    leads = db.execute(lead_stmt.order_by(UnifiedLead.lead_date.desc(), UnifiedLead.id.desc())).scalars().all()
    for ld in leads:
        d_str = as_date_str(ld.lead_date) or ""
        if d_str and ld.is_valid_lead:
            item = daily_map.setdefault(
                d_str,
                {"date": d_str, "cost": 0.0, "impressions": 0, "clicks": 0, "valid_leads": 0, "first_amount": 0.0, "all_amount": 0.0},
            )
            item["valid_leads"] += 1

    ord_stmt = select(CrmOrder).where(
        CrmOrder.owner_user_id == owner_uid,
        CrmOrder.buy_date >= win_start,
        CrmOrder.buy_date <= win_end,
        CrmOrder.amount_yuan > 0,
    )
    if filter_mid:
        ord_stmt = ord_stmt.where(CrmOrder.material_id == filter_mid)
    orders_raw = db.execute(ord_stmt.order_by(CrmOrder.buy_date.desc(), CrmOrder.id.desc())).scalars().all()
    matched_orders: list[dict[str, Any]] = []
    for o in orders_raw:
        if o.account_id is not None and o.account_id not in target_accts:
            continue
        d_str = as_date_str(o.buy_date) or ""
        if d_str:
            item = daily_map.setdefault(
                d_str,
                {"date": d_str, "cost": 0.0, "impressions": 0, "clicks": 0, "valid_leads": 0, "first_amount": 0.0, "all_amount": 0.0},
            )
            item["all_amount"] += float(o.amount_yuan or 0.0)
            if o.is_first_order:
                item["first_amount"] += float(o.amount_yuan or 0.0)
        conv_days = max(0, (o.buy_date - o.lead_date).days) if o.lead_date else None
        matched_orders.append(
            {
                "external_order_id": o.external_order_id,
                "customer_id": o.customer_id,
                "account_name": (acct_map[o.account_id].internal_name or acct_map[o.account_id].advertiser_name)
                if o.account_id in acct_map
                else "-",
                "lead_date": as_date_str(o.lead_date),
                "buy_date": as_date_str(o.buy_date),
                "amount_yuan": round(float(o.amount_yuan), 2),
                "is_first_order": o.is_first_order,
                "attribution_type": o.attribution_type,
                "conv_days": conv_days,
            }
        )

    material_meta = None
    if filter_mid:
        mat = db.execute(
            select(CreativeMaterial).where(CreativeMaterial.owner_user_id == owner_uid, CreativeMaterial.material_id == filter_mid)
        ).scalars().first()
        if mat:
            material_meta = {
                "material_id": mat.material_id,
                "material_md5": mat.material_md5,
                "title": mat.title,
                "director": mat.director,
                "editor": mat.editor,
                "actor": mat.actor,
                "manual_tag": mat.manual_tag,
                "cover_url": mat.cover_url,
            }

    daily_trend = []
    for d_str in sorted(daily_map.keys()):
        row = daily_map[d_str]
        daily_trend.append(
            {
                "date": d_str,
                "cost": round(row["cost"], 2),
                "impressions": row["impressions"],
                "clicks": row["clicks"],
                "valid_leads": row["valid_leads"],
                "first_amount": round(row["first_amount"], 2),
                "all_amount": round(row["all_amount"], 2),
            }
        )

    return {
        "row_key": row_key,
        "dims": dims,
        "window": {"start": win_start.isoformat(), "end": win_end.isoformat()},
        "material": material_meta,
        "daily_trend": daily_trend,
        "recent_orders": matched_orders[:30],
        "recent_leads": [
            {
                "external_lead_id": l.external_lead_id,
                "channel_source": l.channel_source,
                "contact_masked": l.contact_masked,
                "cs_agent_name": l.cs_agent_name,
                "lead_date": as_date_str(l.lead_date),
                "is_valid_lead": l.is_valid_lead,
                "is_wecom_added": l.is_wecom_added,
            }
            for l in leads[:30]
        ],
    }
