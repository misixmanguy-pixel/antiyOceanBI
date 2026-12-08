"""Verify Feiyu AES-256-GCM decryption, JSON-in-query serialization, retry policy, and CSV injection protection."""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.ocean_client.http import OceanApiError, OceanHttpClient, serialize_query_params
from app.utils.crypto_feiyu import decrypt_feiyu_field, mask_contact, normalize_contact_identifier
from app.utils.guards import escape_csv_cell


def run_checks() -> tuple[bool, str]:
    count = 0

    # 1. Feiyu AES-256-GCM roundtrip with raw 32-byte key & 64-char hex key
    raw_key = "0123456789abcdef0123456789abcdef"
    hex_key = raw_key.encode("utf-8").hex()
    nonce = os.urandom(12)
    ct = AESGCM(raw_key.encode("utf-8")).encrypt(nonce, b"13800138000", None)
    b64_payload = base64.b64encode(nonce + ct).decode("utf-8")

    assert decrypt_feiyu_field(b64_payload, raw_key) == "13800138000"
    assert decrypt_feiyu_field(b64_payload, hex_key) == "13800138000"
    count += 2

    # 2. Contact cleaning & masking
    assert normalize_contact_identifier("  wx_User01!! ") == "wx_user01"
    assert mask_contact("13800138000") == "138****8000"
    count += 2

    # 3. Ocean Engine JSON-in-query serialization (Handbook 14 §2.2)
    pairs = serialize_query_params(
        {
            "advertiser_id": "12345",
            "dimensions": ["stat_time_day", "material_id"],
            "order_by": [{"field": "stat_cost", "type": "DESC"}],
        }
    )
    pair_dict = dict(pairs)
    assert json.loads(pair_dict["dimensions"]) == ["stat_time_day", "material_id"]
    assert json.loads(pair_dict["order_by"]) == [{"field": "stat_cost", "type": "DESC"}]
    count += 2

    # 4. Retry policy: business errors NEVER retry; 502 retries cleanly
    calls_biz = {"n": 0}

    def handler_biz(_req: httpx.Request) -> httpx.Response:
        calls_biz["n"] += 1
        return httpx.Response(200, json={"code": 40007, "message": "bad secret", "request_id": "req-biz"})

    client_biz = OceanHttpClient(retry_times=2, backoff_seconds=0.01, transport=httpx.MockTransport(handler_biz))
    try:
        client_biz.request("POST", "/oauth2/access_token/")
        raise AssertionError("Expected OceanApiError")
    except OceanApiError as exc:
        assert calls_biz["n"] == 1, f"Business error retried {calls_biz['n']} times!"
        assert exc.request_id == "req-biz"
        assert not exc.retryable
    count += 1

    calls_502 = {"n": 0}

    def handler_502(_req: httpx.Request) -> httpx.Response:
        calls_502["n"] += 1
        if calls_502["n"] < 2:
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(200, json={"code": 0, "data": {"ok": True}})

    client_502 = OceanHttpClient(retry_times=2, backoff_seconds=0.01, transport=httpx.MockTransport(handler_502))
    res = client_502.request("GET", "/v3.0/report/custom/get/")
    assert calls_502["n"] == 2 and res["data"]["ok"] is True
    count += 1

    # 5. CSV formula injection guard
    assert escape_csv_cell("=CMD()") == "'=CMD()"
    assert escape_csv_cell("+SUM(1,2)") == "'+SUM(1,2)"
    assert escape_csv_cell("-100") == "'-100"
    assert escape_csv_cell("@evil") == "'@evil"
    assert escape_csv_cell("正常素材标题") == "正常素材标题"
    count += 5

    return True, f"feiyu_crypto_test passed ({count} assertions)"


if __name__ == "__main__":
    ok, msg = run_checks()
    print(msg)
    raise SystemExit(0 if ok else 1)
