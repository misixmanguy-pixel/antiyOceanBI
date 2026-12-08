"""CRM orders CSV import, first/renewal order recalculation, and monthly reconciliation (Handbook 05 §4.3 & 07 §2)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.crm_leads import CrmOrder, CrmSyncState, UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportMaterialDaily
from app.utils.crypto_feiyu import hash_contact


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def import_orders_csv(db: Session, owner_uid: int, csv_text: str) -> dict[str, Any]:
    """
    Import CRM orders CSV with idempotent upsert, contact hashing, paid/organic/unattributed
    classification, and chronological first-order recalculation (Handbook 07 §2).
    """
    cleaned = (csv_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="CSV 内容不能为空")

    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames or "external_order_id" not in reader.fieldnames or "amount_yuan" not in reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV 必须包含 external_order_id 与 amount_yuan 表头")

    # Precompute historically paid materials & top account per material
    acct_ids = [
        r[0]
        for r in db.execute(select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid)).all()
    ] or [-1]
    paid_mats = {
        str(r[0])
        for r in db.execute(
            select(ReportMaterialDaily.material_id)
            .where(ReportMaterialDaily.account_id.in_(acct_ids), ReportMaterialDaily.cost > 0)
            .distinct()
        ).all()
    }
    mat_top_acct: dict[str, int] = {}
    best_cost: dict[str, float] = {}
    for mid, aid, tot in db.execute(
        select(ReportMaterialDaily.material_id, ReportMaterialDaily.account_id, func.sum(ReportMaterialDaily.cost))
        .where(ReportMaterialDaily.account_id.in_(acct_ids))
        .group_by(ReportMaterialDaily.material_id, ReportMaterialDaily.account_id)
    ).all():
        if float(tot or 0.0) >= best_cost.get(str(mid), -1.0):
            best_cost[str(mid)] = float(tot or 0.0)
            mat_top_acct[str(mid)] = int(aid)

    imported = 0
    touched_customers: set[str] = set()
    latest_buy: date | None = None

    for row in reader:
        ext_id = str(row.get("external_order_id") or "").strip()
        if not ext_id:
            continue
        amt = float(row.get("amount_yuan") or 0.0)
        if amt <= 0:
            # Handbook 07 §2: 只认购买金额 > 0
            continue

        buy_dt = date.fromisoformat(str(row.get("buy_date") or date.today().isoformat())[:10])
        lead_raw = str(row.get("lead_date") or "").strip()[:10]
        lead_dt = date.fromisoformat(lead_raw) if lead_raw else None
        mat_id = str(row.get("material_id") or "").strip()
        cust_id = str(row.get("customer_id") or "").strip()
        contact_raw = str(row.get("contact") or "").strip()
        c_hash = hash_contact(contact_raw)

        # Try stitching missing material_id / account_id from UnifiedLead
        matched_lead = None
        if cust_id:
            matched_lead = db.execute(
                select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.customer_id == cust_id)
            ).scalars().first()
        if matched_lead is None and c_hash:
            matched_lead = db.execute(
                select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.contact_hash == c_hash)
            ).scalars().first()

        if matched_lead:
            if not mat_id:
                mat_id = matched_lead.material_id
            if not lead_dt:
                lead_dt = matched_lead.lead_date
            if not cust_id:
                cust_id = matched_lead.customer_id or f"HASH_{c_hash[:10]}"

        if mat_id and mat_id in paid_mats:
            attr_type = "paid"
            acct_id = (matched_lead.account_id if matched_lead and matched_lead.account_id else mat_top_acct.get(mat_id))
        elif mat_id:
            attr_type = "organic"
            acct_id = None
        else:
            attr_type = "unattributed"
            acct_id = None

        existing = db.execute(
            select(CrmOrder).where(CrmOrder.owner_user_id == owner_uid, CrmOrder.external_order_id == ext_id)
        ).scalars().first()
        if existing is None:
            existing = CrmOrder(
                owner_user_id=owner_uid,
                external_order_id=ext_id,
                buy_date=buy_dt,
                amount_yuan=amt,
            )
            db.add(existing)

        existing.customer_id = cust_id
        existing.contact_hash = c_hash
        existing.material_id = mat_id
        existing.account_id = acct_id
        existing.attribution_type = attr_type
        existing.lead_date = lead_dt
        existing.buy_date = buy_dt
        existing.amount_yuan = round(amt, 2)
        imported += 1

        if cust_id:
            touched_customers.add(cust_id)
        if latest_buy is None or buy_dt > latest_buy:
            latest_buy = buy_dt

    db.flush()

    # Infer is_first_order chronologically per customer (Handbook 07 §2: 续费按晚于首单日期推断)
    for cid in touched_customers:
        cust_orders = (
            db.execute(
                select(CrmOrder)
                .where(CrmOrder.owner_user_id == owner_uid, CrmOrder.customer_id == cid)
                .order_by(CrmOrder.buy_date.asc(), CrmOrder.id.asc())
            )
            .scalars()
            .all()
        )
        for idx, ord_obj in enumerate(cust_orders):
            ord_obj.is_first_order = idx == 0

    sync_state = db.execute(select(CrmSyncState).where(CrmSyncState.owner_user_id == owner_uid)).scalars().first()
    if sync_state is None:
        sync_state = CrmSyncState(owner_user_id=owner_uid)
        db.add(sync_state)
    sync_state.last_ok_at = _utcnow()
    if latest_buy and (sync_state.last_order_date is None or latest_buy > sync_state.last_order_date):
        sync_state.last_order_date = latest_buy
    sync_state.consecutive_failures = 0
    sync_state.last_error = ""

    db.commit()

    # 主动失效 ROI 缓存
    from app.features.effect.service import invalidate_effect_cache

    invalidate_effect_cache()

    return {"imported_rows": imported, "imported": imported, "customers_recalculated": len(touched_customers)}


def get_monthly_reconcile(db: Session, owner_uid: int) -> list[dict[str, Any]]:
    """Monthly row count & revenue reconciliation (Handbook 05 §4.3: count + amount must match!)."""
    orders = db.execute(
        select(CrmOrder).where(CrmOrder.owner_user_id == owner_uid).order_by(CrmOrder.buy_date.desc())
    ).scalars().all()
    buckets: dict[str, dict[str, Any]] = {}
    for o in orders:
        ym = o.buy_date.strftime("%Y-%m")
        item = buckets.setdefault(
            ym,
            {
                "month": ym,
                "order_count": 0,
                "total_amount": 0.0,
                "first_order_count": 0,
                "renewal_order_count": 0,
                "first_amount": 0.0,
                "renewal_amount": 0.0,
                "paid_amount": 0.0,
                "organic_amount": 0.0,
                "unattributed_amount": 0.0,
            },
        )
        item["order_count"] += 1
        amt = float(o.amount_yuan)
        item["total_amount"] = round(item["total_amount"] + amt, 2)
        if o.is_first_order:
            item["first_order_count"] += 1
            item["first_amount"] = round(item["first_amount"] + amt, 2)
        else:
            item["renewal_order_count"] += 1
            item["renewal_amount"] = round(item["renewal_amount"] + amt, 2)
        if o.attribution_type == "paid":
            item["paid_amount"] = round(item["paid_amount"] + amt, 2)
        elif o.attribution_type == "organic":
            item["organic_amount"] = round(item["organic_amount"] + amt, 2)
        else:
            item["unattributed_amount"] = round(item["unattributed_amount"] + amt, 2)

    return sorted(buckets.values(), key=lambda x: x["month"], reverse=True)
