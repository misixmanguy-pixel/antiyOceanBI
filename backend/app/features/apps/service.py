"""Apps business logic: multi-credential OAuth, quick-connect, and single-writer TokenKeeper."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.features.apps.scheduler import get_scheduler_runtime_state, reschedule_token_keeper
from app.models.platform import AdAccount, AppCredential, OAuthToken, TokenKeepaliveConfig, TokenRefreshLog
from app.ocean_client.http import OceanApiError
from app.ocean_client.oauth import OceanOAuthClient, build_authorize_url
from app.utils.security import decrypt_secret, encrypt_secret, sign_jwt

_TOKEN_REFRESH_LOCK = threading.Lock()
_FATAL_OAUTH_CODES = {40001, 40002, 40007, 40100, 40105, 40109}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def extract_auth_code(raw: str) -> str:
    """Allow pasting either raw auth_code or the entire callback URL (Handbook 04 §2.4)."""
    cleaned = raw.strip()
    if "://" in cleaned and "?" in cleaned:
        qs = parse_qs(urlparse(cleaned).query)
        for key in ("auth_code", "code"):
            if key in qs and qs[key]:
                return qs[key][0].strip()
    return cleaned


def serialize_credential(cred: AppCredential) -> dict:
    return {
        "id": cred.id,
        "name": cred.name,
        "platform_type": cred.platform_type,
        "app_id": cred.app_id,
        "redirect_uri": cred.redirect_uri,
        "is_active": cred.is_active,
        "last_verified_at": cred.last_verified_at.isoformat() + "Z" if cred.last_verified_at else None,
        "last_verify_status": cred.last_verify_status,
        "secret_configured": bool(cred.app_secret_enc),
    }


def serialize_keepalive_policy(cfg: TokenKeepaliveConfig) -> dict:
    return {
        "auto_refresh_enabled": cfg.auto_refresh_enabled,
        "check_interval_minutes": cfg.check_interval_minutes,
        "access_refresh_ahead_minutes": cfg.access_refresh_ahead_minutes,
        "refresh_token_ahead_days": cfg.refresh_token_ahead_days,
        "max_retry_attempts": cfg.max_retry_attempts,
        "last_run_at": cfg.last_run_at.isoformat() + "Z" if cfg.last_run_at else None,
        "last_run_summary": cfg.last_run_summary,
        "updated_at": cfg.updated_at.isoformat() + "Z" if cfg.updated_at else None,
    }


def serialize_refresh_log(log: TokenRefreshLog) -> dict:
    return {
        "id": log.id,
        "credential_id": log.credential_id,
        "credential_name": log.credential_name,
        "platform_type": log.platform_type,
        "trigger_source": log.trigger_source,
        "action": log.action,
        "rotation_version": log.rotation_version,
        "attempts": log.attempts,
        "message": log.message,
        "created_at": log.created_at.isoformat() + "Z" if log.created_at else None,
    }


def _record_refresh_log(
    db: Session,
    *,
    owner_uid: int,
    cred: AppCredential | None,
    trigger_source: str,
    action: str,
    rotation_version: int = 0,
    attempts: int = 1,
    message: str = "",
) -> None:
    db.add(
        TokenRefreshLog(
            owner_user_id=owner_uid,
            credential_id=cred.id if cred else None,
            credential_name=cred.name if cred else "",
            platform_type=cred.platform_type if cred else "OCEAN_AD",
            trigger_source=trigger_source[:32],
            action=action[:32],
            rotation_version=rotation_version,
            attempts=attempts,
            message=(message or "")[:500],
        )
    )


def get_or_create_keepalive_policy(db: Session, owner_uid: int) -> TokenKeepaliveConfig:
    cfg = db.execute(
        select(TokenKeepaliveConfig).where(TokenKeepaliveConfig.owner_user_id == owner_uid)
    ).scalars().first()
    if cfg is None:
        cfg = TokenKeepaliveConfig(
            owner_user_id=owner_uid,
            auto_refresh_enabled=True,
            check_interval_minutes=15,
            access_refresh_ahead_minutes=120,
            refresh_token_ahead_days=7,
            max_retry_attempts=3,
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def list_token_refresh_logs(db: Session, owner_uid: int, limit: int = 30) -> list[dict]:
    rows = db.execute(
        select(TokenRefreshLog)
        .where(TokenRefreshLog.owner_user_id == owner_uid)
        .order_by(TokenRefreshLog.id.desc())
        .limit(max(1, min(limit, 100)))
    ).scalars().all()
    return [serialize_refresh_log(r) for r in rows]


def get_keepalive_overview(db: Session, owner_uid: int) -> dict:
    cfg = get_or_create_keepalive_policy(db, owner_uid)
    return {
        "policy": serialize_keepalive_policy(cfg),
        "runtime": get_scheduler_runtime_state(),
        "recent_logs": list_token_refresh_logs(db, owner_uid, limit=30),
    }


def update_keepalive_policy(db: Session, owner_uid: int, req) -> dict:
    cfg = get_or_create_keepalive_policy(db, owner_uid)
    if req.auto_refresh_enabled is not None:
        cfg.auto_refresh_enabled = bool(req.auto_refresh_enabled)
    if req.check_interval_minutes is not None:
        cfg.check_interval_minutes = int(req.check_interval_minutes)
    if req.access_refresh_ahead_minutes is not None:
        cfg.access_refresh_ahead_minutes = int(req.access_refresh_ahead_minutes)
    if req.refresh_token_ahead_days is not None:
        cfg.refresh_token_ahead_days = int(req.refresh_token_ahead_days)
    if req.max_retry_attempts is not None:
        cfg.max_retry_attempts = int(req.max_retry_attempts)
    db.commit()
    db.refresh(cfg)
    reschedule_token_keeper(cfg.check_interval_minutes)
    return get_keepalive_overview(db, owner_uid)


def list_credentials(db: Session, owner_uid: int) -> list[dict]:
    rows = db.execute(
        select(AppCredential).where(AppCredential.owner_user_id == owner_uid).order_by(AppCredential.id.asc())
    ).scalars().all()
    return [serialize_credential(r) for r in rows]


def create_credential(db: Session, owner_uid: int, req) -> dict:
    cred = AppCredential(
        owner_user_id=owner_uid,
        name=req.name.strip(),
        platform_type=req.platform_type,
        app_id=req.app_id.strip(),
        app_secret_enc=encrypt_secret(req.app_secret.strip()),
        redirect_uri=req.redirect_uri.strip(),
        is_active=True,
    )
    db.add(cred)
    db.commit()
    db.refresh(cred)
    return serialize_credential(cred)


def update_credential(db: Session, owner_uid: int, cred_id: int, req) -> dict:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    if req.name is not None:
        cred.name = req.name.strip()
    if req.app_secret is not None and req.app_secret.strip():
        cred.app_secret_enc = encrypt_secret(req.app_secret.strip())
    if req.redirect_uri is not None:
        cred.redirect_uri = req.redirect_uri.strip()
    if req.is_active is not None:
        cred.is_active = req.is_active
    db.commit()
    db.refresh(cred)
    return serialize_credential(cred)


def delete_credential(db: Session, owner_uid: int, cred_id: int) -> None:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    # Detach child FK references before deleting parent AppCredential (SQLite PRAGMA foreign_keys=ON)
    for log_row in db.execute(select(TokenRefreshLog).where(TokenRefreshLog.credential_id == cred_id)).scalars().all():
        log_row.credential_id = None
    for acct in db.execute(select(AdAccount).where(AdAccount.credential_id == cred_id)).scalars().all():
        acct.credential_id = None
    for tok in db.execute(select(OAuthToken).where(OAuthToken.credential_id == cred_id)).scalars().all():
        db.delete(tok)
    db.flush()
    db.delete(cred)
    db.commit()


def generate_authorize_url(db: Session, owner_uid: int, user_id: int, cred_id: int) -> dict:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    # Encode {user_id, credential_id} into signed state to avoid callback mismatch (Handbook 04 §2.3)
    state = sign_jwt({"user_id": user_id, "credential_id": cred.id}, "state")
    url = build_authorize_url(
        app_id=cred.app_id,
        redirect_uri=cred.redirect_uri or "http://127.0.0.1:8002/api/v1/accounts/oauth/callback",
        state=state,
        platform_type=cred.platform_type,
    )
    return {"credential_id": cred.id, "authorize_url": url, "state": state}


def verify_credential(db: Session, owner_uid: int, cred_id: int, oauth_client: OceanOAuthClient | None = None) -> dict:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    client = oauth_client or OceanOAuthClient()
    secret = decrypt_secret(cred.app_secret_enc)
    result = client.verify_app_secret(app_id=cred.app_id, secret=secret)
    cred.last_verified_at = _utcnow()
    cred.last_verify_status = str(result.get("status") or "unknown")
    db.commit()
    return {"credential_id": cred.id, **result}


def bind_auth_code(
    db: Session,
    owner_uid: int,
    cred_id: int,
    auth_code_or_url: str,
    subject_key: str = "default",
    trigger_source: str = "manual",
    oauth_client: OceanOAuthClient | None = None,
) -> dict:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    auth_code = extract_auth_code(auth_code_or_url)
    if not auth_code:
        raise HTTPException(status_code=400, detail="无法从输入中提取有效的 auth_code")

    now = _utcnow()
    client = oauth_client or OceanOAuthClient()
    secret = decrypt_secret(cred.app_secret_enc)
    is_simulated = oauth_client is None and auth_code.startswith("demo_auth_code_")

    if is_simulated:
        ts = int(time.time())
        token_data = {
            "access_token": f"demo-access-token-{cred.id}-{ts}",
            "refresh_token": f"demo-refresh-token-{cred.id}-{ts}",
            "expires_in": 86400,
            "refresh_token_expires_in": 2592000,
        }
        cred.last_verified_at = now
        cred.last_verify_status = "ok"
    else:
        try:
            token_data = client.exchange_access_token(app_id=cred.app_id, secret=secret, auth_code=auth_code)
            cred.last_verified_at = now
            cred.last_verify_status = "ok"
        except OceanApiError as exc:
            _record_refresh_log(
                db,
                owner_uid=owner_uid,
                cred=cred,
                trigger_source=trigger_source,
                action="failed",
                rotation_version=0,
                attempts=1,
                message=str(exc)[:450],
            )
            db.commit()
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    access_token = str(token_data.get("access_token") or "")
    refresh_token = str(token_data.get("refresh_token") or "")
    expires_in = int(token_data.get("expires_in") or 86400)
    refresh_expires_in = int(token_data.get("refresh_token_expires_in") or 2592000)

    if not access_token or not refresh_token:
        raise HTTPException(status_code=400, detail="平台返回缺少 access_token 或 refresh_token")

    tok = db.execute(
        select(OAuthToken).where(OAuthToken.credential_id == cred.id, OAuthToken.subject_key == subject_key)
    ).scalars().first()
    if tok is None:
        tok = OAuthToken(
            credential_id=cred.id,
            subject_key=subject_key,
            access_token_enc=encrypt_secret(access_token),
            refresh_token_enc=encrypt_secret(refresh_token),
            expires_at=now + timedelta(seconds=expires_in),
            refresh_expires_at=now + timedelta(seconds=refresh_expires_in),
            rotation_version=1,
            last_refreshed_at=now,
            last_refresh_error="",
        )
        db.add(tok)
    else:
        tok.access_token_enc = encrypt_secret(access_token)
        tok.refresh_token_enc = encrypt_secret(refresh_token)
        tok.expires_at = now + timedelta(seconds=expires_in)
        tok.refresh_expires_at = now + timedelta(seconds=refresh_expires_in)
        tok.rotation_version += 1
        tok.last_refreshed_at = now
        tok.last_refresh_error = ""

    bound_advertisers: list[str] = []
    if not is_simulated:
        try:
            adv_list = client.list_authorized_advertisers(access_token=access_token, app_id=cred.app_id, secret=secret)
            engine_type = "QIANCHUAN" if cred.platform_type == "QIANCHUAN" else "AD_V3"
            for adv in adv_list:
                adv_id = str(adv.get("advertiser_id") or "")
                if not adv_id:
                    continue
                acct = db.execute(
                    select(AdAccount).where(AdAccount.owner_user_id == owner_uid, AdAccount.advertiser_id == adv_id)
                ).scalars().first()
                if acct is None:
                    acct = AdAccount(
                        owner_user_id=owner_uid,
                        credential_id=cred.id,
                        advertiser_id=adv_id,
                        advertiser_name=str(adv.get("advertiser_name") or adv_id),
                        engine_type=engine_type,
                    )
                    db.add(acct)
                else:
                    acct.credential_id = cred.id
                    acct.advertiser_name = str(adv.get("advertiser_name") or acct.advertiser_name)
                bound_advertisers.append(adv_id)
        except OceanApiError:
            pass

    log_action = "exchange_simulated" if is_simulated else "exchanged"
    _record_refresh_log(
        db,
        owner_uid=owner_uid,
        cred=cred,
        trigger_source=trigger_source,
        action=log_action,
        rotation_version=tok.rotation_version,
        attempts=1,
        message=(
            f"联调演示授权码模拟换取令牌（v{tok.rotation_version}，+24h/+30d）"
            if is_simulated
            else f"已通过授权码换取令牌并同步 {len(bound_advertisers)} 个广告账户"
        ),
    )

    # Ensure keepalive policy row exists once user binds an API app
    get_or_create_keepalive_policy(db, owner_uid)
    db.commit()
    return {
        "credential_id": cred.id,
        "bound_advertisers": bound_advertisers,
        "expires_at": tok.expires_at.isoformat() + "Z",
        "refresh_expires_at": tok.refresh_expires_at.isoformat() + "Z",
        "rotation_version": tok.rotation_version,
        "action": log_action,
    }


def quick_connect_app(
    db: Session,
    owner_uid: int,
    user_id: int,
    req,
    oauth_client: OceanOAuthClient | None = None,
) -> dict:
    """One-stop API integration: upsert App ID/Secret/Redirect URI, generate authorize_url, optionally bind auth_code."""
    code_input = (req.auth_code_or_url or "").strip()
    if code_input and not get_settings().can_run_token_refresh:
        raise HTTPException(
            status_code=403,
            detail="无状态 API 节点禁止直接换取或刷新平台 Token，请由唯一 Worker 节点或本地独立模式执行",
        )

    app_id_clean = req.app_id.strip()
    cred = db.execute(
        select(AppCredential).where(
            AppCredential.owner_user_id == owner_uid,
            AppCredential.app_id == app_id_clean,
        )
    ).scalars().first()
    if cred is None:
        cred = AppCredential(
            owner_user_id=owner_uid,
            name=req.name.strip(),
            platform_type=req.platform_type,
            app_id=app_id_clean,
            app_secret_enc=encrypt_secret(req.app_secret.strip()),
            redirect_uri=req.redirect_uri.strip(),
            is_active=True,
        )
        db.add(cred)
    else:
        cred.name = req.name.strip()
        cred.platform_type = req.platform_type
        cred.app_secret_enc = encrypt_secret(req.app_secret.strip())
        if req.redirect_uri.strip():
            cred.redirect_uri = req.redirect_uri.strip()
        cred.is_active = True

    db.commit()
    db.refresh(cred)

    auth_info = generate_authorize_url(db, owner_uid, user_id, cred.id)
    if code_input:
        tok_res = bind_auth_code(
            db,
            owner_uid,
            cred.id,
            code_input,
            subject_key=req.subject_key,
            trigger_source="quick_connect",
            oauth_client=oauth_client,
        )
        db.refresh(cred)
        return {
            "credential": serialize_credential(cred),
            "authorize_url": auth_info["authorize_url"],
            "state": auth_info["state"],
            "token_bound": True,
            "token_result": tok_res,
        }

    return {
        "credential": serialize_credential(cred),
        "authorize_url": auth_info["authorize_url"],
        "state": auth_info["state"],
        "token_bound": False,
        "token_result": None,
    }


def get_token_status(db: Session, owner_uid: int) -> list[dict]:
    """Read-only token health query — NEVER rotates or refreshes tokens (Handbook 04 §3.2)."""
    now = _utcnow()
    cfg = db.execute(
        select(TokenKeepaliveConfig).where(TokenKeepaliveConfig.owner_user_id == owner_uid)
    ).scalars().first()
    access_ahead_min = cfg.access_refresh_ahead_minutes if cfg else 120
    refresh_ahead_days = cfg.refresh_token_ahead_days if cfg else 7

    rows = db.execute(
        select(OAuthToken, AppCredential)
        .join(AppCredential, OAuthToken.credential_id == AppCredential.id)
        .where(AppCredential.owner_user_id == owner_uid)
        .order_by(AppCredential.id.asc())
    ).all()
    items = []
    for tok, cred in rows:
        access_rem_sec = int((tok.expires_at - now).total_seconds())
        refresh_rem_sec = int((tok.refresh_expires_at - now).total_seconds())
        refresh_rem_days = round(refresh_rem_sec / 86400.0, 1)
        access_ttl_pct = max(0, min(100, round(max(0, access_rem_sec) / 86400.0 * 100)))
        refresh_ttl_pct = max(0, min(100, round(max(0, refresh_rem_sec) / (30 * 86400.0) * 100)))
        auto_refresh_due = (access_rem_sec <= access_ahead_min * 60) or (refresh_rem_sec <= refresh_ahead_days * 86400)

        if tok.last_refresh_error:
            status_level = "error"
        elif auto_refresh_due or refresh_rem_days <= refresh_ahead_days or access_rem_sec <= 0:
            status_level = "warn"
        else:
            status_level = "ok"

        items.append(
            {
                "token_id": tok.id,
                "credential_id": cred.id,
                "credential_name": cred.name,
                "platform_type": cred.platform_type,
                "app_id": cred.app_id,
                "subject_key": tok.subject_key,
                "rotation_version": tok.rotation_version,
                "expires_at": tok.expires_at.isoformat() + "Z",
                "refresh_expires_at": tok.refresh_expires_at.isoformat() + "Z",
                "access_remaining_seconds": max(0, access_rem_sec),
                "refresh_remaining_days": max(0.0, refresh_rem_days),
                "access_ttl_pct": access_ttl_pct,
                "refresh_ttl_pct": refresh_ttl_pct,
                "auto_refresh_due": auto_refresh_due,
                "status_level": status_level,
                "last_refreshed_at": tok.last_refreshed_at.isoformat() + "Z" if tok.last_refreshed_at else None,
                "last_refresh_error": tok.last_refresh_error,
            }
        )
    return items


def run_keepalive_once(
    db: Session,
    owner_uid: int | None = None,
    force: bool = False,
    credential_id: int | None = None,
    trigger_source: str = "manual",
    oauth_client: OceanOAuthClient | None = None,
) -> dict:
    """
    Single-writer token keepalive across credentials (NEVER per-account!).
    Protected by single-flight lock, double-checked refresh inside lock, retries, and BI_ROLE guard (Handbook 04 §3.2).
    """
    settings = get_settings()
    if not settings.can_run_token_refresh:
        return {"skipped": True, "reason": "API-only node forbidden from refreshing tokens", "results": []}

    if not _TOKEN_REFRESH_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "TokenKeeper lock busy", "results": []}

    try:
        client = oauth_client or OceanOAuthClient()
        stmt = select(OAuthToken, AppCredential).join(AppCredential, OAuthToken.credential_id == AppCredential.id)
        if owner_uid is not None:
            stmt = stmt.where(AppCredential.owner_user_id == owner_uid)
        if credential_id is not None:
            stmt = stmt.where(AppCredential.id == credential_id)
        rows = db.execute(stmt.order_by(AppCredential.id.asc())).all()

        results: list[dict] = []
        policy_cache: dict[int, TokenKeepaliveConfig] = {}
        refreshed_cnt = 0
        failed_cnt = 0
        skipped_cnt = 0

        for tok, cred in rows:
            policy = policy_cache.get(cred.owner_user_id)
            if policy is None:
                policy = get_or_create_keepalive_policy(db, cred.owner_user_id)
                policy_cache[cred.owner_user_id] = policy

            if trigger_source in ("scheduler", "startup") and not policy.auto_refresh_enabled and not force:
                skipped_cnt += 1
                results.append({"credential_id": cred.id, "action": "auto_disabled"})
                continue

            # Double-check inside lock to avoid double-consuming one-time refresh_token
            db.refresh(tok)
            now = _utcnow()
            access_ahead = timedelta(minutes=policy.access_refresh_ahead_minutes)
            refresh_ahead = timedelta(days=policy.refresh_token_ahead_days)
            need_refresh = bool(force or (tok.expires_at - now <= access_ahead) or (tok.refresh_expires_at - now <= refresh_ahead))

            if not need_refresh:
                skipped_cnt += 1
                results.append({"credential_id": cred.id, "action": "skipped"})
                continue

            try:
                secret = decrypt_secret(cred.app_secret_enc)
                refresh_tok = decrypt_secret(tok.refresh_token_enc)
            except Exception as exc:
                err_msg = str(exc)[:250]
                tok.last_refresh_error = err_msg
                _record_refresh_log(
                    db,
                    owner_uid=cred.owner_user_id,
                    cred=cred,
                    trigger_source=trigger_source,
                    action="failed",
                    rotation_version=tok.rotation_version,
                    attempts=1,
                    message=err_msg,
                )
                db.commit()
                failed_cnt += 1
                results.append({"credential_id": cred.id, "action": "failed", "error": err_msg, "attempts": 1})
                continue

            if oauth_client is None and refresh_tok.startswith("demo-"):
                new_ver = tok.rotation_version + 1
                tok.access_token_enc = encrypt_secret(f"demo-access-token-{cred.id}-v{new_ver}")
                tok.refresh_token_enc = encrypt_secret(f"demo-refresh-token-{cred.id}-v{new_ver}")
                tok.expires_at = now + timedelta(hours=24)
                tok.refresh_expires_at = now + timedelta(days=30)
                tok.rotation_version = new_ver
                tok.last_refreshed_at = now
                tok.last_refresh_error = ""
                _record_refresh_log(
                    db,
                    owner_uid=cred.owner_user_id,
                    cred=cred,
                    trigger_source=trigger_source,
                    action="simulated_refresh",
                    rotation_version=new_ver,
                    attempts=1,
                    message=f"演示令牌安全续期（v{new_ver}，+24h/+30d）",
                )
                db.commit()
                refreshed_cnt += 1
                results.append({"credential_id": cred.id, "action": "simulated_refresh", "rotation_version": new_ver})
                continue

            max_attempts = max(1, int(policy.max_retry_attempts or 1))
            new_data = None
            last_exc: Exception | None = None
            attempts_used = 0

            for attempt in range(1, max_attempts + 1):
                attempts_used = attempt
                try:
                    new_data = client.refresh_access_token(
                        app_id=cred.app_id,
                        secret=secret,
                        refresh_token=refresh_tok,
                    )
                    if not new_data or not new_data.get("access_token") or not new_data.get("refresh_token"):
                        raise OceanApiError("平台刷新响应缺少 access_token 或 refresh_token", code=40001)
                    break
                except OceanApiError as exc:
                    last_exc = exc
                    if exc.code in _FATAL_OAUTH_CODES:
                        # Fatal credential/grant errors must abort immediately to protect one-time state
                        break
                    if attempt < max_attempts:
                        time.sleep(0.05 * attempt)
                except Exception as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        time.sleep(0.05 * attempt)

            if new_data is not None:
                tok.access_token_enc = encrypt_secret(str(new_data["access_token"]))
                tok.refresh_token_enc = encrypt_secret(str(new_data["refresh_token"]))
                tok.expires_at = now + timedelta(seconds=int(new_data.get("expires_in") or 86400))
                tok.refresh_expires_at = now + timedelta(seconds=int(new_data.get("refresh_token_expires_in") or 2592000))
                tok.rotation_version += 1
                tok.last_refreshed_at = now
                tok.last_refresh_error = ""
                _record_refresh_log(
                    db,
                    owner_uid=cred.owner_user_id,
                    cred=cred,
                    trigger_source=trigger_source,
                    action="refreshed",
                    rotation_version=tok.rotation_version,
                    attempts=attempts_used,
                    message=f"令牌自动/手动轮转成功（v{tok.rotation_version}，尝试 {attempts_used} 次）",
                )
                db.commit()
                refreshed_cnt += 1
                results.append(
                    {
                        "credential_id": cred.id,
                        "action": "refreshed",
                        "rotation_version": tok.rotation_version,
                        "attempts": attempts_used,
                    }
                )
            else:
                err_msg = str(last_exc)[:250]
                tok.last_refresh_error = err_msg
                _record_refresh_log(
                    db,
                    owner_uid=cred.owner_user_id,
                    cred=cred,
                    trigger_source=trigger_source,
                    action="failed",
                    rotation_version=tok.rotation_version,
                    attempts=attempts_used or 1,
                    message=err_msg,
                )
                db.commit()
                failed_cnt += 1
                results.append(
                    {
                        "credential_id": cred.id,
                        "action": "failed",
                        "error": err_msg,
                        "attempts": attempts_used or 1,
                    }
                )

        if owner_uid is not None and owner_uid not in policy_cache:
            policy_cache[owner_uid] = get_or_create_keepalive_policy(db, owner_uid)

        run_summary = f"触发:{trigger_source} 成功:{refreshed_cnt} 失败:{failed_cnt} 跳过:{skipped_cnt}"
        run_ts = _utcnow()
        for cfg in policy_cache.values():
            cfg.last_run_at = run_ts
            cfg.last_run_summary = run_summary
        if policy_cache:
            db.commit()

        return {
            "skipped": False,
            "trigger_source": trigger_source,
            "refreshed": refreshed_cnt,
            "failed": failed_cnt,
            "skipped_tokens": skipped_cnt,
            "results": results,
        }
    finally:
        _TOKEN_REFRESH_LOCK.release()
