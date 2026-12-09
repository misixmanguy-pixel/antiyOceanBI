"""Apps API router (/api/v1/apps). Static paths declared BEFORE /{cred_id}."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.features.apps import service
from app.features.apps.schemas import (
    AppCredentialCreate,
    AppCredentialUpdate,
    BindAuthCodeRequest,
    KeepalivePolicyUpdate,
    QuickConnectRequest,
)
from app.models.auth import User
from app.utils.guards import admin_only, require_token_writer
from app.utils.scope import data_uid

router = APIRouter(prefix="/api/v1/apps", tags=["apps"])


# 静态路径必须声明在 /{cred_id} 之前（Handbook 03 §2.1）
@router.get("/token-status")
def token_status(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"items": service.get_token_status(db, data_uid(admin))}


@router.get("/keepalive-policy")
def get_keepalive_policy(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.get_keepalive_overview(db, data_uid(admin))


@router.put("/keepalive-policy")
def put_keepalive_policy(req: KeepalivePolicyUpdate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.update_keepalive_policy(db, data_uid(admin), req)


@router.post("/quick-connect")
def quick_connect(req: QuickConnectRequest, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.quick_connect_app(db, data_uid(admin), admin.id, req)


@router.post("/keepalive", dependencies=[Depends(require_token_writer)])
def trigger_keepalive(
    force: bool = False,
    credential_id: int | None = Query(default=None),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    return service.run_keepalive_once(
        db,
        owner_uid=data_uid(admin),
        force=force,
        credential_id=credential_id,
        trigger_source="manual",
    )


@router.get("")
def list_apps(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"items": service.list_credentials(db, data_uid(admin))}


@router.post("")
def create_app(req: AppCredentialCreate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.create_credential(db, data_uid(admin), req)


@router.put("/{cred_id}")
def update_app(cred_id: int, req: AppCredentialUpdate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.update_credential(db, data_uid(admin), cred_id, req)


@router.delete("/{cred_id}")
def delete_app(cred_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    service.delete_credential(db, data_uid(admin), cred_id)
    return {"ok": True}


@router.get("/{cred_id}/authorize-url")
def get_authorize_url(cred_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.generate_authorize_url(db, data_uid(admin), admin.id, cred_id)


@router.post("/{cred_id}/verify")
def verify_app(cred_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.verify_credential(db, data_uid(admin), cred_id)


@router.post("/{cred_id}/bind", dependencies=[Depends(require_token_writer)])
def bind_app(cred_id: int, req: BindAuthCodeRequest, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.bind_auth_code(
        db,
        data_uid(admin),
        cred_id,
        req.auth_code_or_url,
        subject_key=req.subject_key,
    )
