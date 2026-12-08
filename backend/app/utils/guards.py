"""Role guards, runtime environment guards, and safe CSV export helpers."""

from __future__ import annotations

from fastapi import Depends, HTTPException

from app.config import get_settings
from app.utils.security import get_current_user


def require_role(*allowed_roles: str):
    def _dep(user=Depends(get_current_user)):
        if user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail=f"需要权限角色: {', '.join(allowed_roles)}")
        return user

    return _dep


admin_only = require_role("admin")
member_up = require_role("admin", "member")


def require_token_writer():
    """Guard endpoints that may perform sensitive platform token operations (Handbook 03 §2.3 & 04 §3)."""
    settings = get_settings()
    if settings.bi_role == "api":
        raise HTTPException(
            status_code=403,
            detail="无状态 API 节点禁止直接刷新平台 Token，请由唯一 Worker 节点或本地调试模式执行",
        )


def escape_csv_cell(value: object) -> str:
    """Prevent CSV formula injection (= + - @ \\t \\r) per Handbook 03 §2.6."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text
