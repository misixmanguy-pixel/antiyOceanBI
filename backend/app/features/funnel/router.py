"""Funnel, CS ranking, Leads, CAPI, and Webhook routers."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.funnel import service
from app.models.auth import User
from app.models.crm_leads import CapiEventLog, UnifiedLead
from app.utils.guards import member_up
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

funnel_router = APIRouter(prefix="/api/v1/funnel", tags=["funnel"])
leads_router = APIRouter(prefix="/api/v1/leads", tags=["leads"])
capi_router = APIRouter(prefix="/api/v1/capi", tags=["capi"])
webhooks_router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


class CapiDispatchRequest(BaseModel):
    lead_id: int
    event_type: str = "consult_clue"
    target_channel: str = "EVENT_MANAGER"
    value_yuan: float = 0.0
    mode: str = "DRY_RUN"


@funnel_router.get("/meta")
def funnel_meta():
    return {"stages": service.FUNNEL_META}


@funnel_router.get("/summary")
def funnel_summary(
    days: int = Query(default=7, ge=1, le=90),
    accounts: list[int] | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.get_funnel_summary(db, data_uid(user), perm_scope=clamp_accounts(user), days=days, accounts=accounts)


@funnel_router.get("/cs-ranking")
def cs_ranking(
    days: int = Query(default=7, ge=1, le=90),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return {"items": service.get_cs_ranking(db, data_uid(user), perm_scope=clamp_accounts(user), days=days)}


@leads_router.get("")
def list_leads(
    q: str = Query(default=""),
    channel: str = Query(default=""),
    valid_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user)
    stmt = select(UnifiedLead).where(UnifiedLead.owner_user_id == owner_uid)
    if acct_scope is not None:
        stmt = stmt.where(UnifiedLead.account_id.in_(acct_scope))
    if channel:
        stmt = stmt.where(UnifiedLead.channel_source == channel)
    if valid_only:
        stmt = stmt.where(UnifiedLead.is_valid_lead.is_(True))
    rows = db.execute(stmt.order_by(UnifiedLead.lead_date.desc(), UnifiedLead.id.desc())).scalars().all()
    if q.strip():
        ql = q.strip().lower()
        rows = [
            r
            for r in rows
            if ql in r.contact_masked.lower()
            or ql in r.cs_agent_name.lower()
            or ql in r.material_id.lower()
            or ql in r.clue_id.lower()
        ]
    total = len(rows)
    start_idx = (page - 1) * page_size
    page_rows = rows[start_idx : start_idx + page_size]
    return {
        "pagination": {"page": page, "page_size": page_size, "total": total},
        "items": [
            {
                "id": l.id,
                "channel_source": l.channel_source,
                "clue_id": l.clue_id,
                "click_id": l.click_id,
                "advertiser_id": l.advertiser_id,
                "material_id": l.material_id,
                "contact_masked": l.contact_masked,
                "cs_agent_name": l.cs_agent_name,
                "is_ai_handled": l.is_ai_handled,
                "first_response_sec": l.first_response_sec,
                "session_opened": l.session_opened,
                "is_valid_lead": l.is_valid_lead,
                "is_wecom_added": l.is_wecom_added,
                "intention_level": l.intention_level,
                "lead_date": l.lead_date.isoformat(),
            }
            for l in page_rows
        ],
    }


@capi_router.get("/logs")
def list_capi_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    total = db.execute(select(func.count(CapiEventLog.id)).where(CapiEventLog.owner_user_id == owner_uid)).scalar() or 0
    rows = db.execute(
        select(CapiEventLog)
        .where(CapiEventLog.owner_user_id == owner_uid)
        .order_by(CapiEventLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()
    return {
        "pagination": {"page": page, "page_size": page_size, "total": int(total)},
        "items": [
            {
                "id": c.id,
                "lead_id": c.lead_id,
                "dedup_key": c.dedup_key,
                "target_channel": c.target_channel,
                "event_type": c.event_type,
                "value_yuan": c.value_yuan,
                "mode": c.mode,
                "status": c.status,
                "retry_count": c.retry_count,
                "error_message": c.error_message,
                "created_at": c.created_at.isoformat() + "Z",
                "dispatched_at": c.dispatched_at.isoformat() + "Z" if c.dispatched_at else None,
            }
            for c in rows
        ],
    }


@capi_router.post("/dispatch")
def dispatch_capi(req: CapiDispatchRequest, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.dispatch_capi_event(
        db,
        data_uid(user),
        lead_id=req.lead_id,
        event_type=req.event_type,
        target_channel=req.target_channel,
        value_yuan=req.value_yuan,
        mode=req.mode,
    )


@webhooks_router.post("/douyin-im")
def webhook_douyin_im(payload: dict, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.ingest_webhook_lead(db, data_uid(user), "douyin_im", payload)


@webhooks_router.post("/cs-saas")
def webhook_cs_saas(payload: dict, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.ingest_webhook_lead(db, data_uid(user), "cs_saas", payload)


@webhooks_router.post("/wecom-acquisition")
def webhook_wecom(payload: dict, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.stitch_wecom_callback(db, data_uid(user), payload)
