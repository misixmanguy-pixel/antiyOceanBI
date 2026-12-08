"""Feiyu CRM clue sync/callback and Ocean Engine Event Manager Conversion API (CAPI) client."""

from __future__ import annotations

import time
from typing import Any

from app.ocean_client.http import OceanHttpClient

CAPI_CONVERSION_URL = "https://analytics.oceanengine.com/api/v2/conversion"


class FeiyuAndCapiClient:
    def __init__(self, http_client: OceanHttpClient | None = None) -> None:
        self.http = http_client or OceanHttpClient()

    def get_feiyu_clues(
        self,
        *,
        access_token: str,
        advertiser_ids: list[str],
        start_time: str,
        end_time: str,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any]:
        """GET /open_api/2/tools/clue/get/."""
        res = self.http.request(
            "GET",
            "/2/tools/clue/get/",
            access_token=access_token,
            params={
                "advertiser_ids": [int(x) if str(x).isdigit() else x for x in advertiser_ids],
                "start_time": start_time,
                "end_time": end_time,
                "page": page,
                "page_size": min(max(1, page_size), 100),
            },
        )
        return res.get("data") or {}

    def callback_feiyu_clue(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        clue_id: str,
        clue_state: int,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """POST /open_api/2/tools/clue/callback/ — feed valid/conversion clue status back to Feiyu."""
        body: dict[str, Any] = {
            "advertiser_id": int(advertiser_id) if str(advertiser_id).isdigit() else advertiser_id,
            "clue_id": clue_id,
            "clue_state": clue_state,
        }
        if extra:
            body.update(extra)
        return self.http.request(
            "POST",
            "/2/tools/clue/callback/",
            access_token=access_token,
            json_body=body,
        )

    def send_conversion_event(
        self,
        *,
        event_type: str,
        click_id: str,
        timestamp_ms: int | None = None,
        properties: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        POST https://analytics.oceanengine.com/api/v2/conversion
        Standard Ocean Engine Event Manager CAPI for consult_clue / wechat / pay events.
        """
        body: dict[str, Any] = {
            "event_type": event_type,
            "context": {
                "ad": {
                    "callback": click_id,
                }
            },
            "timestamp": timestamp_ms or int(time.time() * 1000),
        }
        if properties:
            body["properties"] = properties
        return self.http.request(
            "POST",
            "",
            absolute_url=CAPI_CONVERSION_URL,
            json_body=body,
        )
