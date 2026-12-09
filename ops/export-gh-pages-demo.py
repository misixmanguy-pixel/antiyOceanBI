"""Export genuine seeded backend API responses into frontend/src/api/demoSnapshot.json for GitHub Pages interactive demo."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
OUT_FILE = ROOT / "frontend" / "src" / "api" / "demoSnapshot.json"


def main() -> None:
    tmp_db = Path(f"/tmp/antiy_export_demo_{os.getpid()}.db")
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(tmp_db) + suffix)
        if p.exists():
            p.unlink()

    os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db}"
    os.environ["SECRET_KEY"] = "export-demo-temporary-ephemeral-key-32bytes"
    os.environ["BI_ROLE"] = "standalone"
    os.environ["APP_ENV"] = "development"

    sys.path.insert(0, str(BACKEND_DIR))

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    from app.main import app
    from scripts.seed_demo import seed_demo_data

    eng = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    LocalSess = sessionmaker(bind=eng)
    with LocalSess() as s:
        seed_demo_data(s)

    snap: dict[str, object] = {}
    with TestClient(app) as client:
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@antiy.local", "password": "AdminPass123"},
        )
        assert login_res.status_code == 200, login_res.text
        tok = login_res.json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        def _get(path: str, params: dict | None = None):
            r = client.get(path, headers=hdr, params=params)
            assert r.status_code == 200, f"GET {path} failed: {r.status_code} {r.text}"
            return r.json()

        snap["health"] = _get("/api/v1/health")
        snap["selfcheck"] = _get("/api/v1/system/selfcheck")
        snap["me"] = _get("/api/v1/auth/me")
        snap["users"] = _get("/api/v1/auth/users")
        snap["role_templates"] = _get("/api/v1/auth/role-templates")
        snap["audit_logs"] = _get("/api/v1/auth/audit-logs", {"limit": 50})
        snap["accounts"] = _get("/api/v1/accounts")
        snap["team_stats"] = _get("/api/v1/accounts/team-stats")
        snap["projects"] = _get("/api/v1/projects")
        snap["apps"] = _get("/api/v1/apps")
        snap["token_status"] = _get("/api/v1/apps/token-status")
        snap["keepalive_policy"] = _get("/api/v1/apps/keepalive-policy")
        snap["sync_tasks"] = _get("/api/v1/sync")
        snap["sync_freshness"] = _get("/api/v1/sync/freshness")

        snap["overview_by_days"] = {
            str(d): _get("/api/v1/reports/overview", {"days": d}) for d in (7, 14, 30)
        }
        snap["realtime"] = _get("/api/v1/reports/realtime")

        pivots = {}
        for gran in ("day", "week", "month", "total"):
            for rdim in ("account", "project", "engine", "director", "material"):
                pivots[f"{gran}:{rdim}:cost"] = _get(
                    "/api/v1/reports/pivot",
                    {"granularity": gran, "row_dim": rdim, "metric": "cost", "days": 30},
                )
        snap["pivots"] = pivots
        snap["timelines"] = {
            rdim: _get("/api/v1/reports/timeline", {"row_dim": rdim, "metric": "cost", "days": 30})
            for rdim in ("account", "project", "engine", "material")
        }

        snap["effect_meta"] = _get("/api/v1/effect/meta")
        snap["effect_summary_by_dim"] = {
            dk: _get("/api/v1/effect/summary", {"days": 14, "dims": [dk], "page": 1, "page_size": 100})
            for dk in ("material", "account", "project", "engine")
        }
        snap["effect_weekly"] = _get("/api/v1/effect/weekly-trend", {"weeks": 8})

        first_items = snap["effect_summary_by_dim"]["material"]["items"]
        detail_samples = {}
        for row in first_items[:5]:
            rk = row["row_key"]
            detail_samples[rk] = _get(f"/api/v1/effect/detail/{rk}", {"dims": ["material"], "days": 14})
        snap["effect_details"] = detail_samples

        snap["funnel_meta"] = _get("/api/v1/funnel/meta")
        snap["funnel_summary_by_days"] = {
            str(d): _get("/api/v1/funnel/summary", {"days": d}) for d in (7, 14, 30)
        }
        snap["cs_ranking_by_days"] = {
            str(d): _get("/api/v1/funnel/cs-ranking", {"days": d}) for d in (7, 14, 30)
        }
        snap["leads"] = _get("/api/v1/leads", {"page": 1, "page_size": 100})
        snap["capi_logs"] = _get("/api/v1/capi/logs", {"page": 1, "page_size": 50})
        snap["crm_reconcile"] = _get("/api/v1/crm/reconcile")

        snap["materials_meta"] = _get("/api/v1/materials/meta")
        snap["materials_all"] = _get("/api/v1/materials/list", {"board": "all", "days": 7, "page": 1, "page_size": 100})
        snap["materials_patterns"] = _get("/api/v1/materials/patterns", {"days": 30})

        snap["auto_config"] = _get("/api/v1/automation/config")
        snap["auto_rules"] = _get("/api/v1/automation/rules")
        snap["auto_logs"] = _get("/api/v1/automation/logs", {"limit": 50})
        snap["batch_tasks"] = _get("/api/v1/automation/batch/tasks", {"limit": 30})
        snap["history_list"] = _get("/api/v1/history/list", {"days": 30, "limit": 100})
        snap["llm_config"] = _get("/api/v1/history/llm-config")

        diag_res = client.post("/api/v1/history/diagnose", headers=hdr, json={"days": 14, "question": ""})
        assert diag_res.status_code == 200, diag_res.text
        snap["diagnose_sample"] = diag_res.json()

    OUT_FILE.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(tmp_db) + suffix)
        if p.exists():
            p.unlink()

    print(f"[OK] Exported {OUT_FILE.stat().st_size} bytes -> {OUT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
