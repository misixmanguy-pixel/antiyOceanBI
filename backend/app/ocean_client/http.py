"""Low-level Ocean Engine HTTP transport: JSON-in-query serialization, retry policy, error translation."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

BASE_OPEN_API = "https://api.oceanengine.com/open_api"
BASE_AD_OPEN_API = "https://ad.oceanengine.com/open_api"

# 常见巨量错误码白话翻译（Handbook 03 §2.7 & 04 §4.4）
OCEAN_ERROR_MESSAGES: dict[int, str] = {
    0: "成功",
    40001: "请求参数错误或 App ID 与授权凭证不匹配",
    40002: "App ID 不存在，请核对开发者后台应用 ID",
    40007: "App Secret 密钥不匹配，请去开放平台重新核对",
    40100: "授权码 auth_code 无效或已被使用（授权码一次性且 10 分钟过期）",
    40102: "Access-Token 已过期或无效",
    40105: "Refresh-Token 已过期或已被轮换（请检查是否多处刷新，需重新扫码授权）",
    40107: "应用未开通该接口权限，请在开放平台申请对应 Scope",
    40110: "广告主账户未授权或已取消授权",
    40200: "触发平台频控限制（QPS 或日配额不足）",
    40900: "日期参数错误或离线报表暂未生成",
    50000: "巨量平台服务端内部异常",
}


class OceanApiError(Exception):
    """Structured error carrying platform code, request_id, and whether retryable."""

    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        http_status: int | None = None,
        request_id: str = "",
        retryable: bool = False,
        raw: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.http_status = http_status
        self.request_id = request_id
        self.retryable = retryable
        self.raw = raw or {}
        super().__init__(message)


def translate_error_code(code: int | None, raw_msg: str = "") -> str:
    if code is None:
        return raw_msg or "未知平台错误"
    zh = OCEAN_ERROR_MESSAGES.get(code)
    if zh:
        return f"{zh} (code={code})"
    return f"{raw_msg or '平台返回异常'} (code={code})"


def serialize_query_params(params: dict[str, Any] | None) -> list[tuple[str, str]]:
    """
    Ocean Engine GET endpoints require list/dict parameters as JSON-encoded strings in query
    (Handbook 14 §2.1 & §2.2), NOT repeated keys (`a=1&a=2`) or `a[]=1`.
    """
    if not params:
        return []
    pairs: list[tuple[str, str]] = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, (list, dict)):
            pairs.append((k, json.dumps(v, ensure_ascii=False, separators=(",", ":"))))
        elif isinstance(v, bool):
            pairs.append((k, "true" if v else "false"))
        else:
            pairs.append((k, str(v)))
    return pairs


def is_retryable_status(http_status: int, platform_code: int | None = None) -> bool:
    """Only network errors, timeouts, 5xx, and 429/rate-limit codes are retryable (Handbook 04 §4.4)."""
    if http_status == 429 or http_status >= 500:
        return True
    if platform_code in (40200, 50000):
        return True
    return False


class OceanHttpClient:
    def __init__(
        self,
        *,
        base_url: str = BASE_OPEN_API,
        timeout: float = 20.0,
        retry_times: int = 2,
        backoff_seconds: float = 1.5,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retry_times = retry_times
        self.backoff_seconds = backoff_seconds
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        absolute_url: str | None = None,
    ) -> dict[str, Any]:
        url = absolute_url if absolute_url else f"{self.base_url}/{path.lstrip('/')}"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if access_token:
            headers["Access-Token"] = access_token

        query_pairs = serialize_query_params(params)
        attempt = 0
        while True:
            try:
                resp = self._client.request(
                    method.upper(),
                    url,
                    params=query_pairs if query_pairs else None,
                    json=json_body,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < self.retry_times:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    attempt += 1
                    continue
                raise OceanApiError(
                    f"网络请求巨量平台失败: {exc}",
                    retryable=True,
                ) from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.retry_times:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    attempt += 1
                    continue
                raise OceanApiError(
                    f"巨量平台 HTTP {resp.status_code} 异常",
                    http_status=resp.status_code,
                    retryable=True,
                )

            try:
                payload = resp.json()
            except Exception as exc:
                raise OceanApiError(
                    f"平台响应非 JSON 格式 (HTTP {resp.status_code})",
                    http_status=resp.status_code,
                    retryable=False,
                ) from exc

            code = payload.get("code")
            request_id = str(payload.get("request_id") or resp.headers.get("X-Tt-Logid") or "")
            if code not in (0, None):
                retryable = is_retryable_status(resp.status_code, code)
                if retryable and attempt < self.retry_times:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    attempt += 1
                    continue
                raise OceanApiError(
                    translate_error_code(code, str(payload.get("message") or "")),
                    code=code,
                    http_status=resp.status_code,
                    request_id=request_id,
                    retryable=retryable,
                    raw=payload,
                )
            return payload
