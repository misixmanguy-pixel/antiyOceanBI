"""Operation history timeline, LLM settings, and AI diagnosis router (/api/v1/history)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.history import service
from app.models.auth import User
from app.utils.guards import member_up
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/history", tags=["history"])


class LlmConfigUpdateRequest(BaseModel):
    provider_name: str = Field(default="openai-compatible", max_length=64)
    base_url: str = Field(default="", max_length=300)
    model_name: str = Field(default="gpt-4o-mini", max_length=120)
    api_key: str | None = None
    is_active: bool = True


class DiagnoseRequest(BaseModel):
    days: int = Field(default=14, ge=2, le=90)
    account_id: int | None = None
    question: str = Field(default="", max_length=500)


@router.get("/list")
def history_list(
    source_type: str = Query(default=""),
    account_id: int | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=180),
    limit: int = Query(default=100, ge=1, le=300),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.list_operation_history(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        source_type=source_type.strip(),
        account_id=account_id,
        days=days,
        limit=limit,
    )


@router.get("/llm-config")
def get_llm_config(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.get_llm_config(db, data_uid(user))


@router.put("/llm-config")
def update_llm_config(
    req: LlmConfigUpdateRequest,
    user: User = Depends(member_up),
    db: Session = Depends(get_db),
):
    return service.upsert_llm_config(
        db,
        data_uid(user),
        provider_name=req.provider_name,
        base_url=req.base_url,
        model_name=req.model_name,
        api_key=req.api_key,
        is_active=req.is_active,
    )


@router.post("/diagnose")
def run_diagnosis(
    req: DiagnoseRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.diagnose_anomalies(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        days=req.days,
        account_id=req.account_id,
        question=req.question,
    )
