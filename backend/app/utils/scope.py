"""Workspace data ownership pointer (Handbook 03 §2.3 & 12 §1)."""

from __future__ import annotations

from typing import Any


def data_uid(user: Any) -> int:
    """
    Return the workspace owner's user_id for all business queries.
    NEVER query business tables by user.id directly, or regular members will see empty screens!
    """
    workspace = getattr(user, "workspace", None)
    if workspace is not None and getattr(workspace, "owner_user_id", None):
        return int(workspace.owner_user_id)
    return int(user.id)
