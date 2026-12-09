"""Acceptance checks for /api-connect quick-connect, OAuth callback auto-bind, and TokenKeeper anti-expiry engine."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.features.apps import service as apps_service
from app.models.auth import User, Workspace
from app.models.platform import AppCredential, OAuthToken, TokenKeepaliveConfig, TokenRefreshLog
from app.ocean_client.http import OceanApiError
from app.utils.security import decrypt_secret, encrypt_secret, hash_password


class _MockOAuthClient:
    def __init__(self, fail_sequence: list[Exception] | None = None) -> None:
        self.calls = 0
        self.fail_sequence = list(fail_sequence or [])

    def refresh_access_token(self, *, app_id: str, secret: str, refresh_token: str):
        self.calls += 1
        if self.fail_sequence:
            exc = self.fail_sequence.pop(0)
            raise exc
        return {
            "access_token": f"rotated-access-{app_id}-c{self.calls}",
            "refresh_token": f"rotated-refresh-{app_id}-c{self.calls}",
            "expires_in": 86400,
            "refresh_token_expires_in": 2592000,
        }


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _run_engine_unit_tests() -> None:
    tmp_db = Path(f"/tmp/antiy_token_engine_{os.getpid()}.db")
    if tmp_db.exists():
        tmp_db.unlink()

    eng = create_engine(f"sqlite:///{tmp_db}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    LocalSess = sessionmaker(bind=eng)

    try:
        with LocalSess() as db:
            ws = Workspace(name="token-unit-ws")
            db.add(ws)
            db.flush()
            user = User(
                workspace_id=ws.id,
                email="token-unit@antiy.local",
                display_name="TokenUnit",
                password_hash=hash_password("UnitPass123"),
                role="admin",
            )
            db.add(user)
            db.flush()
            ws.owner_user_id = user.id

            cred = AppCredential(
                owner_user_id=user.id,
                name="实盘模拟凭证",
                platform_type="OCEAN_AD",
                app_id="1899001122",
                app_secret_enc=encrypt_secret("unit-secret-xyz"),
                redirect_uri="http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
            )
            db.add(cred)
            db.flush()

            now = _utcnow()
            tok = OAuthToken(
                credential_id=cred.id,
                subject_key="default",
                access_token_enc=encrypt_secret("real-acc-1"),
                refresh_token_enc=encrypt_secret("real-ref-1"),
                expires_at=now + timedelta(hours=10),
                refresh_expires_at=now + timedelta(days=20),
                rotation_version=1,
            )
            db.add(tok)
            db.add(
                TokenKeepaliveConfig(
                    owner_user_id=user.id,
                    auto_refresh_enabled=True,
                    check_interval_minutes=15,
                    access_refresh_ahead_minutes=120,
                    refresh_token_ahead_days=7,
                    max_retry_attempts=3,
                )
            )
            db.commit()

            # 1. Fresh token skipped
            c1 = _MockOAuthClient()
            r1 = apps_service.run_keepalive_once(db, owner_uid=user.id, trigger_source="scheduler", oauth_client=c1)
            assert r1["results"][0]["action"] == "skipped" and c1.calls == 0, f"Expected skip: {r1}"

            # 2. Access expiring within 120m threshold -> proactive rotation
            tok.expires_at = _utcnow() + timedelta(minutes=30)
            db.commit()
            c2 = _MockOAuthClient()
            r2 = apps_service.run_keepalive_once(db, owner_uid=user.id, trigger_source="scheduler", oauth_client=c2)
            assert r2["results"][0]["action"] == "refreshed" and r2["results"][0]["rotation_version"] == 2, r2
            assert c2.calls == 1
            db.refresh(tok)
            assert decrypt_secret(tok.access_token_enc).startswith("rotated-access-")
            assert decrypt_secret(tok.refresh_token_enc).startswith("rotated-refresh-")

            # 3. Access fresh (+20h), but Refresh within 7-day threshold (+4d) -> proactive rotation
            tok.expires_at = _utcnow() + timedelta(hours=20)
            tok.refresh_expires_at = _utcnow() + timedelta(days=4)
            db.commit()
            c3 = _MockOAuthClient()
            r3 = apps_service.run_keepalive_once(db, owner_uid=user.id, trigger_source="scheduler", oauth_client=c3)
            assert r3["results"][0]["action"] == "refreshed" and r3["results"][0]["rotation_version"] == 3, r3

            # 4. Transient failure recovers on retry
            c4 = _MockOAuthClient(fail_sequence=[OceanApiError("transient network timeout", code=-1, retryable=True)])
            r4 = apps_service.run_keepalive_once(db, owner_uid=user.id, force=True, oauth_client=c4)
            assert r4["results"][0]["action"] == "refreshed" and r4["results"][0]["attempts"] == 2, r4
            assert c4.calls == 2

            # 5. Fatal OAuth code (40007) aborts immediately without retry
            c5 = _MockOAuthClient(fail_sequence=[OceanApiError("40007: invalid app_secret", code=40007)])
            r5 = apps_service.run_keepalive_once(db, owner_uid=user.id, force=True, oauth_client=c5)
            assert r5["results"][0]["action"] == "failed" and c5.calls == 1, f"Fatal error should not retry: {r5}, calls={c5.calls}"
            db.refresh(tok)
            assert "40007" in tok.last_refresh_error

            # 6. Single-flight lock concurrency guard
            assert apps_service._TOKEN_REFRESH_LOCK.acquire(blocking=False)
            try:
                r6 = apps_service.run_keepalive_once(db, owner_uid=user.id, force=True, oauth_client=_MockOAuthClient())
                assert r6["skipped"] is True and "lock" in r6["reason"].lower(), r6
            finally:
                apps_service._TOKEN_REFRESH_LOCK.release()
    finally:
        if tmp_db.exists():
            tmp_db.unlink()


def run_api_connect_token_checks(base_url: str, headers: dict, db_url: str = "") -> tuple[bool, str]:
    del db_url  # unused; tests run via HTTP + isolated unit temp DB

    secret_val = "super-secret-preflight-xyz-999"
    # 1. Quick-connect step 1: save App ID/Secret without auth_code -> generate state + authorize_url
    r1 = httpx.post(
        f"{base_url}/api/v1/apps/quick-connect",
        headers=headers,
        json={
            "name": "Preflight联调凭证",
            "platform_type": "OCEAN_AD",
            "app_id": "1888777666",
            "app_secret": secret_val,
            "redirect_uri": "http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
            "auth_code_or_url": "",
        },
        timeout=10.0,
    )
    assert r1.status_code == 200, f"quick-connect save failed: {r1.status_code} {r1.text}"
    assert secret_val not in r1.text, "App secret leaked in response!"
    d1 = r1.json()
    assert d1["token_bound"] is False
    assert "state=" in d1["authorize_url"]
    cred_id = d1["credential"]["id"]
    state_tok = d1["state"]

    # 2. Quick-connect step 2: upsert with full callback URL containing demo_auth_code_
    r2 = httpx.post(
        f"{base_url}/api/v1/apps/quick-connect",
        headers=headers,
        json={
            "name": "Preflight联调凭证",
            "platform_type": "OCEAN_AD",
            "app_id": "1888777666",
            "app_secret": secret_val,
            "redirect_uri": "http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
            "auth_code_or_url": "http://127.0.0.1:8002/api/v1/accounts/oauth/callback?auth_code=demo_auth_code_preflight&state=abc",
        },
        timeout=10.0,
    )
    assert r2.status_code == 200, f"quick-connect bind failed: {r2.status_code} {r2.text}"
    d2 = r2.json()
    assert d2["credential"]["id"] == cred_id
    assert d2["token_bound"] is True
    assert d2["token_result"]["rotation_version"] == 1

    # 3. Keepalive policy GET & PUT + scheduler active verification
    rp_get = httpx.get(f"{base_url}/api/v1/apps/keepalive-policy", headers=headers, timeout=10.0)
    assert rp_get.status_code == 200, rp_get.text
    assert rp_get.json()["runtime"]["scheduler_running"] is True, f"Scheduler not running: {rp_get.json()}"

    rp_put = httpx.put(
        f"{base_url}/api/v1/apps/keepalive-policy",
        headers=headers,
        json={
            "auto_refresh_enabled": True,
            "check_interval_minutes": 10,
            "access_refresh_ahead_minutes": 180,
            "refresh_token_ahead_days": 5,
            "max_retry_attempts": 4,
        },
        timeout=10.0,
    )
    assert rp_put.status_code == 200, rp_put.text
    pol = rp_put.json()["policy"]
    assert pol["check_interval_minutes"] == 10 and pol["access_refresh_ahead_minutes"] == 180

    # Restore 15m default
    httpx.put(
        f"{base_url}/api/v1/apps/keepalive-policy",
        headers=headers,
        json={"check_interval_minutes": 15},
        timeout=10.0,
    )

    # 4. Manual single-credential force rotation (version 1 -> 2)
    rk = httpx.post(
        f"{base_url}/api/v1/apps/keepalive",
        headers=headers,
        params={"force": "true", "credential_id": str(cred_id)},
        timeout=10.0,
    )
    assert rk.status_code == 200, rk.text
    rk_json = rk.json()
    assert rk_json["refreshed"] == 1 and rk_json["results"][0]["rotation_version"] == 2, rk_json

    # 5. OAuth callback automatic bind (version 2 -> 3)
    rcb = httpx.get(
        f"{base_url}/api/v1/accounts/oauth/callback",
        params={"auth_code": "demo_auth_code_cb", "state": state_tok},
        timeout=10.0,
    )
    assert rcb.status_code == 200, rcb.text
    rcb_json = rcb.json()
    assert rcb_json["bound"] is True and rcb_json["rotation_version"] == 3, rcb_json

    # 6. Delete credential cleanly even though TokenRefreshLog rows reference it
    rdel = httpx.delete(f"{base_url}/api/v1/apps/{cred_id}", headers=headers, timeout=10.0)
    assert rdel.status_code == 200, f"Delete credential with logs failed: {rdel.status_code} {rdel.text}"

    # 7. Run TokenKeeper engine unit checks with mock client
    _run_engine_unit_tests()

    return True, "api_connect & TokenKeeper checks passed (quick-connect, callback auto-bind, policy, rotation, retry/abort, FK delete)"
