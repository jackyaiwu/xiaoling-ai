from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime
from typing import Any, Dict, Optional

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel, EmailStr, Field

DEFAULT_ACCESS_TOKEN_EXPIRE_SECONDS = 2 * 3600
DEFAULT_REFRESH_TOKEN_EXPIRE_SECONDS = 30 * 24 * 3600

PLATFORM_ACCESS_TOKEN_EXPIRES: Dict[str, int] = {
    "web": 2 * 3600,
    "default": 2 * 3600,
}


class AppUser(BaseModel):
    """当前鉴权成功的用户领域模型"""

    id: str = Field(..., description="用户唯一标识 (UUID)")
    email: EmailStr = Field(..., description="用户邮箱")
    status: str = Field(..., description="账户状态: active, disabled")
    created_at: Optional[datetime] = Field(default=None, description="创建时间")
    last_login_at: Optional[datetime] = Field(default=None, description="最后登录时间")


def get_platform_access_token_expires(client_platform: Optional[str]) -> int:
    platform = (client_platform or "").strip().lower()
    return PLATFORM_ACCESS_TOKEN_EXPIRES.get(platform, PLATFORM_ACCESS_TOKEN_EXPIRES["default"])


def create_access_token(
    user_id: str,
    email: str,
    secret_key: str,
    expires_seconds: int = DEFAULT_ACCESS_TOKEN_EXPIRE_SECONDS,
) -> str:
    """使用显式注入的密钥生成标准 HS256 JWT Access Token"""
    if not secret_key or not secret_key.strip():
        raise ValueError("JWT secret_key must not be empty")
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "email": email,
        "token_type": "app_user",
        "iat": now,
        "exp": now + expires_seconds,
    }
    return jwt.encode(payload, secret_key, algorithm="HS256")


def decode_access_token(token: str, secret_key: str) -> Dict[str, Any]:
    """使用显式注入的密钥解码并校验 JWT Access Token"""
    if not secret_key or not secret_key.strip():
        raise ValueError("JWT secret_key must not be empty")
    try:
        payload = jwt.decode(token, secret_key, algorithms=["HS256"])
        if payload.get("token_type") != "app_user":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
            )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token signature",
        )


def generate_raw_refresh_token() -> str:
    return f"rt_{secrets.token_urlsafe(48)}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
