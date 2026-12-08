"""Probe P07-P12: Ocean Engine Marketing API v3.0 custom report dimensions, page_size=100 latency, and topic coverage."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ocean_client.ad_v3 import OceanAdV3Client


def main() -> int:
    token = os.getenv("OCEAN_ACCESS_TOKEN", "").strip()
    adv_id = os.getenv("OCEAN_ADVERTISER_ID", "").strip()
    if not token or not adv_id:
        print("Set OCEAN_ACCESS_TOKEN and OCEAN_ADVERTISER_ID env vars to run live probe P07-P12.")
        return 0

    client = OceanAdV3Client()
    t0 = time.monotonic()
    cfg = client.get_custom_report_config(access_token=token, advertiser_id=adv_id)
    cfg_ms = int((time.monotonic() - t0) * 1000)

    end_dt = (date.today() - timedelta(days=1)).isoformat()
    start_dt = (date.today() - timedelta(days=7)).isoformat()

    t1 = time.monotonic()
    acct_rep = client.get_custom_report(
        access_token=token,
        advertiser_id=adv_id,
        data_topic="BASIC_DATA",
        dimensions=["stat_time_day"],
        metrics=["stat_cost", "show_cnt", "click_cnt", "convert_cnt"],
        start_time=f"{start_dt} 00:00:00",
        end_time=f"{end_dt} 23:59:59",
        page_size=100,
    )
    rep_ms = int((time.monotonic() - t1) * 1000)
    print(
        json.dumps(
            {
                "config_ms": cfg_ms,
                "report_ms": rep_ms,
                "config_topics": len(cfg.get("list") or []),
                "rows_returned": len(acct_rep.get("rows") or []),
                "sample_row": (acct_rep.get("rows") or [None])[0],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
