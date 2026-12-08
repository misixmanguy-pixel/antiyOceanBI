"""Materials hot-board router (/api/v1/materials). Static routes BEFORE /{material_id}."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.materials import service
from app.models.auth import User
from app.utils.guards import member_up
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/materials", tags=["materials"])


class MaterialTagRequest(BaseModel):
    manual_tag: str = ""


@router.get("/meta")
def materials_meta():
    return service.HOT_RULES_META


@router.get("/list")
def materials_list(
    board: str = Query(default="all", pattern="^(all|now|engaging|potential|past)$"),
    days: int = Query(default=7, ge=1, le=90),
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.query_materials_board(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        board=board,
        days=days,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get("/patterns")
def materials_patterns(
    days: int = Query(default=30, ge=1, le=180),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.analyze_title_patterns(db, data_uid(user), perm_scope=clamp_accounts(user), days=days)


@router.get("/export-pack")
def materials_export_pack(
    board: str = Query(default="all", pattern="^(all|now|engaging|potential|past)$"),
    days: int = Query(default=7, ge=1, le=90),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    payload = service.build_export_zip(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        board=board,
        days=days,
    )
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="materials_{board}_{days}d.zip"'},
    )


@router.post("/{material_id}/tag")
def update_material_tag(
    material_id: str,
    req: MaterialTagRequest,
    user: User = Depends(member_up),
    db: Session = Depends(get_db),
):
    return service.tag_material(db, data_uid(user), material_id, req.manual_tag)
