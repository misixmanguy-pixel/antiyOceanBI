"""Static GitHub Pages build & Playwright 1366x768 smoke test without any running backend."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    dist_pages = FRONTEND_DIR / "dist-pages"
    serve_root = Path(f"/tmp/antiy_gh_pages_smoke_{os.getpid()}")
    subpath_dir = serve_root / "antiyOceanBI"

    shutil.rmtree(dist_pages, ignore_errors=True)
    shutil.rmtree(serve_root, ignore_errors=True)

    try:
        build_env = {
            **os.environ,
            "VITE_BASE_PATH": "/antiyOceanBI/",
            "VITE_GITHUB_PAGES": "true",
            "VITE_STATIC_DEMO": "true",
        }
        proc = subprocess.run(
            ["npx", "vite", "build", "--outDir", "dist-pages"],
            cwd=str(FRONTEND_DIR),
            env=build_env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"vite build failed:\n{proc.stderr}\n{proc.stdout}"

        shutil.copytree(dist_pages, subpath_dir)
        (subpath_dir / "404.html").write_bytes((subpath_dir / "index.html").read_bytes())
        (subpath_dir / ".nojekyll").write_text("", encoding="utf-8")

        port = _pick_free_port()
        srv = subprocess.Popen(
            ["python3", "-m", "http.server", str(port), "--bind", "127.0.0.1"],
            cwd=str(serve_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            time.sleep(0.8)
            base_url = f"http://127.0.0.1:{port}/antiyOceanBI"
            errors: list[str] = []
            console_errors: list[str] = []
            http_bad: list[str] = []

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1366, "height": 768})
                page = context.new_page()

                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on(
                    "response",
                    lambda resp: http_bad.append(f"{resp.status} {resp.url}") if resp.status >= 400 else None,
                )

                # Landing directly onto Overview in static GitHub Pages sandbox mode
                page.goto(f"{base_url}/", wait_until="domcontentloaded")
                page.wait_for_selector(".header-selfcheck-tag", timeout=15000)
                page.wait_for_selector(".gh-pages-mode-tag", timeout=10000)
                if not page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight"):
                    errors.append("GH Pages Overview triggered document scroll")

                page.goto(f"{base_url}/#/bi", wait_until="domcontentloaded")
                page.wait_for_selector(".pivot-matrix-table .ant-table-row", timeout=15000)
                if not page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight"):
                    errors.append("GH Pages PivotBI triggered document scroll")

                page.goto(f"{base_url}/#/effect", wait_until="domcontentloaded")
                page.wait_for_selector(".effect-weekly-bar", timeout=15000)
                page.wait_for_selector(".effect-data-table .ant-table-row", timeout=15000)
                wk_box = page.locator(".effect-weekly-bar").bounding_box()
                if not wk_box or wk_box["height"] < 36:
                    errors.append(f"GH Pages .effect-weekly-bar height < 36px: {wk_box}")
                if not page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight"):
                    errors.append("GH Pages Effect triggered document scroll")

                page.goto(f"{base_url}/#/funnel", wait_until="domcontentloaded")
                page.wait_for_selector(".ant-table-row", timeout=15000)

                page.goto(f"{base_url}/#/materials", wait_until="domcontentloaded")
                page.wait_for_selector(".materials-data-table .ant-table-row", timeout=15000)

                page.goto(f"{base_url}/#/automation", wait_until="domcontentloaded")
                page.wait_for_selector(".automation-kill-switch", timeout=15000)
                page.wait_for_selector(".ant-table-row", timeout=15000)

                page.goto(f"{base_url}/#/api-connect", wait_until="domcontentloaded")
                page.wait_for_selector(".api-connect-form", timeout=15000)
                if not page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight"):
                    errors.append("GH Pages ApiConnect triggered document scroll")
                page.get_by_role("tab", name="令牌保活策略与防过期监控").click()
                page.wait_for_selector(".token-policy-card", timeout=10000)
                page.wait_for_selector(".token-health-table .ant-table-row", timeout=10000)
                page.click(".token-force-rotate-btn")
                page.wait_for_selector(".ant-message-success", timeout=10000)
                table_text = page.locator(".token-health-table").inner_text()
                if "v2" not in table_text:
                    errors.append(f"Expected rotated v2 in token health table after force rotate, got: {table_text[:120]}")

                page.goto(f"{base_url}/#/apps", wait_until="domcontentloaded")
                page.wait_for_selector(".ant-table-row", timeout=15000)

                page.goto(f"{base_url}/#/users", wait_until="domcontentloaded")
                page.wait_for_selector(".ant-table-row", timeout=15000)

                # Logout -> Wrong password rejection -> Valid re-login
                page.get_by_role("button", name="退出").click()
                page.wait_for_selector(".login-email-input input", timeout=10000)
                page.fill(".login-email-input input", "admin@antiy.local")
                page.fill(".login-password-input input", "WrongPass999")
                page.click(".login-submit-btn")
                page.wait_for_selector(".ant-alert-error", timeout=10000)
                page.fill(".login-password-input input", "AdminPass123")
                page.click(".login-submit-btn")
                page.wait_for_selector(".header-selfcheck-tag", timeout=15000)

                browser.close()

            if console_errors:
                errors.append(f"console_errors({len(console_errors)}): {console_errors[0]}")
            if http_bad:
                errors.append(f"http_4xx_5xx({len(http_bad)}): {http_bad[0]}")

            if errors:
                print("[FAIL] gh_pages_smoke:", " | ".join(errors))
                return 1

            print("[PASS] gh_pages_smoke: 9 HashRouter routes under /antiyOceanBI/ verified (incl. /api-connect & rotation, 0 console errors, 0 HTTP >= 400, zero doc scroll)")
            return 0
        finally:
            srv.terminate()
            try:
                srv.wait(timeout=3)
            except Exception:
                srv.kill()
    finally:
        shutil.rmtree(dist_pages, ignore_errors=True)
        shutil.rmtree(serve_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
