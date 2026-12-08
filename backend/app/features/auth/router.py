"""Auth API router (/api/v1/auth)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.features.auth import service
from app.features.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    RefreshRequest,
    ResetPasswordRequest,
    RoleTemplateCreate,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.models.auth import User
from app.utils.guards import admin_only
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_auth_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key="bi_access_token",
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.jwt_access_minutes * 60,
        path="/",
    )


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else ""
    res = service.login_user(db, req.email, req.password, ip=ip)
    _set_auth_cookie(response, res["access_token"])
    return res


@router.post("/refresh")
def refresh(req: RefreshRequest, response: Response, db: Session = Depends(get_db)):
    res = service.refresh_session(db, req.refresh_token)
    _set_auth_cookie(response, res["access_token"])
    return res


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("bi_access_token", path="/")
    return {"ok": True}


@router.get("/session")
def session_status(request: Request, db: Session = Depends(get_db)):
    from app.utils.security import _extract_candidate_tokens, decode_jwt

    for tok in _extract_candidate_tokens(request):
        try:
            payload = decode_jwt(tok, expected_type="access")
            user = db.get(User, int(payload["sub"]))
            if user and user.is_active:
                return {"authenticated": True, "user": service.serialize_user(user, include_catalog=True)}
        except Exception:
            continue
    return {"authenticated": False, "user": None}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return service.serialize_user(user, include_catalog=True)


@router.post("/change-password")
def change_password(req: ChangePasswordRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    service.change_own_password(db, user, req.old_password, req.new_password)
    return {"ok": True}


@router.get("/users")
def list_users(_admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.execute(select(User).order_by(User.id.asc())).scalars().all()
    return {"items": [service.serialize_user(u) for u in rows]}


@router.post("/users")
def create_user(req: UserCreateRequest, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.create_member(db, admin, req)


@router.patch("/users/{user_id}")
def update_user(user_id: int, req: UserUpdateRequest, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.update_member(db, admin, user_id, req)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    service.delete_member(db, admin, user_id)
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, req: ResetPasswordRequest, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    service.reset_member_password(db, admin, user_id, req.new_password)
    return {"ok": True}


@router.post("/users/{user_id}/unlock")
def unlock_user(user_id: int, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    service.unlock_member(db, admin, user_id)
    return {"ok": True}


@router.get("/role-templates")
def get_role_templates(_admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"items": service.list_role_templates(db)}


@router.post("/role-templates")
def create_role_template(req: RoleTemplateCreate, _admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return service.create_role_template(db, req)


@router.get("/audit-logs")
def get_audit_logs(limit: int = 100, _admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"items": service.list_audit_logs(db, limit=limit)}
