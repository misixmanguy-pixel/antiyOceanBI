"""Ocean Engine Marketing API v3.0 (AD 升级版 / 智擎版) reporting, quota, and write client."""

from __future__ import annotations

from typing import Any

from app.ocean_client.http import OceanHttpClient


class OceanAdV3Client:
    def __init__(self, http_client: OceanHttpClient | None = None) -> None:
        self.http = http_client or OceanHttpClient()

    def get_custom_report_config(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        data_topics: list[str] | None = None,
    ) -> dict[str, Any]:
        """GET /open_api/v3.0/report/custom/config/get/ — discover legal dimensions & metrics."""
        params: dict[str, Any] = {"advertiser_id": advertiser_id}
        if data_topics:
            params["data_topics"] = data_topics
        res = self.http.request(
            "GET",
            "/v3.0/report/custom/config/get/",
            access_token=access_token,
            params=params,
        )
        return res.get("data") or {}

    def get_custom_report(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        dimensions: list[str],
        metrics: list[str],
        start_time: str,
        end_time: str,
        data_topic: str = "BASIC_DATA",
        filters: list[dict[str, Any]] | None = None,
        order_by: list[dict[str, str]] | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any]:
        """
        GET /open_api/v3.0/report/custom/get/
        Enforces Ocean Engine limits: page_size <= 100 and explicit stable order_by (Handbook 14 §2.2).
        """
        safe_page_size = min(max(1, page_size), 100)
        safe_order = order_by or [{"field": "stat_cost", "type": "DESC"}]
        params: dict[str, Any] = {
            "advertiser_id": advertiser_id,
            "data_topic": data_topic,
            "dimensions": dimensions,
            "metrics": metrics,
            "start_time": start_time,
            "end_time": end_time,
            "order_by": safe_order,
            "page": page,
            "page_size": safe_page_size,
        }
        if filters:
            params["filters"] = filters
        res = self.http.request(
            "GET",
            "/v3.0/report/custom/get/",
            access_token=access_token,
            params=params,
        )
        return res.get("data") or {}

    def create_async_report_task(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        task_name: str,
        data_topic: str,
        dimensions: list[str],
        metrics: list[str],
        start_time: str,
        end_time: str,
    ) -> dict[str, Any]:
        """POST /open_api/v3.0/report/custom/async_task/create/ for large-volume historical backfills."""
        res = self.http.request(
            "POST",
            "/v3.0/report/custom/async_task/create/",
            access_token=access_token,
            json_body={
                "advertiser_id": int(advertiser_id) if str(advertiser_id).isdigit() else advertiser_id,
                "task_name": task_name,
                "data_topic": data_topic,
                "dimensions": dimensions,
                "metrics": metrics,
                "start_time": start_time,
                "end_time": end_time,
            },
        )
        return res.get("data") or {}

    def get_active_quota(self, *, access_token: str, advertiser_id: str) -> dict[str, Any]:
        """GET /open_api/v3.0/tools/quota/get/ — monitor active promotion quota."""
        res = self.http.request(
            "GET",
            "/2/tools/quota/get/",
            access_token=access_token,
            params={"advertiser_id": advertiser_id},
        )
        return res.get("data") or {}

    def update_promotion_status(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        promotion_ids: list[str],
        opt_status: str,
    ) -> dict[str, Any]:
        """POST /open_api/v3.0/promotion/status/update/ (ENABLE | DISABLE)."""
        return self.http.request(
            "POST",
            "/v3.0/promotion/status/update/",
            access_token=access_token,
            json_body={
                "advertiser_id": int(advertiser_id) if str(advertiser_id).isdigit() else advertiser_id,
                "data": [
                    {"promotion_id": int(pid) if str(pid).isdigit() else pid, "opt_status": opt_status}
                    for pid in promotion_ids
                ],
            },
        )

    def update_promotion_budget(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        promotion_id: str,
        budget_yuan: float,
    ) -> dict[str, Any]:
        """POST /open_api/v3.0/promotion/budget/update/."""
        return self.http.request(
            "POST",
            "/v3.0/promotion/budget/update/",
            access_token=access_token,
            json_body={
                "advertiser_id": int(advertiser_id) if str(advertiser_id).isdigit() else advertiser_id,
                "data": [
                    {
                        "promotion_id": int(promotion_id) if str(promotion_id).isdigit() else promotion_id,
                        "budget": round(float(budget_yuan), 2),
                    }
                ],
            },
        )
