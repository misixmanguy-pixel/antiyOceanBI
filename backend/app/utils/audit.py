"""Best-effort audit logging helper (never breaks main request flow on audit failure)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session


def write_audit(
    db: Session,
    *,
    workspace_id: int | None,
    user_id: int | None,
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: dict[str, Any] | str | None = None,
    ip: str = "",
) -> None:
    from app.models.auth import AuditLog

    try:
        detail_str = (
            json.dumps(detail, ensure_ascii=False)
            if isinstance(detail, dict)
            else str(detail or "")
        )
        log = AuditLog(
            workspace_id=workspace_id,
            user_id=user_id,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            detail=detail_str[:2000],
            ip=ip[:64],
        )
        db.add(log)
        db.commit()
    except Exception:
        db.rollback()
