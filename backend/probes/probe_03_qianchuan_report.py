"""Probe P14-P18: Qianchuan advertiser, material, and All-in-One/Chengfang plan probing."""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ocean_client.qianchuan import QianchuanClient


def main() -> int:
    token = os.getenv("QIANCHUAN_ACCESS_TOKEN", "").strip()
    adv_id = os.getenv("QIANCHUAN_ADVERTISER_ID", "").strip()
    if not token or not adv_id:
        print("Set QIANCHUAN_ACCESS_TOKEN and QIANCHUAN_ADVERTISER_ID env vars to run live probe P14-P18.")
        return 0

    client = QianchuanClient()
    end_dt = (date.today() - timedelta(days=1)).isoformat()
    start_dt = (date.today() - timedelta(days=7)).isoformat()
    adv_rep = client.get_advertiser_report(access_token=token, advertiser_id=adv_id, start_date=start_dt, end_date=end_dt)
    uni_list = client.get_uni_promotion_list(access_token=token, advertiser_id=adv_id)
    print(
        json.dumps(
            {
                "advertiser_report_rows": len(adv_rep.get("list") or []),
                "uni_promotion_count": len(uni_list.get("ad_list") or []),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
