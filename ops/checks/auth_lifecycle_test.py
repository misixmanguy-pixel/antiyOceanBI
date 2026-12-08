"""Auth lifecycle regression test: email normalization, lockout, unlock, forced password change, viewer 403."""

from __future__ import annotations

import httpx


def run_auth_lifecycle_checks(base_url: str, admin_headers: dict[str, str]) -> tuple[bool, str]:
    count = 0
    with httpx.Client(base_url=base_url, timeout=15.0) as c:
        # 1. Create viewer with mixed-case email + whitespace -> normalized!
        test_email_raw = "  Smoke.Viewer@Antiy.Local  "
        init_pwd = "InitPass123"
        new_pwd = "ChangedPass456"
        res = c.post(
            "/api/v1/auth/users",
            headers=admin_headers,
            json={
                "email": test_email_raw,
                "display_name": "冒烟只读成员",
                "password": init_pwd,
                "role": "viewer",
            },
        )
        assert res.status_code == 200, res.text
        uid = res.json()["id"]
        assert res.json()["email"] == "smoke.viewer@antiy.local"
        count += 1

        try:
            # 2. Identical failure message for unknown email vs wrong password (Handbook 12 §3.2)
            bad_unknown = c.post("/api/v1/auth/login", json={"email": "nobody@antiy.local", "password": "wrong"}).json()["detail"]
            bad_pw = c.post("/api/v1/auth/login", json={"email": "SMOKE.VIEWER@ANTIY.LOCAL", "password": "wrong"}).json()["detail"]
            assert bad_unknown == bad_pw, f"Error message leaked existence: {bad_unknown!r} vs {bad_pw!r}"
            count += 1

            # 3. 5 failed attempts trigger lockout (423)
            for _ in range(4):
                r_fail = c.post("/api/v1/auth/login", json={"email": "smoke.viewer@antiy.local", "password": "wrong"})
            assert r_fail.status_code == 423, f"Expected 423 lockout after 5 fails, got {r_fail.status_code}"
            count += 1

            # 4. Admin unlocks user
            unlk = c.post(f"/api/v1/auth/users/{uid}/unlock", headers=admin_headers)
            assert unlk.status_code == 200
            count += 1

            # 5. First login enforces password change before business endpoints
            login_res = c.post("/api/v1/auth/login", json={"email": "  smoke.viewer@ANTIY.local ", "password": init_pwd})
            assert login_res.status_code == 200
            v_tok = login_res.json()["access_token"]
            v_headers = {"Authorization": f"Bearer {v_tok}"}
            blocked = c.get("/api/v1/reports/overview", headers=v_headers)
            assert blocked.status_code == 403
            count += 1

            # 6. Change password -> now can read reports, still 403 on writes (viewer)
            cp = c.post(
                "/api/v1/auth/change-password",
                headers=v_headers,
                json={"old_password": init_pwd, "new_password": new_pwd},
            )
            assert cp.status_code == 200
            assert c.get("/api/v1/reports/overview", headers=v_headers).status_code == 200
            assert c.post("/api/v1/projects", headers=v_headers, json={"name": "forbidden"}).status_code == 403
            count += 2
        finally:
            c.delete(f"/api/v1/auth/users/{uid}", headers=admin_headers)

    return True, f"auth_lifecycle_test passed ({count} assertions)"
