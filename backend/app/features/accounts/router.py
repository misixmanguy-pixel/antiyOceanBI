"""Ad accounts router (/api/v1/accounts) and projects router (/api/v1/projects)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.models.platform import AdAccount, Project
from app.models.reports import ReportAccountDaily
from app.utils.guards import member_up
from app.utils.perm import clamp_accounts
from app.utils.scope import data_uid
from app.utils.security import get_current_user

accounts_router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])
projects_router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


class AccountLabelUpdate(BaseModel):
    internal_name: str = ""
    manager_name: str = ""
    project_id: int | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


@accounts_router.get("/team-stats")
def team_stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user)
    stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid)
    if acct_scope is not None:
        stmt = stmt.where(AdAccount.id.in_(acct_scope))
    accounts = db.execute(stmt).scalars().all()
    acct_ids = [a.id for a in accounts] or [-1]

    cost_rows = db.execute(
        select(ReportAccountDaily.account_id, func.coalesce(func.sum(ReportAccountDaily.cost), 0.0))
        .where(ReportAccountDaily.account_id.in_(acct_ids))
        .group_by(ReportAccountDaily.account_id)
    ).all()
    cost_map = {int(aid): float(c) for aid, c in cost_rows}

    by_manager: dict[str, dict] = {}
    for a in accounts:
        mgr = a.manager_name or "未分配"
        entry = by_manager.setdefault(mgr, {"manager_name": mgr, "account_count": 0, "total_cost": 0.0, "total_balance": 0.0})
        entry["account_count"] += 1
        entry["total_cost"] = round(entry["total_cost"] + cost_map.get(a.id, 0.0), 2)
        entry["total_balance"] = round(entry["total_balance"] + float(a.balance_yuan or 0.0), 2)
    return {"items": sorted(by_manager.values(), key=lambda x: x["total_cost"], reverse=True)}


@accounts_router.get("")
def list_accounts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user)
    stmt = select(AdAccount).where(AdAccount.owner_user_id == owner_uid)
    if acct_scope is not None:
        stmt = stmt.where(AdAccount.id.in_(acct_scope))
    rows = db.execute(stmt.order_by(AdAccount.id.asc())).scalars().all()
    proj_map = {
        p.id: p.name
        for p in db.execute(select(Project).where(Project.owner_user_id == owner_uid)).scalars().all()
    }
    return {
        "items": [
            {
                "id": a.id,
                "advertiser_id": a.advertiser_id,
                "advertiser_name": a.advertiser_name,
                "engine_type": a.engine_type,
                "internal_name": a.internal_name,
                "manager_name": a.manager_name,
                "project_id": a.project_id,
                "project_name": proj_map.get(a.project_id, "") if a.project_id else "",
                "is_enabled": a.is_enabled,
                "balance_yuan": round(float(a.balance_yuan), 2),
                "active_quota_used": a.active_quota_used,
                "active_quota_limit": a.active_quota_limit,
            }
            for a in rows
        ]
    }


@accounts_router.put("/{account_id}/label")
def update_account_label(
    account_id: int,
    req: AccountLabelUpdate,
    user: User = Depends(member_up),
    db: Session = Depends(get_db),
):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, [account_id])
    if acct_scope == [-1]:
        raise HTTPException(status_code=403, detail="无权修改该账户标签")
    acct = db.get(AdAccount, account_id)
    if not acct or acct.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="广告账户不存在")
    acct.internal_name = req.internal_name.strip()
    acct.manager_name = req.manager_name.strip()
    acct.project_id = req.project_id
    db.commit()
    return {"ok": True}


@accounts_router.post("/{account_id}/toggle")
def toggle_account(account_id: int, user: User = Depends(member_up), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    acct_scope = clamp_accounts(user, [account_id])
    if acct_scope == [-1]:
        raise HTTPException(status_code=403, detail="无权操作该账户")
    acct = db.get(AdAccount, account_id)
    if not acct or acct.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="广告账户不存在")
    acct.is_enabled = not acct.is_enabled
    db.commit()
    return {"id": acct.id, "is_enabled": acct.is_enabled}


@accounts_router.get("/oauth/callback")
def oauth_callback_hint(
    auth_code: str = Query(default=""),
    code: str = Query(default=""),
    state: str = Query(default=""),
    db: Session = Depends(get_db),
):
    from app.config import get_settings
    from app.features.apps import service as apps_service
    from app.utils.security import decode_jwt

    final_code = (auth_code or code or "").strip()
    if final_code and state and get_settings().can_run_token_refresh:
        try:
            payload = decode_jwt(state, expected_type="state")
            uid = int(payload.get("user_id") or 0)
            cred_id = int(payload.get("credential_id") or 0)
            usr = db.get(User, uid) if uid else None
            if usr and cred_id:
                res = apps_service.bind_auth_code(
                    db,
                    data_uid(usr),
                    cred_id,
                    final_code,
                    trigger_source="oauth_callback",
                )
                return {
                    "bound": True,
                    "credential_id": cred_id,
                    "auth_code": final_code,
                    "message": "授权回调自动换取令牌成功，已纳入 TokenKeeper 自动保活",
                    **res,
                }
        except Exception as exc:
            return {
                "bound": False,
                "auth_code": final_code,
                "state": state,
                "message": f"回调自动绑定未完成，可复制回调地址到「API 接入与令牌中心」手动提交：{exc}",
            }

    return {"bound": False, "auth_code": final_code, "state": state, "message": "请在「API 接入与令牌中心」完成或确认授权绑定"}


@projects_router.get("")
def list_projects(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    rows = db.execute(select(Project).where(Project.owner_user_id == owner_uid).order_by(Project.id.asc())).scalars().all()
    return {"items": [{"id": p.id, "name": p.name, "description": p.description} for p in rows]}


@projects_router.post("")
def create_project(req: ProjectCreate, user: User = Depends(member_up), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    name = req.name.strip()
    if db.execute(select(Project).where(Project.owner_user_id == owner_uid, Project.name == name)).scalars().first():
        raise HTTPException(status_code=409, detail="项目名称已存在")
    p = Project(owner_user_id=owner_uid, name=name, description=req.description.strip())
    db.add(p)
    db.commit()
    db.refresh(p)
    return {"id": p.id, "name": p.name, "description": p.description}


@projects_router.patch("/{project_id}")
def update_project(project_id: int, req: ProjectUpdate, user: User = Depends(member_up), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    p = db.get(Project, project_id)
    if not p or p.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="项目不存在")
    if req.name is not None:
        new_name = req.name.strip()
        if not new_name:
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        dup = db.execute(
            select(Project).where(Project.owner_user_id == owner_uid, Project.name == new_name, Project.id != project_id)
        ).scalars().first()
        if dup:
            raise HTTPException(status_code=409, detail="目标项目名称已存在")
        p.name = new_name
    if req.description is not None:
        p.description = req.description.strip()
    db.commit()
    return {"id": p.id, "name": p.name, "description": p.description}


@projects_router.delete("/{project_id}")
def delete_project(project_id: int, user: User = Depends(member_up), db: Session = Depends(get_db)):
    owner_uid = data_uid(user)
    p = db.get(Project, project_id)
    if not p or p.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="项目不存在")
    for acct in db.execute(select(AdAccount).where(AdAccount.project_id == project_id)).scalars().all():
        acct.project_id = None
    db.flush()
    db.delete(p)
    db.commit()
    return {"ok": True}
