"""ROI invariants, reconciliation, dimension conservation, pagination, and zero-order regression checks."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx


def run_roi_checks(base_url: str, headers: dict[str, str]) -> tuple[bool, str]:
    count = 0
    with httpx.Client(base_url=base_url, headers=headers, timeout=15.0) as c:
        # 1. Meta single source of truth
        meta = c.get("/api/v1/effect/meta").json()
        roi_keys = {item["key"] for item in meta["roi"]}
        assert roi_keys == {"first", "all", "cur", "mature"}, f"Unexpected ROI_META keys: {roi_keys}"
        assert meta["max_dims"] == 2
        cost_latest = date.fromisoformat(meta["cost_latest"])
        count += 2

        # 2. Main 30-day summary + reconciliation + identities
        r30 = c.get("/api/v1/effect/summary", params={"days": 30, "dims": ["material"], "page_size": 100}).json()
        s = r30["summary"]
        rec = r30["reconcile"]

        assert s["paid_first_amount"] <= s["paid_all_amount"] + 0.01, "first <= all violated"
        assert s["paid_cur_amount"] <= s["paid_all_amount"] + 0.01, "cur <= all violated"
        assert s["paid_cur_amount"] <= s["paid_mature_amount"] + 0.01, "cur <= mature violated"
        count += 3

        # Reconciliation closure: total_first == paid + organic + unattributed
        reconciled_sum = round(
            rec["paid_first_amount"] + rec["organic_first_amount"] + rec["unattributed_first_amount"], 2
        )
        assert abs(rec["total_first_amount"] - reconciled_sum) < 0.02, f"Reconciliation mismatch: {rec}"
        assert rec["cost_coverage_pct"] >= 90.0, f"Material cost coverage too low: {rec['cost_coverage_pct']}%"
        count += 2

        # Days profile invariants (Handbook 07 §11 #23)
        dp = s["days_profile"]
        assert dp["avg"] == s["avg_days"], "days_profile.avg != summary.avg_days"
        if dp["median"] is not None and dp["p90"] is not None:
            assert dp["median"] <= dp["p90"], "median > p90"
        assert sum(b["count"] for b in dp["buckets"]) == dp["n"], "bucket sum != n"
        count += 3

        # 3. Dimension conservation across material / account / project / engine / 2-dim cross
        for dim_combo in (["material"], ["account"], ["project"], ["engine"], ["account", "material"]):
            res = c.get(
                "/api/v1/effect/summary",
                params={"days": 30, "dims": dim_combo, "page_size": 200},
            ).json()
            rows = res["items"]
            row_first = round(sum(r["first_amount"] for r in rows), 2)
            row_all = round(sum(r["all_amount"] for r in rows), 2)
            assert abs(row_first - res["summary"]["paid_first_amount"]) < 0.1, f"first conservation failed on {dim_combo}"
            assert abs(row_all - res["summary"]["paid_all_amount"]) < 0.1, f"all conservation failed on {dim_combo}"
            if "material" in dim_combo:
                assert all("first_cost_date" in r for r in rows), "material dim missing first_cost_date"
            else:
                assert all("first_cost_date" not in r for r in rows), f"non-material dim {dim_combo} leaked first_cost_date"
                assert abs(res["reconcile"]["cost_dim_sum"] - res["reconcile"]["account_total_cost"]) < 0.1
            count += 3

        # 4. Server pagination completeness & non-duplication (page_size=3)
        seen_keys: set[str] = set()
        paged_cost = 0.0
        p = 1
        total_expected = None
        while True:
            pg = c.get(
                "/api/v1/effect/summary",
                params={"days": 30, "dims": ["material"], "page": p, "page_size": 3},
            ).json()
            total_expected = pg["pagination"]["total"]
            for row in pg["items"]:
                assert row["row_key"] not in seen_keys, f"Duplicate row_key on page {p}: {row['row_key']}"
                seen_keys.add(row["row_key"])
                paged_cost += row["cost"]
            if len(seen_keys) >= total_expected or not pg["items"]:
                break
            p += 1
        assert len(seen_keys) == total_expected, f"Paged {len(seen_keys)} != total {total_expected}"
        assert abs(paged_cost - r30["reconcile"]["cost_dim_sum"]) < 0.1, "Paged cost != total dim cost"
        count += 2

        # 5. Zero-order mutually exclusive & exhaustive partition (zero + has_order == all)
        zc = r30["zero_counts"]
        assert zc["zero"] + zc["has_order"] == zc["all"], f"Zero-order partition broken: {zc}"
        r_zero = c.get("/api/v1/effect/summary", params={"days": 30, "zero_order": "zero", "page_size": 100}).json()
        assert len(r_zero["items"]) == zc["zero"]
        assert all(r["all_amount"] <= 0 and r["cost"] > 0 for r in r_zero["items"])
        count += 2

        # 6. Empty project filter MUST return 0 rows (NEVER degenerate to full data!)
        projs = c.get("/api/v1/projects").json()["items"]
        empty_proj = next((pr for pr in projs if "空项目" in pr["name"]), None)
        if empty_proj:
            r_empty = c.get("/api/v1/effect/summary", params={"days": 30, "project_id": empty_proj["id"]}).json()
            assert r_empty["pagination"]["total"] == 0 and r_empty["summary"]["cost"] == 0.0
            count += 1

        # 7. Cross-period additivity: first/all/mature exact split sum == full; cur <= full
        mid_dt = cost_latest - timedelta(days=7)
        start_dt = cost_latest - timedelta(days=14)
        w_full = c.get(
            "/api/v1/effect/summary",
            params={"start_date": start_dt.isoformat(), "end_date": cost_latest.isoformat(), "dims": ["account"]},
        ).json()["summary"]
        w_p1 = c.get(
            "/api/v1/effect/summary",
            params={"start_date": start_dt.isoformat(), "end_date": mid_dt.isoformat(), "dims": ["account"]},
        ).json()["summary"]
        w_p2 = c.get(
            "/api/v1/effect/summary",
            params={"start_date": (mid_dt + timedelta(days=1)).isoformat(), "end_date": cost_latest.isoformat(), "dims": ["account"]},
        ).json()["summary"]
        assert abs((w_p1["paid_first_amount"] + w_p2["paid_first_amount"]) - w_full["paid_first_amount"]) < 0.1
        assert abs((w_p1["paid_all_amount"] + w_p2["paid_all_amount"]) - w_full["paid_all_amount"]) < 0.1
        assert (w_p1["paid_cur_amount"] + w_p2["paid_cur_amount"]) <= w_full["paid_cur_amount"] + 0.1
        count += 3

        # 8. Illegal account ID returns 400
        bad_resp = c.get("/api/v1/effect/summary", params={"accounts": [999999]})
        assert bad_resp.status_code == 400
        count += 1

    return True, f"roi_test passed ({count} assertions)"
