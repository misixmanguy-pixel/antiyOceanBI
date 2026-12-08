"""Auth feature Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class UserCreateRequest(BaseModel):
    email: str
    display_name: str = ""
    password: str
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")
    perm_pages: list[str] | None = None
    perm_accounts: list[int] | None = None
    role_template_id: int | None = None


class UserUpdateRequest(BaseModel):
    display_name: str | None = None
    role: str | None = Field(default=None, pattern="^(admin|member|viewer)$")
    perm_pages: list[str] | None = None
    perm_accounts: list[int] | None = None
    clear_perm_pages: bool = False
    clear_perm_accounts: bool = False
    role_template_id: int | None = None
    is_active: bool | None = None


class ResetPasswordRequest(BaseModel):
    new_password: str


class RoleTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    role: str = Field(default="member", pattern="^(admin|member|viewer)$")
    perm_pages: list[str] | None = None
    perm_accounts: list[int] | None = None


class RoleTemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    role: str | None = Field(default=None, pattern="^(admin|member|viewer)$")
    perm_pages: list[str] | None = None
    perm_accounts: list[int] | None = None


class UserOut(BaseModel):
    id: int
    workspace_id: int
    email: str
    display_name: str
    role: str
    perm_pages: list[str] | None
    perm_accounts: list[int] | None
    role_template_id: int | None
    is_active: bool
    must_change_password: bool
    failed_login_count: int
    locked_until: datetime | None
    last_login_at: datetime | None
    allowed_pages: list[str] | None = None
    page_catalog: dict[str, Any] | None = None
