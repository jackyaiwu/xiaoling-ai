from __future__ import annotations

"""
统一认证与个人中心路由 (Feature: User - Router)
公开认证前缀: /pbl/auth
受控用户前缀: /usr
"""

from typing import Optional
from fastapi import APIRouter, HTTPException, status

from core.dependencies import ClientMetaDep
from core.schemas import ApiResponse
from core.security.dependencies import AuthorizedUserDep, OptionalUserDep
from core.security.rate_limit import SlidingWindowRateLimiter
from features.user.dependencies import UserServiceDep
from features.user.schemas import (
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    RefreshTokenResponse,
    TokenResponse,
    UserMeResponse,
)

public_router = APIRouter(prefix="/pbl/auth", tags=["Auth / 公开认证"])
router = APIRouter(prefix="/usr", tags=["User / 用户中心"])

_auth_ip_limiter = SlidingWindowRateLimiter(max_requests=40, window_seconds=60.0)


# ============================================================================
# 1. 公开认证端点 (/pbl/auth/*)
# ============================================================================
@public_router.post(
    "/login",
    response_model=ApiResponse[TokenResponse],
    summary="管理平台用户登录",
    description="小灵管理平台登录入口（按 provider 区分多态模型），支持邮箱密码登录与 Microsoft Entra ID 企业 SSO，下发双 Token。",
)
async def unified_login(
    payload: LoginRequest,
    user_service: UserServiceDep,
    client_meta: ClientMetaDep,
):
    if not _auth_ip_limiter.allow(f"login:{client_meta.ip or 'unknown'}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="登录尝试过于频繁，请稍候再试",
        )
    data = await user_service.login(
        payload,
        client_platform=client_meta.platform,
        client_ip=client_meta.ip,
        user_agent=client_meta.user_agent,
    )
    return ApiResponse.ok(data=data)


@public_router.post(
    "/refresh",
    response_model=ApiResponse[RefreshTokenResponse],
    summary="刷新 Access Token",
    description="使用持久化存储的 Refresh Token 凭据安全换发新的短期 Access Token。",
)
async def refresh_access_token(
    payload: RefreshTokenRequest,
    user_service: UserServiceDep,
    client_meta: ClientMetaDep,
):
    if not _auth_ip_limiter.allow(f"refresh:{client_meta.ip or 'unknown'}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="令牌刷新请求过于频繁，请稍候再试",
        )
    data = await user_service.refresh(
        payload,
        client_ip=client_meta.ip,
        user_agent=client_meta.user_agent,
    )
    return ApiResponse.ok(data=data)


# ============================================================================
# 2. 用户中心受控端点 (/usr/*)
# ============================================================================
@router.post(
    "/logout",
    response_model=ApiResponse[None],
    summary="退出登录",
    description="主动安全退出登录：可携带 Authorization: Bearer 或 Refresh Token，撤回持久化 Token 会话并记录登出审计日志。",
)
async def logout(
    user_service: UserServiceDep,
    client_meta: ClientMetaDep,
    current_user: OptionalUserDep,
    payload: Optional[LogoutRequest] = None,
):
    await user_service.logout(
        user_id=current_user.id if current_user else None,
        email=current_user.email if current_user else None,
        refresh_token=payload.refresh_token if payload else None,
        client_platform=client_meta.platform,
        client_ip=client_meta.ip,
        user_agent=client_meta.user_agent,
    )
    return ApiResponse.ok(message="已安全退出登录")


@router.get(
    "/me",
    response_model=ApiResponse[UserMeResponse],
    summary="查询个人信息",
    description="获取当前登录用户的全景信息（需携带 Authorization: Bearer Token，受 Casbin RBAC 细粒度权限管控）。",
)
async def get_my_profile(
    current_user: AuthorizedUserDep,
):
    return ApiResponse.ok(
        data=UserMeResponse(
            id=current_user.id,
            email=current_user.email,
            status=current_user.status,
            created_at=current_user.created_at,
            last_login_at=current_user.last_login_at,
        )
    )
