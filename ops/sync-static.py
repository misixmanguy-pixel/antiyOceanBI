"""Safely sync frontend/dist to backend/app/static (Handbook 02 §2 & 09 §9)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / "frontend" / "dist"
STATIC_DIR = ROOT / "backend" / "app" / "static"


def sync_static() -> dict[str, int]:
    if not DIST_DIR.exists() or not (DIST_DIR / "index.html").exists():
        raise FileNotFoundError(f"frontend/dist not found or missing index.html: {DIST_DIR}")

    if STATIC_DIR.exists():
        shutil.rmtree(STATIC_DIR)
    shutil.copytree(DIST_DIR, STATIC_DIR)

    file_count = sum(1 for p in STATIC_DIR.rglob("*") if p.is_file())
    return {"files_synced": file_count}


if __name__ == "__main__":
    res = sync_static()
    print(f"Synced frontend/dist -> backend/app/static ({res['files_synced']} files)")
