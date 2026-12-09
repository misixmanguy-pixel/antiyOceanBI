"""Playwright 1366x768 UI smoke test across all 8 routes (Handbook 10 §3 & §4)."""

from __future__ import annotations

from playwright.sync_api import sync_playwright


def run_ui_smoke(base_url: str, email: str, password: str) -> tuple[bool, str]:
    errors: list[str] = []
    console_errors: list[str] = []
    server_5xx: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        page = context.new_page()

        page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on(
            "response",
            lambda resp: server_5xx.append(f"{resp.status} {resp.url}") if resp.status >= 500 else None,
        )

        # 1. Login
        page.goto(f"{base_url}/login", wait_until="domcontentloaded")
        page.wait_for_selector(".login-email-input input")
        page.fill(".login-email-input input", email)
        page.fill(".login-password-input input", password)
        page.click(".login-submit-btn")
        page.wait_for_selector(".header-selfcheck-tag", timeout=15000)

        # 2. Overview /
        scroll_ok = page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight")
        if not scroll_ok:
            errors.append("Overview triggered document-level scroll")

        # 3. Pivot BI /bi (full-bleed matrix + 4-series chart, zero doc scroll)
        page.goto(f"{base_url}/bi", wait_until="domcontentloaded")
        page.wait_for_selector(".pivot-matrix-table .ant-table-row", timeout=15000)
        scroll_ok_bi = page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight")
        if not scroll_ok_bi:
            errors.append("PivotBI triggered document-level scroll")

        # 4. Effect /effect (4-caliber ROI + weekly bar >= 36px + reconcile bar + NO doc scroll)
        page.goto(f"{base_url}/effect", wait_until="domcontentloaded")
        page.wait_for_selector(".effect-reconcile-bar", timeout=15000)
        page.wait_for_selector(".effect-weekly-bar", timeout=10000)
        page.wait_for_selector(".effect-data-table .ant-table-row", timeout=15000)
        page.wait_for_selector(".effect-account-select", timeout=10000)
        page.wait_for_selector(".effect-dim-select", timeout=10000)
        page.wait_for_selector(".effect-zero-filter", timeout=10000)
        kpi_count = page.locator(".effect-kpi-card").count()
        if kpi_count < 4:
            errors.append(f"Expected >=4 ROI cards, got {kpi_count}")
        weekly_box = page.locator(".effect-weekly-bar").bounding_box()
        if not weekly_box or weekly_box["height"] < 36:
            errors.append(f"Expected .effect-weekly-bar height >= 36px, got {weekly_box}")
        scroll_ok_eff = page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight")
        if not scroll_ok_eff:
            errors.append("Effect page triggered document-level scroll")

        # 5. Funnel /funnel
        page.goto(f"{base_url}/funnel", wait_until="domcontentloaded")
        page.wait_for_selector(".ant-table-row", timeout=15000)

        # 6. Materials /materials
        page.goto(f"{base_url}/materials", wait_until="domcontentloaded")
        page.wait_for_selector(".materials-data-table .ant-table-row", timeout=15000)

        # 7. Automation /automation
        page.goto(f"{base_url}/automation", wait_until="domcontentloaded")
        page.wait_for_selector(".automation-kill-switch", timeout=15000)
        page.wait_for_selector(".ant-table-row", timeout=15000)

        # 8. API Connect & TokenKeeper /api-connect
        page.goto(f"{base_url}/api-connect", wait_until="domcontentloaded")
        page.wait_for_selector(".api-connect-form", timeout=15000)
        scroll_ok_ac = page.evaluate("() => document.documentElement.scrollHeight === window.innerHeight")
        if not scroll_ok_ac:
            errors.append("ApiConnect triggered document-level scroll")
        page.get_by_role("tab", name="令牌保活策略与防过期监控").click()
        page.wait_for_selector(".token-policy-card", timeout=10000)
        page.wait_for_selector(".token-health-table .ant-table-row", timeout=10000)

        # 9. Apps & Users
        page.goto(f"{base_url}/apps", wait_until="domcontentloaded")
        page.wait_for_selector(".ant-table-row", timeout=15000)
        page.goto(f"{base_url}/users", wait_until="domcontentloaded")
        page.wait_for_selector(".ant-table-row", timeout=15000)

        browser.close()

    if console_errors:
        errors.append(f"console_errors({len(console_errors)}): {console_errors[0]}")
    if server_5xx:
        errors.append(f"http_5xx({len(server_5xx)}): {server_5xx[0]}")

    if errors:
        # 规则（Handbook 10 §3.4）：所有失败原因合并为最后一行输出
        return False, " | ".join(errors)
    return True, "ui_smoke passed (1366x768 across 9 routes incl. /api-connect, .effect-weekly-bar OK, 0 console errors, 0 5xx, no doc scroll)"
