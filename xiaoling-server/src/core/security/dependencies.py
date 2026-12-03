from __future__ import annotations

from typing import Annotated, Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config.logger import get_logger
from core.dependencies import DbConnDep, EnforcerDep, SettingsDep
from core.security.jwt import AppUser, decode_access_token
from features.user.repository import UserRepository

logger = get_logger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)


async def _fetch_user_by_id(executor, user_id: str) -> Optional[dict]:
    return await UserRepository(executor).get_user_by_id(user_id)


async def get_current_user(
    settings: SettingsDep,
    conn: DbConnDep,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> AppUser:
    """强制鉴权依赖项：校验 Bearer Token 并查询 usr_users 活跃用户"""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header or Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(
        credentials.credentials, secret_key=settings.server.effective_jwt_secret
    )
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token payload missing user id (sub)",
        )

    user = await _fetch_user_by_id(conn, str(user_id))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deleted",
        )

    if user.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )

    return AppUser(
        id=user["id"],
        email=user["email"],
        status=user["status"],
        created_at=user.get("created_at"),
        last_login_at=user.get("last_login_at"),
    )


CurrentUserDep = Annotated[AppUser, Depends(get_current_user)]


async def get_optional_user(
    settings: SettingsDep,
    conn: DbConnDep,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Optional[AppUser]:
    """可选鉴权依赖项：若未携带或 Token 失效则返回 None"""
    if not credentials or not credentials.credentials:
        return None
    try:
        return await get_current_user(settings=settings, conn=conn, credentials=credentials)
    except HTTPException:
        return None


OptionalUserDep = Annotated[Optional[AppUser], Depends(get_optional_user)]


async def check_permissions(
    request: Request,
    user: CurrentUserDep,
    enforcer: EnforcerDep,
) -> AppUser:
    """HTTP 细粒度 RBAC 权限拦截依赖项"""
    method = request.method.upper()
    path = request.url.path

    has_permission = enforcer.enforce(str(user.id), path, method)

    if not has_permission:
        try:
            logger.info(
                f"[Casbin] 用户 [{user.id}] 初始权限校验未通过，正在从 DB 热重载最新策略: {method} {path}"
            )
            await enforcer.load_policy()
            has_permission = enforcer.enforce(str(user.id), path, method)
            if has_permission:
                logger.info(
                    f"[Casbin] 策略热重载后校验通过: [{user.id}] -> {method} {path}"
                )
        except Exception as reload_err:
            logger.warning(f"[Casbin] 惰性热重载策略异常: {reload_err}")

    if not has_permission:
        logger.warning(f"[RBAC Denied] 用户 {user.id} ({user.email}) 无权访问 {method} {path}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"无访问权限: 无法执行 {method} {path}",
        )
    return user


AuthorizedUserDep = Annotated[AppUser, Depends(check_permissions)]
