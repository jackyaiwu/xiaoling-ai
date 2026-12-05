from __future__ import annotations

"""
features/user/schemas.py
小灵硬件平台管理端身份认证与个人中心 Pydantic 模型 (Data Transfer Objects)
仅支持管理端邮箱密码登录与 Microsoft Entra ID 企业 SSO
"""

from datetime import datetime
from typing import Annotated, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, EmailStr, Field


AuthProviderType = Literal["password", "microsoft"]


class PasswordLoginRequest(BaseModel):
    """邮箱 + 密码登录请求"""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["password"] = "password"
    email: EmailStr = Field(..., description="用户登录邮箱")
    password: str = Field(..., min_length=1, description="密码明文")


class MicrosoftLoginRequest(BaseModel):
    """Microsoft Entra ID OAuth 2.0 企业单点登录请求 (支持 PKCE S256 校验码)"""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["microsoft"] = "microsoft"
    credential: str = Field(..., min_length=1, description="Microsoft OAuth 授权码 code")
    redirect_uri: Optional[str] = Field(
        default=None, description="OAuth 重定向回调 URI"
    )
    code_verifier: Optional[str] = Field(
        default=None,
        min_length=43,
        max_length=128,
        description="OAuth 2.0 PKCE code_verifier (S256)",
    )


LoginRequest = Annotated[
    Union[
        PasswordLoginRequest,
        MicrosoftLoginRequest,
    ],
    Field(discriminator="provider"),
]


class UserMeResponse(BaseModel):
    """用户全景信息展示模型"""

    id: str = Field(..., description="用户唯一标识 (UUID)")
    email: str = Field(..., description="用户邮箱")
    status: str = Field(..., description="账户状态: active, disabled")
    created_at: Optional[datetime] = Field(default=None, description="创建时间")
    last_login_at: Optional[datetime] = Field(default=None, description="最后登录时间")


class TokenResponse(BaseModel):
    """登录统一返回凭证模型 (Access Token + Refresh Token 双凭据)"""

    access_token: str = Field(..., description="JWT Access Token (时效短，用于业务鉴权)")
    refresh_token: str = Field(
        ..., description="Refresh Token (时效长，用于刷新 Access Token)"
    )
    token_type: str = Field(default="bearer", description="Token 类型: bearer")
    expires_in: int = Field(default=7200, description="Access Token 有效秒数")
    user: UserMeResponse = Field(..., description="当前用户信息")


class RefreshTokenRequest(BaseModel):
    """Token 刷新请求模型"""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1, description="Refresh Token 凭据")


class RefreshTokenResponse(BaseModel):
    """Token 刷新响应模型"""

    access_token: str = Field(..., description="新签发的 JWT Access Token")
    token_type: str = Field(default="bearer", description="Token 类型: bearer")
    expires_in: int = Field(default=7200, description="有效秒数")


class LogoutRequest(BaseModel):
    """主动退出登录请求模型"""

    model_config = ConfigDict(extra="forbid")

    refresh_token: Optional[str] = Field(
        default=None, description="指定需要注销/撤回的 Refresh Token (可选)"
    )


class AuthConfigResponse(BaseModel):
    """管理台公开认证能力配置响应模型（无需鉴权）"""

    password_enabled: bool = Field(..., description="是否启用管理员邮箱密码登录")
    microsoft_enabled: bool = Field(..., description="是否启用 Microsoft Entra ID 企业 SSO 登录")
    azure_tenant_id: str = Field(
        default="", description="Microsoft Entra ID 租户 ID（未启用或未配置时为空）"
    )
    azure_client_id: str = Field(
        default="", description="Microsoft Entra ID 应用 Client ID（未启用或未配置时为空）"
    )
