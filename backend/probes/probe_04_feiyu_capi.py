"""Probe P19-P23: Feiyu CRM clue pull, AES-256-GCM decryption, and CAPI conversion test."""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ocean_client.feiyu_capi import FeiyuAndCapiClient
from app.utils.crypto_feiyu import decrypt_feiyu_field, mask_contact


def main() -> int:
    token = os.getenv("OCEAN_ACCESS_TOKEN", "").strip()
    adv_id = os.getenv("OCEAN_ADVERTISER_ID", "").strip()
    aes_key = os.getenv("FEIYU_AES_KEY", "").strip()
    if not token or not adv_id:
        print("Set OCEAN_ACCESS_TOKEN and OCEAN_ADVERTISER_ID (and optional FEIYU_AES_KEY) to run probe P19-P23.")
        return 0

    client = FeiyuAndCapiClient()
    end_dt = date.today().isoformat()
    start_dt = (date.today() - timedelta(days=3)).isoformat()
    res = client.get_feiyu_clues(
        access_token=token,
        advertiser_ids=[adv_id],
        start_time=f"{start_dt} 00:00:00",
        end_time=f"{end_dt} 23:59:59",
    )
    clues = res.get("list") or []
    sample = clues[0] if clues else None
    decrypted_preview = None
    if sample and aes_key and sample.get("telephone"):
        try:
            decrypted_preview = mask_contact(decrypt_feiyu_field(str(sample["telephone"]), aes_key))
        except Exception as exc:
            decrypted_preview = f"decrypt_error: {exc}"

    print(
        json.dumps(
            {"clue_count": len(clues), "sample_keys": list(sample.keys()) if sample else [], "masked_phone": decrypted_preview},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
