"""Security utilities: email normalization, bcrypt passwords, Fernet secrets, multi-channel JWT."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db


def normalize_email(email: str) -> str:
    """Single email normalization helper shared by user creation and login (Handbook 12 §3.1)."""
    return (email or "").strip().lower()


def validate_password_strength(password: str) -> None:
    """Require >= 8 characters with both letters and digits (Handbook 12 §2)."""
    if not password or len(password) < 8:
        raise HTTPException(status_code=400, detail="密码长度至少 8 位")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise HTTPException(status_code=400, detail="密码必须同时包含字母和数字")


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def _fernet_instance() -> Fernet:
    key_material = hashlib.sha256(get_settings().secret_key.encode("utf-8")).digest()
    fernet_key = base64.urlsafe_b64encode(key_material)
    return Fernet(fernet_key)


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _fernet_instance().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _fernet_instance().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("凭据解密失败，请检查 SECRET_KEY 是否一致") from exc


def sign_jwt(payload: dict[str, Any], token_type: str = "access") -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    if token_type == "refresh":
        exp = now + timedelta(days=settings.jwt_refresh_days)
    elif token_type == "state":
        exp = now + timedelta(minutes=15)
    else:
        exp = now + timedelta(minutes=settings.jwt_access_minutes)
    body = {**payload, "typ": token_type, "iat": int(now.timestamp()), "exp": int(exp.timestamp())}
    return jwt.encode(body, settings.secret_key, algorithm="HS256")


def decode_jwt(token: str, expected_type: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    data = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    if expected_type and data.get("typ") != expected_type:
        raise jwt.InvalidTokenError("Token type mismatch")
    return data


def _extract_candidate_tokens(request: Request) -> list[str]:
    """Try multiple auth channels in order (Authorization -> Cookie -> Query) per Handbook 12 §4."""
    candidates: list[str] = []
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            candidates.append(tok)
    cookie_tok = request.cookies.get("bi_access_token")
    if cookie_tok:
        candidates.append(cookie_tok.strip())
    query_tok = request.query_params.get("access_token")
    if query_tok:
        candidates.append(query_tok.strip())
    return candidates


def get_current_user(request: Request, db: Session = Depends(get_db)):
    """Authenticate request across channels, enforce read-only role writes & page guard uniformly."""
    from app.models.auth import User
    from app.utils.perm import page_denied

    candidates = _extract_candidate_tokens(request)
    if not candidates:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录或会话已失效")

    payload: dict[str, Any] | None = None
    for tok in candidates:
        try:
            payload = decode_jwt(tok, expected_type="access")
            break
        except Exception:
            continue

    if not payload or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录令牌无效或已过期")

    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已停用")

    # 强制首次改密拦截（仅放行 /auth/me 与 /auth/change-password 与 /auth/logout）
    path = request.url.path
    if user.must_change_password and not (
        path.endswith("/auth/me")
        or path.endswith("/auth/change-password")
        or path.endswith("/auth/logout")
    ):
        raise HTTPException(status_code=403, detail="首次登录必须先修改密码")

    # 只读角色写操作统一拦截（Handbook 03 §2.3 & 12 §1）
    if user.role == "viewer" and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        # 允许登出、改自己的密码与只读计算类 POST（诊断与基建预检预览），写接口全拦截
        if not (
            path.endswith("/auth/logout")
            or path.endswith("/auth/change-password")
            or path.endswith("/history/diagnose")
            or path.endswith("/automation/batch/preview")
        ):
            raise HTTPException(status_code=403, detail="只读账号无权执行修改操作")

    # 统一页面权限闸门（Handbook 12 §1.1）
    if page_denied(user, path):
        raise HTTPException(status_code=403, detail="当前账号未被授予该功能页面权限")

    return user
