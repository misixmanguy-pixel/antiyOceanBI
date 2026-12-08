"""Probe P01-P02: Ocean Engine OAuth non-consuming secret checkup & token diagnostics."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ocean_client.oauth import OceanOAuthClient, build_authorize_url


def main() -> int:
    app_id = os.getenv("OCEAN_APP_ID", "").strip()
    secret = os.getenv("OCEAN_APP_SECRET", "").strip()
    redirect_uri = os.getenv("OCEAN_REDIRECT_URI", "http://127.0.0.1:8002/api/v1/accounts/oauth/callback")
    if not app_id or not secret:
        print("Set OCEAN_APP_ID and OCEAN_APP_SECRET env vars to run live probe P01-P02.")
        return 0

    client = OceanOAuthClient()
    check_res = client.verify_app_secret(app_id=app_id, secret=secret)
    auth_url = build_authorize_url(app_id=app_id, redirect_uri=redirect_uri, state="probe_state")
    print(json.dumps({"verify_result": check_res, "sample_authorize_url": auth_url}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
