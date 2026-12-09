"""Master acceptance gate (ops/preflight.py) — all checks MUST pass before release (Handbook 10 §1)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
OUTPUTS_DIR = ROOT / "outputs"
VENV_PYTHON = BACKEND_DIR / ".venv" / "bin" / "python"
VENV_ALEMBIC = BACKEND_DIR / ".venv" / "bin" / "alembic"

sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(ROOT))


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def check_version_and_repo() -> tuple[bool, str]:
    from app.version import APP_VERSION

    if not APP_VERSION or "." not in APP_VERSION:
        return False, "Invalid APP_VERSION in backend/app/version.py"
    return True, f"APP_VERSION={APP_VERSION} verified"


def check_backend_import() -> tuple[bool, str]:
    proc = subprocess.run(
        [str(VENV_PYTHON), "-c", "from app.main import app; print(len(app.routes))"],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": "sqlite:///:memory:"},
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return False, proc.stderr[-300:]
    return True, f"FastAPI app imported ({proc.stdout.strip()} router entries)"


def check_alembic_roundtrip(tmp_db: Path) -> tuple[bool, str]:
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{tmp_db}"
    env["SECRET_KEY"] = "preflight-temporary-test-secret-key-32bytes!"
    for args in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
        proc = subprocess.run(
            [str(VENV_ALEMBIC), *args],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return False, f"alembic {' '.join(args)} failed: {proc.stderr[-300:]}"
    return True, "Alembic upgrade -> downgrade -> upgrade head passed"


def check_frontend_build_and_sync(skip_build: bool) -> tuple[bool, str]:
    if not skip_build:
        proc = subprocess.run(
            ["npm", "run", "build"],
            cwd=str(FRONTEND_DIR),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return False, f"npm run build failed: {proc.stderr[-300:]}"

    sync_proc = subprocess.run(
        [str(VENV_PYTHON), str(ROOT / "ops" / "sync-static.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if sync_proc.returncode != 0:
        return False, f"sync-static failed: {sync_proc.stderr}"

    dist_idx = (FRONTEND_DIR / "dist" / "index.html").read_bytes()
    static_idx = (BACKEND_DIR / "app" / "static" / "index.html").read_bytes()
    if dist_idx != static_idx:
        return False, "backend/app/static/index.html differs from frontend/dist/index.html"
    return True, "Frontend built and synced byte-for-byte to backend/app/static"


def main() -> int:
    parser = argparse.ArgumentParser(description="antiyOceanBI preflight acceptance gate")
    parser.add_argument("--skip-build", action="store_true", help="Skip npm run build")
    args = parser.parse_args()

    results: list[dict[str, object]] = []
    tmp_db = Path(f"/tmp/antiy_preflight_{os.getpid()}.db")
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(tmp_db) + suffix)
        if p.exists():
            p.unlink()

    def record(name: str, ok: bool, detail: str) -> None:
        results.append({"name": name, "ok": ok, "detail": detail})
        badge = "PASS" if ok else "FAIL"
        print(f"[{badge}] {name}: {detail}")

    # Static / unit checks
    for name, fn in (
        ("version", check_version_and_repo),
        ("import", check_backend_import),
        ("alembic", lambda: check_alembic_roundtrip(tmp_db)),
        ("build_and_sync", lambda: check_frontend_build_and_sync(args.skip_build)),
    ):
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, str(exc)
        record(name, ok, detail)

    from ops.checks.feiyu_crypto_test import run_checks as run_crypto_checks
    from ops.checks.perm_test import run_checks as run_perm_checks

    for name, fn in (("perm", run_perm_checks), ("crypto_and_client", run_crypto_checks)):
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, str(exc)
        record(name, ok, detail)

    # Seed temporary DB & start isolated ephemeral uvicorn instance
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    demo_email = "admin@antiy.local"
    demo_pwd = "AdminPass123"

    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{tmp_db}"
    env["SECRET_KEY"] = "preflight-temporary-test-secret-key-32bytes!"
    env["BI_ROLE"] = "standalone"

    seed_proc = subprocess.run(
        [str(VENV_PYTHON), str(BACKEND_DIR / "scripts" / "seed_demo.py")],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )
    record("seed_demo", seed_proc.returncode == 0, seed_proc.stdout.strip() or seed_proc.stderr.strip())

    # Also test BI_ROLE=api guard explicitly via TestClient in subprocess
    api_guard_proc = subprocess.run(
        [
            str(VENV_PYTHON),
            "-c",
            (
                "import os; os.environ['BI_ROLE']='api'; "
                "from fastapi.testclient import TestClient; "
                "from app.main import app; "
                "from app.utils.security import sign_jwt; "
                "c = TestClient(app); "
                "tok = sign_jwt({'sub':'1','role':'admin'}, 'access'); "
                "r1 = c.post('/api/v1/apps/keepalive', headers={'Authorization': f'Bearer {tok}'}); "
                "r2 = c.post('/api/v1/sync/run-now', headers={'Authorization': f'Bearer {tok}'}); "
                "r3 = c.post('/api/v1/apps/quick-connect', headers={'Authorization': f'Bearer {tok}'}, "
                "json={'name':'api_block','platform_type':'OCEAN_AD','app_id':'19001','app_secret':'sec','auth_code_or_url':'demo_auth_code_blocked'}); "
                "assert r1.status_code == 403 and r2.status_code == 403 and r3.status_code == 403, (r1.status_code, r2.status_code, r3.status_code); "
                "print('BI_ROLE=api guard blocks keepalive, quick-connect token exchange & sync with 403')"
            ),
        ],
        cwd=str(BACKEND_DIR),
        env={**env, "BI_ROLE": "api"},
        capture_output=True,
        text=True,
    )
    record("api_role_guard", api_guard_proc.returncode == 0, api_guard_proc.stdout.strip() or api_guard_proc.stderr.strip())

    server_proc = subprocess.Popen(
        [
            str(VENV_PYTHON),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        # Wait for health endpoint
        healthy = False
        for _ in range(30):
            try:
                r = httpx.get(f"{base_url}/api/v1/health", timeout=2.0)
                if r.status_code == 200:
                    healthy = True
                    break
            except Exception:
                pass
            time.sleep(0.3)

        if not healthy:
            record("server_boot", False, "Ephemeral uvicorn failed to become healthy")
        else:
            record("server_boot", True, f"Ephemeral server listening at {base_url}")
            login_res = httpx.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": demo_email, "password": demo_pwd},
                timeout=10.0,
            )
            if login_res.status_code != 200:
                record("api_smoke", False, f"Admin login failed: {login_res.text}")
            else:
                tok = login_res.json()["access_token"]
                headers = {"Authorization": f"Bearer {tok}"}

                # API smoke across core routes
                try:
                    for path in (
                        "/api/v1/health",
                        "/api/v1/ready",
                        "/api/v1/system/selfcheck",
                        "/api/v1/reports/overview",
                        "/api/v1/funnel/summary",
                        "/api/v1/materials/list",
                        "/api/v1/apps/keepalive-policy",
                    ):
                        resp = httpx.get(f"{base_url}{path}", headers=headers, timeout=10.0)
                        assert resp.status_code == 200, f"{path} -> {resp.status_code}"
                    record("api_smoke", True, "Core API smoke endpoints returned 200")
                except Exception as exc:
                    record("api_smoke", False, str(exc))

                # Auth lifecycle
                from ops.checks.auth_lifecycle_test import run_auth_lifecycle_checks

                try:
                    ok, detail = run_auth_lifecycle_checks(base_url, headers)
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("auth_lifecycle", ok, detail)

                # ROI 4-caliber & reconciliation
                from ops.checks.roi_test import run_roi_checks

                try:
                    ok, detail = run_roi_checks(base_url, headers)
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("roi", ok, detail)

                # Automation 5-redline safety
                from ops.checks.automation_safety_test import run_automation_checks

                try:
                    ok, detail = run_automation_checks(base_url, headers, db_url=f"sqlite:///{tmp_db}")
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("automation_safety", ok, detail)

                # Sync engine, Feiyu AES decrypt, cursor pagination, and CRM import/reconcile
                from ops.checks.sync_and_crm_test import run_sync_and_crm_checks

                try:
                    ok, detail = run_sync_and_crm_checks(base_url, headers, db_url=f"sqlite:///{tmp_db}")
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("sync_and_crm", ok, detail)

                # v0.3.0 features (pivot, timeline, weekly trend, detail, patterns, zip, batch, history)
                from ops.checks.v030_features_test import run_v030_checks

                try:
                    ok, detail = run_v030_checks(base_url, headers)
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("v030_features", ok, detail)

                # v0.5.0 API connect & TokenKeeper auto-refresh lifecycle
                from ops.checks.api_connect_token_test import run_api_connect_token_checks

                try:
                    ok, detail = run_api_connect_token_checks(base_url, headers, db_url=f"sqlite:///{tmp_db}")
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("api_connect_token", ok, detail)

                # Playwright 1366x768 UI smoke
                from ops.checks.ui_smoke import run_ui_smoke

                try:
                    ok, detail = run_ui_smoke(base_url, demo_email, demo_pwd)
                except Exception as exc:
                    ok, detail = False, str(exc)
                record("ui_smoke", ok, detail)
    finally:
        server_proc.terminate()
        try:
            server_proc.wait(timeout=5)
        except Exception:
            server_proc.kill()
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(tmp_db) + suffix)
            if p.exists():
                p.unlink()

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    all_ok = all(bool(r["ok"]) for r in results)
    report = {"all_ok": all_ok, "passed": sum(1 for r in results if r["ok"]), "total": len(results), "results": results}
    (OUTPUTS_DIR / "preflight-latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nPreflight summary: {report['passed']}/{report['total']} passed -> {'GREEN' if all_ok else 'RED'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
