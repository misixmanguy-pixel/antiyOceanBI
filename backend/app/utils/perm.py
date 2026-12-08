"""Orthogonal permissions (role x page x account scope) with -1 sentinel (Handbook 12 §1)."""

from __future__ import annotations

import json
from typing import Any

# 页面权限唯一注册表：前端菜单与后端网关路由前缀共用此定义
PAGES: dict[str, dict[str, Any]] = {
    "overview": {"label": "驾驶舱总览", "prefixes": ["/api/v1/reports", "/api/v1/realtime"]},
    "effect": {"label": "投放效果 ROI", "prefixes": ["/api/v1/effect", "/api/v1/crm"]},
    "funnel": {"label": "客服留资与 CAPI", "prefixes": ["/api/v1/funnel", "/api/v1/leads", "/api/v1/capi"]},
    "materials": {"label": "爆款榜与潜力素材", "prefixes": ["/api/v1/materials"]},
    "automation": {"label": "自动化盯盘中台", "prefixes": ["/api/v1/automation", "/api/v1/history"]},
    "accounts": {"label": "账户与凭证管理", "prefixes": []},  # 公共 /accounts 靠账号范围收窄
    "sync": {"label": "同步与自检", "prefixes": ["/api/v1/sync"]},
}

# 永远放行的基础接口（否则受限成员连账号下拉、个人状态都打不开）
ALWAYS_ALLOWED_PREFIXES = (
    "/api/v1/health",
    "/api/v1/ready",
    "/api/v1/auth",
    "/api/v1/accounts",
    "/api/v1/projects",
    "/api/v1/system/selfcheck",
)


def parse_perm_list(raw: str | list[Any] | None) -> list[Any] | None:
    """
    Parse perm_pages or perm_accounts JSON column safely.
    - None -> None (unrestricted)
    - JSON array -> list
    - Corrupted JSON -> [] (fail closed, NEVER open!)
    """
    if raw is None:
        return None
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return []
        try:
            parsed = json.loads(stripped)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def allowed_pages(user: Any) -> list[str] | None:
    """Return None if unrestricted (admin or perm_pages is NULL), else list of page keys."""
    if getattr(user, "role", None) == "admin":
        return None
    pages = parse_perm_list(getattr(user, "perm_pages", None))
    if pages is None:
        return None
    return [str(p) for p in pages if str(p) in PAGES]


def page_denied(user: Any, request_path: str) -> bool:
    """
    Check whether user is denied access to request_path based on perm_pages.
    Note: Admin-only endpoints (/users, /apps, /system/info) are gated separately by require_role('admin').
    """
    if getattr(user, "role", None) == "admin":
        return False
    for prefix in ALWAYS_ALLOWED_PREFIXES:
        if request_path.startswith(prefix):
            return False

    user_pages = allowed_pages(user)
    if user_pages is None:
        return False

    matched_page_keys: list[str] = []
    for page_key, cfg in PAGES.items():
        for prefix in cfg["prefixes"]:
            if request_path.startswith(prefix):
                matched_page_keys.append(page_key)
                break

    if not matched_page_keys:
        # 不属于受管业务页面的路径交由路由自身角色守卫处理
        return False

    return not any(k in user_pages for k in matched_page_keys)


def clamp_accounts(user: Any, requested_ids: list[int] | None = None) -> list[int] | None:
    """
    Restrict requested advertiser/account primary keys to user's authorized scope.
    CRITICAL (Handbook 12 §1.1):
    - Return None -> unrestricted (admin or perm_accounts is NULL, AND no requested_ids)
    - Return [-1] -> empty/unauthorized set! NEVER return [] because downstream `if account_ids:` treats [] as ALL!
    """
    req_clean: list[int] | None = None
    if requested_ids is not None:
        req_clean = []
        for item in requested_ids:
            try:
                req_clean.append(int(item))
            except (TypeError, ValueError):
                continue
        if len(requested_ids) > 0 and len(req_clean) == 0:
            return [-1]
        if len(requested_ids) == 0:
            req_clean = []

    if getattr(user, "role", None) == "admin":
        if req_clean is None:
            return None
        return req_clean if len(req_clean) > 0 else [-1]

    raw_perm = getattr(user, "perm_accounts", None)
    perm_list = parse_perm_list(raw_perm)

    # perm_accounts == NULL -> unrestricted account scope
    if perm_list is None:
        if req_clean is None:
            return None
        return req_clean if len(req_clean) > 0 else [-1]

    # Explicit perm_accounts list (including [] or bad JSON)
    allowed_set: set[int] = set()
    for val in perm_list:
        try:
            allowed_set.add(int(val))
        except (TypeError, ValueError):
            continue

    if not allowed_set:
        return [-1]

    if req_clean is None:
        return sorted(allowed_set)

    if len(req_clean) == 0:
        return [-1]

    intersection = sorted(allowed_set.intersection(req_clean))
    return intersection if intersection else [-1]
