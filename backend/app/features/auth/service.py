"""Auth business logic: login lockout, email normalization, member CRUD, role templates."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.auth import AuditLog, RoleTemplate, User, Workspace
from app.utils.audit import write_audit
from app.utils.perm import PAGES, allowed_pages, parse_perm_list
from app.utils.security import (
    decode_jwt,
    hash_password,
    normalize_email,
    sign_jwt,
    validate_password_strength,
    verify_password,
)

MAX_LOGIN_ATTEMPTS = 5
LOCK_MINUTES = 15
GENERIC_LOGIN_FAIL_MSG = "邮箱或密码错误，连续失败 5 次将锁定 15 分钟"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def serialize_user(user: User, include_catalog: bool = False) -> dict:
    data = {
        "id": user.id,
        "workspace_id": user.workspace_id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "perm_pages": parse_perm_list(user.perm_pages),
        "perm_accounts": parse_perm_list(user.perm_accounts),
        "role_template_id": user.role_template_id,
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
        "failed_login_count": user.failed_login_count,
        "locked_until": user.locked_until,
        "last_login_at": user.last_login_at,
        "allowed_pages": allowed_pages(user),
    }
    if include_catalog:
        data["page_catalog"] = {k: v["label"] for k, v in PAGES.items()}
    return data


def login_user(db: Session, email_raw: str, password: str, ip: str = "") -> dict:
    email = normalize_email(email_raw)
    user = db.execute(select(User).where(User.email == email)).scalars().first()
    now = _utcnow()

    if user is None:
        write_audit(db, workspace_id=None, user_id=None, action="login_failed", detail={"reason": "unknown_email", "email": email}, ip=ip)
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_FAIL_MSG)

    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已停用，请联系管理员")

    if user.locked_until and user.locked_until > now:
        remain_min = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
        raise HTTPException(status_code=423, detail=f"登录失败次数过多，请在 {remain_min} 分钟后重试或联系管理员解锁")

    if not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_LOGIN_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            db.commit()
            write_audit(db, workspace_id=user.workspace_id, user_id=user.id, action="login_locked", target_type="user", target_id=str(user.id), ip=ip)
            raise HTTPException(status_code=423, detail=f"登录失败次数过多，请在 {LOCK_MINUTES} 分钟后重试或联系管理员解锁")
        db.commit()
        write_audit(db, workspace_id=user.workspace_id, user_id=user.id, action="login_failed", target_type="user", target_id=str(user.id), ip=ip)
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_FAIL_MSG)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    db.commit()

    access_token = sign_jwt({"sub": str(user.id), "role": user.role}, "access")
    refresh_token = sign_jwt({"sub": str(user.id)}, "refresh")
    write_audit(db, workspace_id=user.workspace_id, user_id=user.id, action="login_success", target_type="user", target_id=str(user.id), ip=ip)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": serialize_user(user, include_catalog=True),
    }


def refresh_session(db: Session, refresh_token: str) -> dict:
    try:
        payload = decode_jwt(refresh_token, expected_type="refresh")
        user_id = int(payload["sub"])
    except Exception as exc:
        raise HTTPException(status_code=401, detail="刷新令牌无效或已过期") from exc

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="账号不存在或已停用")

    new_access = sign_jwt({"sub": str(user.id), "role": user.role}, "access")
    new_refresh = sign_jwt({"sub": str(user.id)}, "refresh")
    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",
        "user": serialize_user(user, include_catalog=True),
    }


def change_own_password(db: Session, user: User, old_password: str, new_password: str) -> None:
    if not verify_password(old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    validate_password_strength(new_password)
    if old_password == new_password:
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    db.commit()
    write_audit(db, workspace_id=user.workspace_id, user_id=user.id, action="change_password", target_type="user", target_id=str(user.id))


def create_member(db: Session, actor: User, req) -> dict:
    email = normalize_email(req.email)
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    if db.execute(select(User).where(User.email == email)).scalars().first():
        raise HTTPException(status_code=409, detail="该邮箱账号已存在")
    validate_password_strength(req.password)

    role = req.role
    perm_pages = req.perm_pages
    perm_accounts = req.perm_accounts
    tpl_id = req.role_template_id

    if tpl_id is not None:
        tpl = db.get(RoleTemplate, tpl_id)
        if not tpl:
            raise HTTPException(status_code=404, detail="指定的角色模板不存在")
        role = tpl.role
        perm_pages = parse_perm_list(tpl.perm_pages)
        perm_accounts = parse_perm_list(tpl.perm_accounts)

    ws = db.execute(select(Workspace).order_by(Workspace.id.asc())).scalars().first()
    ws_id = actor.workspace_id or (ws.id if ws else 1)

    user = User(
        workspace_id=ws_id,
        email=email,
        display_name=req.display_name.strip() or email.split("@")[0],
        password_hash=hash_password(req.password),
        role=role,
        perm_pages=json.dumps(perm_pages, ensure_ascii=False) if perm_pages is not None else None,
        perm_accounts=json.dumps(perm_accounts, ensure_ascii=False) if perm_accounts is not None else None,
        role_template_id=tpl_id,
        is_active=True,
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    write_audit(db, workspace_id=actor.workspace_id, user_id=actor.id, action="user_create", target_type="user", target_id=str(user.id), detail={"email": email, "role": role})
    return serialize_user(user)


def _ensure_remaining_admin(db: Session, target: User, new_role: str | None, new_active: bool | None) -> None:
    """Only enforce >=1 active admin when modifying/disabling/deleting an existing admin (Handbook 12 §2)."""
    was_active_admin = target.role == "admin" and target.is_active
    if not was_active_admin:
        return
    will_still_be_admin = (new_role if new_role is not None else target.role) == "admin"
    will_still_be_active = new_active if new_active is not None else target.is_active
    if will_still_be_admin and will_still_be_active:
        return
    other_admins = (
        db.execute(
            select(func.count(User.id)).where(
                User.role == "admin",
                User.is_active.is_(True),
                User.id != target.id,
            )
        ).scalar()
        or 0
    )
    if other_admins < 1:
        raise HTTPException(status_code=400, detail="系统至少必须保留一个启用状态的管理员")


def update_member(db: Session, actor: User, user_id: int, req) -> dict:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="成员不存在")

    if target.id == actor.id and (
        req.role is not None
        or req.perm_pages is not None
        or req.perm_accounts is not None
        or req.clear_perm_pages
        or req.clear_perm_accounts
        or req.is_active is False
    ):
        raise HTTPException(status_code=400, detail="不允许修改自己的角色、权限范围或停用自己")

    _ensure_remaining_admin(db, target, req.role, req.is_active)

    if req.display_name is not None:
        target.display_name = req.display_name.strip()
    if req.role is not None:
        target.role = req.role
        target.role_template_id = None
    if req.is_active is not None:
        target.is_active = req.is_active
    if req.clear_perm_pages:
        target.perm_pages = None
        target.role_template_id = None
    elif req.perm_pages is not None:
        target.perm_pages = json.dumps(req.perm_pages, ensure_ascii=False)
        target.role_template_id = None

    if req.clear_perm_accounts:
        target.perm_accounts = None
        target.role_template_id = None
    elif req.perm_accounts is not None:
        target.perm_accounts = json.dumps(req.perm_accounts, ensure_ascii=False)
        target.role_template_id = None

    if req.role_template_id is not None:
        tpl = db.get(RoleTemplate, req.role_template_id)
        if not tpl:
            raise HTTPException(status_code=404, detail="角色模板不存在")
        target.role = tpl.role
        target.perm_pages = tpl.perm_pages
        target.perm_accounts = tpl.perm_accounts
        target.role_template_id = tpl.id

    db.commit()
    db.refresh(target)
    write_audit(db, workspace_id=actor.workspace_id, user_id=actor.id, action="user_update", target_type="user", target_id=str(target.id))
    return serialize_user(target)


def delete_member(db: Session, actor: User, user_id: int) -> None:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="成员不存在")
    if target.id == actor.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    _ensure_remaining_admin(db, target, new_role="viewer", new_active=False)
    db.delete(target)
    db.commit()
    write_audit(db, workspace_id=actor.workspace_id, user_id=actor.id, action="user_delete", target_type="user", target_id=str(user_id))


def reset_member_password(db: Session, actor: User, user_id: int, new_password: str) -> None:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="成员不存在")
    validate_password_strength(new_password)
    target.password_hash = hash_password(new_password)
    target.must_change_password = True
    target.failed_login_count = 0
    target.locked_until = None
    db.commit()
    write_audit(db, workspace_id=actor.workspace_id, user_id=actor.id, action="user_reset_password", target_type="user", target_id=str(user_id))


def unlock_member(db: Session, actor: User, user_id: int) -> None:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="成员不存在")
    target.failed_login_count = 0
    target.locked_until = None
    db.commit()
    write_audit(db, workspace_id=actor.workspace_id, user_id=actor.id, action="user_unlock", target_type="user", target_id=str(user_id))


def list_role_templates(db: Session) -> list[dict]:
    rows = db.execute(select(RoleTemplate).order_by(RoleTemplate.id.asc())).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "role": r.role,
            "perm_pages": parse_perm_list(r.perm_pages),
            "perm_accounts": parse_perm_list(r.perm_accounts),
            "is_builtin": r.is_builtin,
        }
        for r in rows
    ]


def create_role_template(db: Session, req) -> dict:
    if db.execute(select(RoleTemplate).where(RoleTemplate.name == req.name.strip())).scalars().first():
        raise HTTPException(status_code=409, detail="模板名称已存在")
    tpl = RoleTemplate(
        name=req.name.strip(),
        description=req.description,
        role=req.role,
        perm_pages=json.dumps(req.perm_pages, ensure_ascii=False) if req.perm_pages is not None else None,
        perm_accounts=json.dumps(req.perm_accounts, ensure_ascii=False) if req.perm_accounts is not None else None,
        is_builtin=False,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return {
        "id": tpl.id,
        "name": tpl.name,
        "description": tpl.description,
        "role": tpl.role,
        "perm_pages": parse_perm_list(tpl.perm_pages),
        "perm_accounts": parse_perm_list(tpl.perm_accounts),
        "is_builtin": tpl.is_builtin,
    }


def list_audit_logs(db: Session, limit: int = 100) -> list[dict]:
    rows = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 500))).scalars().all()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "action": r.action,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "detail": r.detail,
            "ip": r.ip,
            "created_at": r.created_at.isoformat() + "Z",
        }
        for r in rows
    ]
