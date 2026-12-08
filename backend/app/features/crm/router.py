"""CRM router (/api/v1/crm)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.crm import service
from app.models.auth import User
from app.utils.guards import member_up
from app.utils.scope import data_uid
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/crm", tags=["crm"])


class OrdersCsvImportRequest(BaseModel):
    csv_text: str = Field(min_length=1)


@router.post("/orders/import")
def import_orders(req: OrdersCsvImportRequest, user: User = Depends(member_up), db: Session = Depends(get_db)):
    return service.import_orders_csv(db, data_uid(user), req.csv_text)


@router.get("/reconcile")
def reconcile_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"items": service.get_monthly_reconcile(db, data_uid(user))}
