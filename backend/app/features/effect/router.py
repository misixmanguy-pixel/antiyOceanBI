"""Four-caliber ROI router (/api/v1/effect)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.effect import service
from app.models.auth import User
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/effect", tags=["effect"])


@router.get("/meta")
def effect_meta(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return service.get_effect_meta(db, data_uid(user), clamp_accounts(user))


@router.get("/summary")
def effect_summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    days: int = Query(default=7, ge=1, le=180),
    truncate_to_cost_latest: bool = Query(default=True),
    accounts: list[int] | None = Query(default=None),
    project_id: int | None = Query(default=None),
    dims: list[str] | None = Query(default=None),
    zero_order: str = Query(default="all", pattern="^(all|zero|has_order)$"),
    q: str = Query(default=""),
    sort_by: str = Query(default="cost"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.query_effect_summary(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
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


@router.get("/export")
def effect_export(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    days: int = Query(default=7, ge=1, le=180),
    accounts: list[int] | None = Query(default=None),
    project_id: int | None = Query(default=None),
    dims: list[str] | None = Query(default=None),
    zero_order: str = Query(default="all", pattern="^(all|zero|has_order)$"),
    q: str = Query(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = service.query_effect_summary(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        start_date=start_date,
        end_date=end_date,
        days=days,
        accounts=accounts,
        project_id=project_id,
        dims=dims,
        zero_order=zero_order,
        q=q,
        page=1,
        page_size=5000,
    )
    csv_bytes = service.export_effect_csv(res)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="effect_roi_export.csv"'},
    )


@router.get("/weekly-trend")
def effect_weekly_trend(
    accounts: list[int] | None = Query(default=None),
    project_id: int | None = Query(default=None),
    weeks: int = Query(default=8, ge=1, le=26),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.query_weekly_trend(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        accounts=accounts,
        project_id=project_id,
        weeks=weeks,
    )


@router.get("/detail/{row_key:path}")
def effect_row_detail(
    row_key: str,
    dims: list[str] | None = Query(default=None),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    days: int = Query(default=7, ge=1, le=180),
    accounts: list[int] | None = Query(default=None),
    project_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return service.query_effect_detail(
        db,
        data_uid(user),
        perm_scope=clamp_accounts(user),
        row_key=row_key,
        dims=dims or ["material"],
        start_date=start_date,
        end_date=end_date,
        days=days,
        accounts=accounts,
        project_id=project_id,
    )
