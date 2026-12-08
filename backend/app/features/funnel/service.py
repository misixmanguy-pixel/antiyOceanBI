"""Funnel, CS ranking, Webhook ingestion, and CAPI idempotent conversion dispatch."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import as_date_obj
from app.models.crm_leads import CapiEventLog, CrmOrder, UnifiedLead
from app.models.platform import AdAccount
from app.models.reports import ReportAccountDaily
from app.ocean_client.feiyu_capi import FeiyuAndCapiClient
from app.ocean_client.http import OceanApiError
from app.utils.crypto_feiyu import hash_contact, mask_contact

# 全漏斗唯一口径定义（Handbook 06 §10 教训：严禁一词多义）
FUNNEL_META: list[dict[str, str]] = [
    {"key": "impressions", "name": "广告曝光", "definition": "平台 T-1 广告展示次数"},
    {"key": "clicks", "name": "广告点击", "definition": "平台 T-1 广告点击次数"},
    {"key": "session_opened", "name": "进线开口", "definition": "私信会话建立/表单打开且有效开口数"},
    {"key": "valid_leads", "name": "客服有效留资", "definition": "经清洗去重后真实获取手机号或微信号的线索数（非平台估算）"},
    {"key": "wecom_added", "name": "企微成功加微", "definition": "企业微信获客助手/好友回调确认加上好友的线索数"},
    {"key": "first_orders", "name": "首单成交", "definition": "后端 CRM 首次购买金额 > 0 的客户单数"},
    {"key": "renewal_orders", "name": "复购/续费", "definition": "同一客户订单日期晚于首单的追加成交单数"},
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_funnel_summary(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    days: int = 7,
    accounts: list[int] | None = None,
) -> dict[str, Any]:
    stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if perm_scope is not None:
        stmt = stmt.where(AdAccount.id.in_(perm_scope))
    if accounts is not None:
        stmt = stmt.where(AdAccount.id.in_(accounts if accounts else [-1]))
    accts = db.execute(stmt).scalars().all()
    acct_ids = [a.id for a in accts] or [-1]

    latest_raw = db.execute(
        select(func.max(ReportAccountDaily.stat_date)).where(ReportAccountDaily.account_id.in_(acct_ids))
    ).scalar()
    end_dt = as_date_obj(latest_raw) or date.today()
    start_dt = end_dt - timedelta(days=max(1, days) - 1)

    rep_agg = db.execute(
        select(
            func.coalesce(func.sum(ReportAccountDaily.cost), 0.0),
            func.coalesce(func.sum(ReportAccountDaily.impressions), 0),
            func.coalesce(func.sum(ReportAccountDaily.clicks), 0),
        ).where(
            ReportAccountDaily.account_id.in_(acct_ids),
            ReportAccountDaily.stat_date >= start_dt,
            ReportAccountDaily.stat_date <= end_dt,
        )
    ).one()
    cost = float(rep_agg[0] or 0.0)
    impressions = int(rep_agg[1] or 0)
    clicks = int(rep_agg[2] or 0)

    leads = db.execute(
        select(UnifiedLead).where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(acct_ids),
            UnifiedLead.lead_date >= start_dt,
            UnifiedLead.lead_date <= end_dt,
        )
    ).scalars().all()

    session_opened = sum(1 for l in leads if l.session_opened)
    valid_leads = sum(1 for l in leads if l.is_valid_lead)
    wecom_added = sum(1 for l in leads if l.is_wecom_added)

    orders = db.execute(
        select(CrmOrder).where(
            CrmOrder.owner_user_id == owner_uid,
            CrmOrder.account_id.in_(acct_ids),
            CrmOrder.buy_date >= start_dt,
            CrmOrder.buy_date <= end_dt,
        )
    ).scalars().all()
    first_orders = sum(1 for o in orders if o.is_first_order and o.amount_yuan > 0)
    renewal_orders = sum(1 for o in orders if not o.is_first_order and o.amount_yuan > 0)

    stages = [
        {"key": "impressions", "name": "广告曝光", "count": impressions, "rate_from_prev": None, "unit_cost": None},
        {
            "key": "clicks",
            "name": "广告点击",
            "count": clicks,
            "rate_from_prev": round(clicks / impressions, 4) if impressions > 0 else None,
            "unit_cost": round(cost / clicks, 2) if clicks > 0 else None,
        },
        {
            "key": "session_opened",
            "name": "进线开口",
            "count": session_opened,
            "rate_from_prev": round(session_opened / clicks, 4) if clicks > 0 else None,
            "unit_cost": round(cost / session_opened, 2) if session_opened > 0 else None,
        },
        {
            "key": "valid_leads",
            "name": "客服有效留资",
            "count": valid_leads,
            "rate_from_prev": round(valid_leads / session_opened, 4) if session_opened > 0 else None,
            "unit_cost": round(cost / valid_leads, 2) if valid_leads > 0 else None,
        },
        {
            "key": "wecom_added",
            "name": "企微成功加微",
            "count": wecom_added,
            "rate_from_prev": round(wecom_added / valid_leads, 4) if valid_leads > 0 else None,
            "unit_cost": round(cost / wecom_added, 2) if wecom_added > 0 else None,
        },
        {
            "key": "first_orders",
            "name": "首单成交",
            "count": first_orders,
            "rate_from_prev": round(first_orders / wecom_added, 4) if wecom_added > 0 else None,
            "unit_cost": round(cost / first_orders, 2) if first_orders > 0 else None,
        },
        {
            "key": "renewal_orders",
            "name": "复购/续费",
            "count": renewal_orders,
            "rate_from_prev": round(renewal_orders / first_orders, 4) if first_orders > 0 else None,
            "unit_cost": None,
        },
    ]
    return {
        "window": {"start": start_dt.isoformat(), "end": end_dt.isoformat(), "days": days},
        "cost": round(cost, 2),
        "stages": stages,
    }


def get_cs_ranking(
    db: Session,
    owner_uid: int,
    *,
    perm_scope: list[int] | None,
    days: int = 7,
) -> list[dict[str, Any]]:
    stmt = select(AdAccount.id).where(AdAccount.owner_user_id == owner_uid, AdAccount.is_enabled.is_(True))
    if perm_scope is not None:
        stmt = stmt.where(AdAccount.id.in_(perm_scope))
    acct_ids = [r[0] for r in db.execute(stmt).all()] or [-1]

    latest_raw = db.execute(
        select(func.max(UnifiedLead.lead_date)).where(UnifiedLead.owner_user_id == owner_uid)
    ).scalar()
    end_dt = as_date_obj(latest_raw) or date.today()
    start_dt = end_dt - timedelta(days=max(1, days) - 1)

    leads = db.execute(
        select(UnifiedLead).where(
            UnifiedLead.owner_user_id == owner_uid,
            UnifiedLead.account_id.in_(acct_ids),
            UnifiedLead.lead_date >= start_dt,
            UnifiedLead.lead_date <= end_dt,
        )
    ).scalars().all()

    by_agent: dict[str, dict[str, Any]] = {}
    for l in leads:
        key = l.cs_agent_id or "unassigned"
        item = by_agent.setdefault(
            key,
            {
                "cs_agent_id": key,
                "cs_agent_name": l.cs_agent_name or "AI/待分配",
                "total_sessions": 0,
                "ai_sessions": 0,
                "opened_count": 0,
                "valid_lead_count": 0,
                "wecom_added_count": 0,
                "_resp_secs": [],
            },
        )
        item["total_sessions"] += 1
        if l.is_ai_handled:
            item["ai_sessions"] += 1
        if l.session_opened:
            item["opened_count"] += 1
        if l.is_valid_lead:
            item["valid_lead_count"] += 1
        if l.is_wecom_added:
            item["wecom_added_count"] += 1
        if l.first_response_sec is not None:
            item["_resp_secs"].append(int(l.first_response_sec))

    result = []
    for item in by_agent.values():
        secs = item.pop("_resp_secs")
        tot = item["total_sessions"]
        vl = item["valid_lead_count"]
        item["avg_first_response_sec"] = round(sum(secs) / len(secs), 1) if secs else None
        item["valid_lead_rate"] = round(vl / tot, 4) if tot > 0 else None
        item["wecom_rate"] = round(item["wecom_added_count"] / vl, 4) if vl > 0 else None
        result.append(item)

    result.sort(key=lambda r: (r["wecom_added_count"], r["valid_lead_count"]), reverse=True)
    return result


def ingest_webhook_lead(db: Session, owner_uid: int, channel_source: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Idempotent webhook ingestion (deduplicated by external_lead_id / Msg_Id)."""
    ext_id = str(payload.get("external_lead_id") or payload.get("msg_id") or payload.get("Msg_Id") or payload.get("clue_id") or "").strip()
    if not ext_id:
        raise HTTPException(status_code=400, detail="Webhook 缺少幂等主键 external_lead_id / msg_id / clue_id")

    existing = db.execute(
        select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.external_lead_id == ext_id)
    ).scalars().first()
    if existing is not None:
        return {"accepted": True, "deduplicated": True, "lead_id": existing.id}

    adv_id = str(payload.get("advertiser_id") or "").strip()
    acct = None
    if adv_id:
        acct = db.execute(
            select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.advertiser_id == adv_id)
        ).scalars().first()

    raw_contact = str(payload.get("phone") or payload.get("wechat") or payload.get("contact") or "")
    lead_dt_str = str(payload.get("lead_date") or "")[:10]
    lead_dt = date.fromisoformat(lead_dt_str) if lead_dt_str else date.today()

    lead = UnifiedLead(
        owner_user_id=owner_uid,
        external_lead_id=ext_id,
        channel_source=channel_source,
        clue_id=str(payload.get("clue_id") or ""),
        click_id=str(payload.get("click_id") or ""),
        advertiser_id=adv_id,
        account_id=acct.id if acct else None,
        platform_project_id=str(payload.get("project_id") or ""),
        platform_promotion_id=str(payload.get("promotion_id") or ""),
        material_id=str(payload.get("material_id") or ""),
        customer_id=str(payload.get("customer_id") or ""),
        contact_masked=mask_contact(raw_contact),
        contact_hash=hash_contact(raw_contact),
        cs_agent_id=str(payload.get("cs_agent_id") or ""),
        cs_agent_name=str(payload.get("cs_agent_name") or ""),
        is_ai_handled=bool(payload.get("is_ai_handled", False)),
        first_response_sec=int(payload["first_response_sec"]) if payload.get("first_response_sec") is not None else None,
        session_opened=bool(payload.get("session_opened", True)),
        is_valid_lead=bool(payload.get("is_valid_lead", bool(raw_contact))),
        is_wecom_added=bool(payload.get("is_wecom_added", False)),
        intention_level=str(payload.get("intention_level") or "normal"),
        lead_date=lead_dt,
        opened_at=_utcnow(),
        valid_lead_at=_utcnow() if bool(payload.get("is_valid_lead", bool(raw_contact))) else None,
        wecom_added_at=_utcnow() if bool(payload.get("is_wecom_added", False)) else None,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return {"accepted": True, "deduplicated": False, "lead_id": lead.id}


def stitch_wecom_callback(db: Session, owner_uid: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Match WeCom friend-added callback back to UnifiedLead via clue_id / click_id / contact_hash."""
    clue_id = str(payload.get("clue_id") or "").strip()
    click_id = str(payload.get("click_id") or "").strip()
    c_hash = hash_contact(str(payload.get("contact") or ""))

    lead = None
    if clue_id:
        lead = db.execute(
            select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.clue_id == clue_id)
        ).scalars().first()
    if lead is None and click_id:
        lead = db.execute(
            select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.click_id == click_id)
        ).scalars().first()
    if lead is None and c_hash:
        lead = db.execute(
            select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid, UnifiedLead.contact_hash == c_hash)
        ).scalars().first()

    if lead is None:
        return {"matched": False, "reason": "未找到匹配的广告进线记录"}

    lead.is_wecom_added = True
    lead.is_valid_lead = True
    lead.wecom_added_at = _utcnow()
    if payload.get("customer_id"):
        lead.customer_id = str(payload["customer_id"])
    db.commit()
    return {"matched": True, "lead_id": lead.id}


def dispatch_capi_event(
    db: Session,
    owner_uid: int,
    *,
    lead_id: int,
    event_type: str,
    target_channel: str = "EVENT_MANAGER",
    value_yuan: float = 0.0,
    mode: str = "DRY_RUN",
    capi_client: FeiyuAndCapiClient | None = None,
) -> dict[str, Any]:
    """Idempotent CAPI conversion dispatch with deduplication key `(lead_id, event_type, target_channel)`."""
    lead = db.get(UnifiedLead, lead_id)
    if not lead or lead.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="线索不存在")

    stable_ref = lead.clue_id or lead.click_id or lead.external_lead_id
    dedup_key = f"{owner_uid}:{target_channel}:{event_type}:{stable_ref}"
    existing = db.execute(select(CapiEventLog).where(CapiEventLog.dedup_key == dedup_key)).scalars().first()
    if existing is not None and existing.status in ("success", "dry_run"):
        return {
            "id": existing.id,
            "deduplicated": True,
            "status": existing.status,
            "mode": existing.mode,
            "dedup_key": existing.dedup_key,
        }

    log = existing or CapiEventLog(
        owner_user_id=owner_uid,
        lead_id=lead.id,
        dedup_key=dedup_key,
        target_channel=target_channel,
        event_type=event_type,
        click_id=lead.click_id,
        clue_id=lead.clue_id,
        value_yuan=value_yuan,
        mode=mode,
    )
    if mode == "DRY_RUN":
        log.status = "dry_run"
        log.dispatched_at = _utcnow()
        if existing is None:
            db.add(log)
        db.commit()
        db.refresh(log)
        return {"id": log.id, "deduplicated": False, "status": log.status, "mode": log.mode, "dedup_key": log.dedup_key}

    client = capi_client or FeiyuAndCapiClient()
    try:
        if not lead.click_id:
            raise OceanApiError("线索缺少 click_id，无法走 Event Manager 实时归因回传")
        res = client.send_conversion_event(
            event_type=event_type,
            click_id=lead.click_id,
            properties={"pay_amount": value_yuan} if value_yuan > 0 else None,
        )
        log.status = "success"
        log.platform_request_id = str(res.get("request_id") or "")
        log.dispatched_at = _utcnow()
    except Exception as exc:
        log.status = "failed"
        log.retry_count += 1
        log.error_message = str(exc)[:400]

    if existing is None:
        db.add(log)
    db.commit()
    db.refresh(log)
    return {"id": log.id, "deduplicated": False, "status": log.status, "mode": log.mode, "dedup_key": log.dedup_key}
