"""Apps credential management, quick-connect, and TokenKeeper policy schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AppCredentialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    platform_type: str = Field(default="OCEAN_AD", pattern="^(OCEAN_AD|QIANCHUAN|DOUYIN_OPEN|FEIYU)$")
    app_id: str = Field(min_length=1, max_length=64)
    app_secret: str = Field(min_length=1, max_length=256)
    redirect_uri: str = ""


class AppCredentialUpdate(BaseModel):
    name: str | None = None
    app_secret: str | None = None
    redirect_uri: str | None = None
    is_active: bool | None = None


class BindAuthCodeRequest(BaseModel):
    auth_code_or_url: str = Field(min_length=1)
    subject_key: str = "default"


class QuickConnectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    platform_type: str = Field(default="OCEAN_AD", pattern="^(OCEAN_AD|QIANCHUAN|DOUYIN_OPEN|FEIYU)$")
    app_id: str = Field(min_length=1, max_length=64)
    app_secret: str = Field(min_length=1, max_length=256)
    redirect_uri: str = ""
    auth_code_or_url: str = ""
    subject_key: str = "default"


class KeepalivePolicyUpdate(BaseModel):
    auto_refresh_enabled: bool | None = None
    check_interval_minutes: int | None = Field(default=None, ge=5, le=120)
    access_refresh_ahead_minutes: int | None = Field(default=None, ge=10, le=720)
    refresh_token_ahead_days: int | None = Field(default=None, ge=1, le=25)
    max_retry_attempts: int | None = Field(default=None, ge=1, le=5)
