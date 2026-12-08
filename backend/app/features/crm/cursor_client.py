"""
Generic single-threaded cursor pagination helper for DingTalk/Feishu tables (Handbook 05 §4.3):
1. Explicit stable sort parameter required;
2. Loop termination checks ONLY whether next_cursor is empty (empty list + non-empty cursor is valid!);
3. Single-threaded only; automatically restarts from page 1 on snapshot-version invalidation.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any


class CursorSnapshotChangedError(Exception):
    """Raised when external table edits invalidate an active cursor chain."""


def iter_cursor_pages(
    fetch_page: Callable[[str | None], dict[str, Any]],
    *,
    max_restarts: int = 3,
    max_pages: int = 500,
) -> Iterator[list[dict[str, Any]]]:
    restarts = 0
    while True:
        cursor: str | None = None
        pages_seen = 0
        try:
            while pages_seen < max_pages:
                resp = fetch_page(cursor)
                items = list(resp.get("items") or [])
                yield items
                pages_seen += 1
                next_cursor = resp.get("next_cursor")
                # 结束条件只能看下一页游标是否为空（Handbook 05 §4.3 ②）
                if not next_cursor:
                    return
                cursor = str(next_cursor)
            return
        except CursorSnapshotChangedError:
            restarts += 1
            if restarts > max_restarts:
                raise
            # 快照变更时丢弃重来（需上层幂等写入保护）
            continue
