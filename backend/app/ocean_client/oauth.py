"""Ocean Engine OAuth 2.0 client (authorize URL, code exchange, refresh, secret checkup)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from app.ocean_client.http import OceanApiError, OceanHttpClient


def build_authorize_url(
    *,
    app_id: str,
    redirect_uri: str,
    state: str,
    platform_type: str = "OCEAN_AD",
) -> str:
    """Build official OAuth authorization URL with signed state carrying credential_id (Handbook 04 §2.3)."""
    query = urlencode(
        {
            "app_id": app_id,
            "state": state,
            "redirect_uri": redirect_uri,
        }
    )
    if platform_type == "QIANCHUAN":
        return f"https://qianchuan.jinritemai.com/openapi/qc/audit/oauth.html?{query}"
    return f"https://open.oceanengine.com/audit/oauth.html?{query}"


class OceanOAuthClient:
    def __init__(self, http_client: OceanHttpClient | None = None) -> None:
        self.http = http_client or OceanHttpClient()

    def exchange_access_token(self, *, app_id: str, secret: str, auth_code: str) -> dict[str, Any]:
        """POST /open_api/oauth2/access_token/ (Handbook 14 §2.1)."""
        res = self.http.request(
            "POST",
            "/oauth2/access_token/",
            json_body={
                "app_id": int(app_id) if str(app_id).isdigit() else app_id,
                "secret": secret,
                "grant_type": "auth_code",
                "auth_code": auth_code.strip(),
            },
        )
        return res.get("data") or {}

    def refresh_access_token(self, *, app_id: str, secret: str, refresh_token: str) -> dict[str, Any]:
        """POST /open_api/oauth2/refresh_token/ (one-time rotation: old refresh_token is invalidated)."""
        res = self.http.request(
            "POST",
            "/oauth2/refresh_token/",
            json_body={
                "app_id": int(app_id) if str(app_id).isdigit() else app_id,
                "secret": secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.strip(),
            },
        )
        return res.get("data") or {}

    def verify_app_secret(self, *, app_id: str, secret: str) -> dict[str, Any]:
        """
        Non-consuming credential health check (Handbook 04 §2.5).
        Sends an intentionally invalid probe auth_code to determine whether app_id/secret pass validation.
        """
        try:
            self.exchange_access_token(
                app_id=app_id,
                secret=secret,
                auth_code="__probe_invalid_auth_code__",
            )
            return {"status": "ok", "message": "应用凭证校验通过"}
        except OceanApiError as exc:
            if exc.code == 40002:
                return {"status": "invalid_app_id", "code": exc.code, "message": "App ID 不存在"}
            if exc.code == 40007:
                return {"status": "invalid_secret", "code": exc.code, "message": "App Secret 错误（与授权码无关）"}
            if exc.code in (40100, 40001):
                return {
                    "status": "ok",
                    "code": exc.code,
                    "message": "应用 ID 与 Secret 配对正确（仅探测码无效，可安全去授权）",
                }
            return {
                "status": "unknown",
                "code": exc.code,
                "message": f"未能明确判定凭证状态: {exc}",
            }

    def list_authorized_advertisers(self, *, access_token: str, app_id: str, secret: str) -> list[dict[str, Any]]:
        """GET /open_api/oauth2/advertiser/get/."""
        res = self.http.request(
            "GET",
            "/oauth2/advertiser/get/",
            params={"access_token": access_token, "app_id": app_id, "secret": secret},
        )
        data = res.get("data") or {}
        return list(data.get("list") or [])
