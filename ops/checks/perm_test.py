"""28 pure-function assertions for orthogonal permissions and -1 sentinel (Handbook 10 §1 & 12 §1)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.utils.perm import PAGES, allowed_pages, clamp_accounts, page_denied


def run_checks() -> tuple[bool, str]:
    checks = []

    def assert_true(cond: bool, msg: str) -> None:
        if not cond:
            raise AssertionError(msg)
        checks.append(msg)

    admin = SimpleNamespace(role="admin", perm_pages="[]", perm_accounts="[]")
    member_unrestricted = SimpleNamespace(role="member", perm_pages=None, perm_accounts=None)
    member_empty_both = SimpleNamespace(role="member", perm_pages="[]", perm_accounts="[]")
    member_bad_json = SimpleNamespace(role="member", perm_pages="{broken", perm_accounts="not_json")
    member_partial = SimpleNamespace(role="member", perm_pages='["effect","funnel"]', perm_accounts="[1, 3]")
    viewer_partial = SimpleNamespace(role="viewer", perm_pages='["overview"]', perm_accounts="[2]")

    # 1-6: Admin ignores perm_pages/perm_accounts overrides
    assert_true(allowed_pages(admin) is None, "admin allowed_pages is None")
    assert_true(not page_denied(admin, "/api/v1/effect/summary"), "admin passes effect")
    assert_true(not page_denied(admin, "/api/v1/automation/rules"), "admin passes automation")
    assert_true(clamp_accounts(admin) is None, "admin clamp_accounts None")
    assert_true(clamp_accounts(admin, [2, 5]) == [2, 5], "admin requested ids kept")
    assert_true(clamp_accounts(admin, []) == [-1], "admin empty requested returns -1")

    # 7-10: Unrestricted member
    assert_true(allowed_pages(member_unrestricted) is None, "null perm_pages -> None")
    assert_true(not page_denied(member_unrestricted, "/api/v1/materials/list"), "null perm_pages allows materials")
    assert_true(clamp_accounts(member_unrestricted) is None, "null perm_accounts -> None")
    assert_true(clamp_accounts(member_unrestricted, [7]) == [7], "null perm_accounts filters to requested")

    # 11-15: Empty array vs NULL distinction + -1 sentinel (CRITICAL!)
    assert_true(allowed_pages(member_empty_both) == [], "[] perm_pages -> []")
    assert_true(page_denied(member_empty_both, "/api/v1/effect/summary"), "[] perm_pages denies effect")
    assert_true(page_denied(member_empty_both, "/api/v1/automation/config"), "[] perm_pages denies automation")
    assert_true(not page_denied(member_empty_both, "/api/v1/auth/me"), "always-allowed /auth/me passes")
    assert_true(clamp_accounts(member_empty_both) == [-1], "[] perm_accounts MUST return [-1] sentinel")

    # 16-19: Corrupted JSON fails CLOSED (never open!)
    assert_true(allowed_pages(member_bad_json) == [], "bad JSON perm_pages fails closed")
    assert_true(page_denied(member_bad_json, "/api/v1/reports/overview"), "bad JSON denies reports")
    assert_true(clamp_accounts(member_bad_json) == [-1], "bad JSON perm_accounts returns [-1]")
    assert_true(clamp_accounts(member_bad_json, [1, 2]) == [-1], "bad JSON with requested still [-1]")

    # 20-26: Partial scope intersection
    assert_true(not page_denied(member_partial, "/api/v1/effect/meta"), "partial allows effect")
    assert_true(not page_denied(member_partial, "/api/v1/leads"), "partial funnel includes /leads")
    assert_true(not page_denied(member_partial, "/api/v1/capi/logs"), "partial funnel includes /capi")
    assert_true(page_denied(member_partial, "/api/v1/materials/list"), "partial denies materials")
    assert_true(clamp_accounts(member_partial) == [1, 3], "partial accounts returns [1, 3]")
    assert_true(clamp_accounts(member_partial, [3, 9]) == [3], "intersection [3,9] & [1,3] -> [3]")
    assert_true(clamp_accounts(member_partial, [99]) == [-1], "disjoint requested returns [-1]")

    # 27-28: Always allowed endpoints for restricted viewer + catalog completeness
    assert_true(not page_denied(viewer_partial, "/api/v1/accounts"), "viewer can fetch accounts dropdown")
    assert_true(clamp_accounts(viewer_partial, [1, 2]) == [2], "viewer account clamp")
    assert_true(len(PAGES) >= 7, "PAGES catalog populated")

    return True, f"perm_test passed ({len(checks)} assertions)"


if __name__ == "__main__":
    ok, msg = run_checks()
    print(msg)
    raise SystemExit(0 if ok else 1)
