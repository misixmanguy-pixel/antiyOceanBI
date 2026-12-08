"""Qianchuan (标准推广 / 全域推广 / 千川·乘方 3.0) reporting and write client."""

from __future__ import annotations

from typing import Any

from app.ocean_client.http import OceanHttpClient


class QianchuanClient:
    def __init__(self, http_client: OceanHttpClient | None = None) -> None:
        self.http = http_client or OceanHttpClient()

    def get_advertiser_report(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        start_date: str,
        end_date: str,
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """GET /open_api/v1.0/qianchuan/report/advertiser/get/."""
        res = self.http.request(
            "GET",
            "/v1.0/qianchuan/report/advertiser/get/",
            access_token=access_token,
            params={
                "advertiser_id": advertiser_id,
                "start_date": start_date,
                "end_date": end_date,
                "fields": fields or ["stat_cost", "show_cnt", "click_cnt", "pay_order_amount", "pay_order_count"],
            },
        )
        return res.get("data") or {}

    def get_material_report(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        start_date: str,
        end_date: str,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any]:
        """GET /open_api/v1.0/qianchuan/report/ad/material/get/."""
        res = self.http.request(
            "GET",
            "/v1.0/qianchuan/report/ad/material/get/",
            access_token=access_token,
            params={
                "advertiser_id": advertiser_id,
                "start_date": start_date,
                "end_date": end_date,
                "page": page,
                "page_size": min(max(1, page_size), 100),
            },
        )
        return res.get("data") or {}

    def get_uni_promotion_list(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        marketing_goal: str = "LIVE_PROM_GOODS",
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        """GET /open_api/v1.0/qianchuan/uni_promotion/list/ (全域 & 乘方计划列表)."""
        res = self.http.request(
            "GET",
            "/v1.0/qianchuan/uni_promotion/list/",
            access_token=access_token,
            params={
                "advertiser_id": advertiser_id,
                "marketing_goal": marketing_goal,
                "page": page,
                "page_size": min(max(1, page_size), 100),
            },
        )
        return res.get("data") or {}

    def update_uni_promotion_budget_or_roi(
        self,
        *,
        access_token: str,
        advertiser_id: str,
        ad_id: str,
        budget_yuan: float | None = None,
        roi2_goal: float | None = None,
    ) -> dict[str, Any]:
        """Update Qianchuan 全域/乘方 plan budget or target pay ROI."""
        body: dict[str, Any] = {
            "advertiser_id": int(advertiser_id) if str(advertiser_id).isdigit() else advertiser_id,
            "ad_id": int(ad_id) if str(ad_id).isdigit() else ad_id,
        }
        if budget_yuan is not None:
            body["budget"] = round(float(budget_yuan), 2)
        if roi2_goal is not None:
            body["roi2_goal"] = round(float(roi2_goal), 2)
        return self.http.request(
            "POST",
            "/v1.0/qianchuan/uni_promotion/ad/budget/update/",
            access_token=access_token,
            json_body=body,
        )
