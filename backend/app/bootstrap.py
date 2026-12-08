"""Idempotent application bootstrap (default workspace, builtin role templates, optional env admin)."""

from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.auth import RoleTemplate, User, Workspace
from app.models.automation import AutomationGlobalConfig
from app.utils.perm import PAGES
from app.utils.security import hash_password, normalize_email


def ensure_bootstrap(db: Session) -> Workspace:
    settings = get_settings()

    ws = db.execute(select(Workspace).order_by(Workspace.id.asc())).scalars().first()
    if ws is None:
        ws = Workspace(name="默认工作区")
        db.add(ws)
        db.flush()

    # Builtin role templates (Handbook 12 §1.3)
    builtin_defs = [
        {
            "name": "管理员",
            "description": "全部页面与全部账号数据，含成员与系统设置权限",
            "role": "admin",
            "perm_pages": None,
            "perm_accounts": None,
        },
        {
            "name": "投放运营",
            "description": "可查看 BI、ROI、漏斗、素材与配置盯盘规则（不含系统与成员管理）",
            "role": "member",
            "perm_pages": json.dumps(list(PAGES.keys()), ensure_ascii=False),
            "perm_accounts": None,
        },
        {
            "name": "只读分析",
            "description": "可查看所有报表与留资看板，禁止任何修改或平台写操作",
            "role": "viewer",
            "perm_pages": json.dumps(["overview", "effect", "funnel", "materials"], ensure_ascii=False),
            "perm_accounts": None,
        },
    ]
    for item in builtin_defs:
        existing_tpl = db.execute(select(RoleTemplate).where(RoleTemplate.name == item["name"])).scalars().first()
        if existing_tpl is None:
            db.add(
                RoleTemplate(
                    name=item["name"],
                    description=item["description"],
                    role=item["role"],
                    perm_pages=item["perm_pages"],
                    perm_accounts=item["perm_accounts"],
                    is_builtin=True,
                )
            )

    # Optional env-based first admin creation (NEVER uses hardcoded password in code)
    admin_count = db.execute(select(func.count(User.id)).where(User.role == "admin")).scalar() or 0
    if admin_count == 0 and settings.bootstrap_admin_email and settings.bootstrap_admin_password:
        email = normalize_email(settings.bootstrap_admin_email)
        admin_user = User(
            workspace_id=ws.id,
            email=email,
            display_name="系统管理员",
            password_hash=hash_password(settings.bootstrap_admin_password),
            role="admin",
            perm_pages=None,
            perm_accounts=None,
            is_active=True,
            must_change_password=False,
        )
        db.add(admin_user)
        db.flush()
        if not ws.owner_user_id:
            ws.owner_user_id = admin_user.id

    if not ws.owner_user_id:
        first_user = db.execute(select(User).order_by(User.id.asc())).scalars().first()
        if first_user:
            ws.owner_user_id = first_user.id

    if ws.owner_user_id:
        cfg = db.execute(
            select(AutomationGlobalConfig).where(AutomationGlobalConfig.owner_user_id == ws.owner_user_id)
        ).scalars().first()
        if cfg is None:
            db.add(
                AutomationGlobalConfig(
                    owner_user_id=ws.owner_user_id,
                    kill_switch_enabled=settings.automation_kill_switch_default,
                    freeze_on_selfcheck_unhealthy=settings.automation_freeze_on_unhealthy,
                    max_daily_ops_per_account=settings.automation_max_daily_ops_per_account,
                    max_daily_budget_delta_pct=settings.automation_max_daily_budget_delta_pct,
                )
            )

    db.commit()
    return ws
