"""认证接口的请求响应模型。"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern="^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=100)
    display_name: str = Field(min_length=1, max_length=100)
    org_tags: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]] = Field(
        default_factory=list, max_length=10
    )

    @field_validator("org_tags")
    @classmethod
    def normalize_org_tags(cls, names: list[str]) -> list[str]:
        return list(dict.fromkeys(name for name in names if name))


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=100)


class MeResponse(BaseModel):
    user_id: int
    username: str
    display_name: str
    is_admin: bool
    org_tags: list[str]


class AuthResponse(BaseModel):
    access_token: str
    user: MeResponse
