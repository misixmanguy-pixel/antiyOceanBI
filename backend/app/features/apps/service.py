"""Apps business logic: multi-credential OAuth, callback URL extraction, and single-writer TokenKeeper."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.platform import AdAccount, AppCredential, OAuthToken
from app.ocean_client.http import OceanApiError
from app.ocean_client.oauth import OceanOAuthClient, build_authorize_url
from app.utils.security import decrypt_secret, encrypt_secret, sign_jwt

_TOKEN_REFRESH_LOCK = threading.Lock()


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
    oauth_client: OceanOAuthClient | None = None,
) -> dict:
    cred = db.get(AppCredential, cred_id)
    if not cred or cred.owner_user_id != owner_uid:
        raise HTTPException(status_code=404, detail="应用凭证不存在")
    auth_code = extract_auth_code(auth_code_or_url)
    if not auth_code:
        raise HTTPException(status_code=400, detail="无法从输入中提取有效的 auth_code")

    client = oauth_client or OceanOAuthClient()
    secret = decrypt_secret(cred.app_secret_enc)
    try:
        token_data = client.exchange_access_token(app_id=cred.app_id, secret=secret, auth_code=auth_code)
    except OceanApiError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = _utcnow()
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

    # 同步已授权广告主
    bound_advertisers = []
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

    db.commit()
    return {
        "credential_id": cred.id,
        "bound_advertisers": bound_advertisers,
        "expires_at": tok.expires_at.isoformat() + "Z",
        "refresh_expires_at": tok.refresh_expires_at.isoformat() + "Z",
    }


def get_token_status(db: Session, owner_uid: int) -> list[dict]:
    """Read-only token health query — NEVER rotates or refreshes tokens (Handbook 04 §3.2)."""
    now = _utcnow()
    rows = db.execute(
        select(OAuthToken, AppCredential)
        .join(AppCredential, OAuthToken.credential_id == AppCredential.id)
        .where(AppCredential.owner_user_id == owner_uid)
        .order_by(AppCredential.id.asc())
    ).all()
    items = []
    for tok, cred in rows:
        access_rem_sec = int((tok.expires_at - now).total_seconds())
        refresh_rem_days = round((tok.refresh_expires_at - now).total_seconds() / 86400.0, 1)
        if tok.last_refresh_error:
            status_level = "error"
        elif refresh_rem_days <= 3 or access_rem_sec <= 0:
            status_level = "warn"
        else:
            status_level = "ok"
        items.append(
            {
                "token_id": tok.id,
                "credential_id": cred.id,
                "credential_name": cred.name,
                "platform_type": cred.platform_type,
                "subject_key": tok.subject_key,
                "rotation_version": tok.rotation_version,
                "expires_at": tok.expires_at.isoformat() + "Z",
                "refresh_expires_at": tok.refresh_expires_at.isoformat() + "Z",
                "access_remaining_seconds": max(0, access_rem_sec),
                "refresh_remaining_days": refresh_rem_days,
                "status_level": status_level,
                "last_refreshed_at": tok.last_refreshed_at.isoformat() + "Z" if tok.last_refreshed_at else None,
                "last_refresh_error": tok.last_refresh_error,
            }
        )
    return items


def run_keepalive_once(db: Session, owner_uid: int | None = None, force: bool = False, oauth_client: OceanOAuthClient | None = None) -> dict:
    """
    Single-writer token keepalive across credentials (NEVER per-account!).
    Protected by single-flight lock and BI_ROLE guard (Handbook 04 §3.2).
    """
    settings = get_settings()
    if not settings.can_run_token_refresh:
        return {"skipped": True, "reason": "API-only node forbidden from refreshing tokens", "results": []}

    if not _TOKEN_REFRESH_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "TokenKeeper lock busy", "results": []}

    try:
        now = _utcnow()
        ahead = timedelta(seconds=settings.token_refresh_ahead_seconds)
        client = oauth_client or OceanOAuthClient()
        stmt = select(OAuthToken, AppCredential).join(AppCredential, OAuthToken.credential_id == AppCredential.id)
        if owner_uid is not None:
            stmt = stmt.where(AppCredential.owner_user_id == owner_uid)
        rows = db.execute(stmt).all()
        results = []
        for tok, cred in rows:
            need_refresh = force or (tok.expires_at - now <= ahead) or ((tok.refresh_expires_at - now).days < 3)
            if not need_refresh:
                results.append({"credential_id": cred.id, "action": "skipped"})
                continue
            try:
                secret = decrypt_secret(cred.app_secret_enc)
                refresh_tok = decrypt_secret(tok.refresh_token_enc)
                new_data = client.refresh_access_token(app_id=cred.app_id, secret=secret, refresh_token=refresh_tok)
                tok.access_token_enc = encrypt_secret(str(new_data["access_token"]))
                tok.refresh_token_enc = encrypt_secret(str(new_data["refresh_token"]))
                tok.expires_at = now + timedelta(seconds=int(new_data.get("expires_in") or 86400))
                tok.refresh_expires_at = now + timedelta(seconds=int(new_data.get("refresh_token_expires_in") or 2592000))
                tok.rotation_version += 1
                tok.last_refreshed_at = now
                tok.last_refresh_error = ""
                db.commit()
                results.append({"credential_id": cred.id, "action": "refreshed", "rotation_version": tok.rotation_version})
            except Exception as exc:
                tok.last_refresh_error = str(exc)[:250]
                db.commit()
                results.append({"credential_id": cred.id, "action": "failed", "error": str(exc)})
        return {"skipped": False, "results": results}
    finally:
        _TOKEN_REFRESH_LOCK.release()
