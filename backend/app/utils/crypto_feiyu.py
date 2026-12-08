"""Feiyu CRM AES-256-GCM decryption & lead identifier normalization utilities."""

from __future__ import annotations

import base64
import hashlib
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def decrypt_feiyu_field(encrypted_b64: str, raw_key: str) -> str:
    """
    Decrypt Ocean Engine Feiyu CRM AES-256-GCM sensitive field.
    Format expected: base64(12-byte nonce + ciphertext + 16-byte GCM tag).
    Supports raw 32-byte UTF-8 key, 64-char hex key, or 32-byte base64 key.
    """
    if not encrypted_b64 or not raw_key:
        return ""

    key_bytes = _parse_aes_key(raw_key)
    blob = base64.b64decode(encrypted_b64.strip())
    if len(blob) < 28:
        raise ValueError("Invalid AES-256-GCM payload length")
    nonce, ct_and_tag = blob[:12], blob[12:]
    aesgcm = AESGCM(key_bytes)
    plaintext = aesgcm.decrypt(nonce, ct_and_tag, None)
    return plaintext.decode("utf-8")


def _parse_aes_key(raw_key: str) -> bytes:
    cleaned = raw_key.strip()
    if len(cleaned) == 32:
        return cleaned.encode("utf-8")
    if len(cleaned) == 64 and re.fullmatch(r"[0-9a-fA-F]{64}", cleaned):
        return bytes.fromhex(cleaned)
    decoded = base64.b64decode(cleaned)
    if len(decoded) == 32:
        return decoded
    raise ValueError("Feiyu AES-256 key must be 32 bytes (UTF-8 / 64-hex / base64)")


def normalize_contact_identifier(raw: str | None) -> str:
    """Clean phone/wechat identifiers before matching or hashing (Handbook 03 §2.6)."""
    if not raw:
        return ""
    cleaned = raw.strip().lower()
    # Strip trailing punctuation/noise observed in CRM registrations (Handbook 07 §2)
    cleaned = re.sub(r"[^a-z0-9_\-+@]+$", "", cleaned)
    cleaned = re.sub(r"\s+", "", cleaned)
    return cleaned


def mask_contact(raw: str | None) -> str:
    cleaned = normalize_contact_identifier(raw)
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    if len(cleaned) >= 11 and cleaned.isdigit():
        return cleaned[:3] + "****" + cleaned[-4:]
    return cleaned[:2] + "***" + cleaned[-2:]


def hash_contact(raw: str | None) -> str:
    cleaned = normalize_contact_identifier(raw)
    if not cleaned:
        return ""
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
