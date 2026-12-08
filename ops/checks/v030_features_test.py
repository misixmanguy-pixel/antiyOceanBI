"""Acceptance checks for v0.3.0 features: Pivot, Timeline, Weekly Trend, Detail Drawer, Patterns/ZIP, Batch Builder, History/LLM."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import httpx


def run_v030_checks(base_url: str, headers: dict[str, str]) -> tuple[bool, str]:
    checks = 0
    with httpx.Client(base_url=base_url, headers=headers, timeout=20.0) as c:
        # 1. Reports Pivot (week granularity + heat_score + comparable)
        pv_r = c.get("/api/v1/reports/pivot", params={"granularity": "week", "row_dim": "account", "metric": "cost", "days": 30})
        assert pv_r.status_code == 200, f"pivot -> {pv_r.status_code} {pv_r.text}"
        pv = pv_r.json()
        assert pv["columns"] and pv["rows"] and pv["grand_total"] > 0, "pivot empty"
        for col in pv["columns"]:
            assert isinstance(col["comparable"], bool), f"col missing comparable: {col}"
        for row in pv["rows"]:
            for cell in row["cells"].values():
                assert 0.0 <= cell["heat_score"] <= 1.0, f"bad heat_score: {cell}"
        checks += 2

        # 2. Reports Timeline (1..4 series)
        tl_r = c.get("/api/v1/reports/timeline", params={"row_dim": "account", "metric": "cost", "days": 14})
        assert tl_r.status_code == 200, f"timeline -> {tl_r.status_code} {tl_r.text}"
        tl = tl_r.json()
        assert 1 <= len(tl["series"]) <= 4, f"timeline series len={len(tl['series'])}"
        checks += 1

        # 3. Effect Weekly Trend
        wk_r = c.get("/api/v1/effect/weekly-trend", params={"weeks": 8})
        assert wk_r.status_code == 200, f"weekly-trend -> {wk_r.status_code} {wk_r.text}"
        wk = wk_r.json()
        assert len(wk["items"]) >= 1, "weekly-trend items empty"
        checks += 1

        # 4. Effect Row Detail Drawer endpoint
        eff_r = c.get("/api/v1/effect/summary", params={"days": 14, "dims": ["material"], "page_size": 5})
        assert eff_r.status_code == 200
        first_rk = eff_r.json()["items"][0]["row_key"]
        det_r = c.get(f"/api/v1/effect/detail/{first_rk}", params={"dims": ["material"], "days": 14})
        assert det_r.status_code == 200, f"detail -> {det_r.status_code} {det_r.text}"
        det = det_r.json()
        assert len(det["daily_trend"]) >= 1
        assert isinstance(det["recent_orders"], list) and isinstance(det["recent_leads"], list)
        checks += 2

        # 5. Materials 8 regex hook patterns & ZIP export
        pat_r = c.get("/api/v1/materials/patterns", params={"days": 30})
        assert pat_r.status_code == 200, f"patterns -> {pat_r.status_code} {pat_r.text}"
        patterns = pat_r.json()["patterns"]
        assert len(patterns) == 8, f"expected 8 patterns, got {len(patterns)}"
        valid_statuses = {"被低估", "有效主力", "慎用"}
        for p in patterns:
            assert p["status"] in valid_statuses, f"unexpected pattern status: {p['status']}"

        zip_r = c.get("/api/v1/materials/export-pack", params={"board": "all", "days": 7})
        assert zip_r.status_code == 200, f"export-pack -> {zip_r.status_code}"
        with zipfile.ZipFile(io.BytesIO(zip_r.content), "r") as zf:
            names = set(zf.namelist())
            assert {"hot_materials.csv", "title_patterns_summary.md"}.issubset(names), f"missing files in zip: {names}"
            csv_bytes = zf.read("hot_materials.csv")
            assert csv_bytes.startswith(b"\xef\xbb\xbf"), "hot_materials.csv missing UTF-8 BOM"
        checks += 2

        # 6. Cross-account Batch Builder (preview, dry_run, kill switch 409, execute 200, tasks)
        accts_r = c.get("/api/v1/accounts")
        assert accts_r.status_code == 200
        enabled_accts = [a["id"] for a in accts_r.json()["items"] if a["is_enabled"]]
        assert enabled_accts, "no enabled accounts"
        acct_id = enabled_accts[0]

        batch_body: dict[str, Any] = {
            "name": "v030预检批量基建",
            "engine_type": "AD_V3",
            "account_ids": [acct_id],
            "material_ids": ["MAT_1001", "MAT_1002"],
            "daily_budget_yuan": 1200.0,
            "bid_yuan": 55.0,
        }
        prev_r = c.post("/api/v1/automation/batch/preview", json=batch_body)
        assert prev_r.status_code == 200, f"batch/preview -> {prev_r.status_code} {prev_r.text}"
        prev = prev_r.json()
        assert prev["planned_count"] == 2 and prev["all_quota_ok"] is True

        dry_r = c.post("/api/v1/automation/batch/execute", json={**batch_body, "mode": "DRY_RUN"})
        assert dry_r.status_code == 200, f"batch dry_run -> {dry_r.status_code} {dry_r.text}"
        assert dry_r.json()["status"] == "dry_run" and dry_r.json()["created_count"] == 0

        # Kill Switch blocks EXECUTE with 409
        ks_on = c.put("/api/v1/automation/config", json={"kill_switch_enabled": True})
        assert ks_on.status_code == 200
        blk_r = c.post("/api/v1/automation/batch/execute", json={**batch_body, "mode": "EXECUTE"})
        assert blk_r.status_code == 409, f"expected 409 when kill switch ON, got {blk_r.status_code}"

        # Restore Kill Switch OFF and execute
        ks_off = c.put("/api/v1/automation/config", json={"kill_switch_enabled": False})
        assert ks_off.status_code == 200
        exec_r = c.post("/api/v1/automation/batch/execute", json={**batch_body, "mode": "EXECUTE"})
        assert exec_r.status_code == 200, f"batch execute -> {exec_r.status_code} {exec_r.text}"
        assert exec_r.json()["status"] == "executed" and exec_r.json()["created_count"] == 2

        tasks_r = c.get("/api/v1/automation/batch/tasks")
        assert tasks_r.status_code == 200 and len(tasks_r.json()["items"]) >= 2
        checks += 4

        # 7. History timeline + encrypted LLM config + deterministic diagnose fallback
        hist_r = c.get("/api/v1/history/list")
        assert hist_r.status_code == 200
        sources = {h["source_type"] for h in hist_r.json()["items"]}
        assert "BATCH_BUILDER" in sources, f"expected BATCH_BUILDER in history sources: {sources}"

        put_llm = c.put(
            "/api/v1/history/llm-config",
            json={
                "provider_name": "openai-compatible",
                "base_url": "https://example.invalid/v1",
                "model_name": "gpt-4o-mini",
                "api_key": "sk-test-1234567890abcd",
                "is_active": False,
            },
        )
        assert put_llm.status_code == 200
        get_llm = c.get("/api/v1/history/llm-config")
        assert get_llm.status_code == 200
        assert get_llm.json()["has_api_key"] is True
        assert "1234567890" not in get_llm.text, "raw API key leaked in GET /llm-config!"

        diag_r = c.post("/api/v1/history/diagnose", json={"days": 14, "question": "分析消耗异动"})
        assert diag_r.status_code == 200, f"diagnose -> {diag_r.status_code} {diag_r.text}"
        diag = diag_r.json()
        assert diag["mode"] == "deterministic_fallback"
        assert diag["summary"] and len(diag["recommendations"]) >= 1
        checks += 3

    return True, f"v0.3.0 features verified ({checks} assertions across pivot/timeline/weekly/detail/patterns/zip/batch/history)"
