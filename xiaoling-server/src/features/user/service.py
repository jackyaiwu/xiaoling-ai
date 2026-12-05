from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import casbin
import httpx
from fastapi import HTTPException, status

from config.logger import get_logger
from core.container import EmailCodeStore
from core.mail.service import EmailService
from core.security.jwt import (
    DEFAULT_REFRESH_TOKEN_EXPIRE_SECONDS,
    create_access_token,
    decode_access_token,
    generate_raw_refresh_token,
    get_platform_access_token_expires,
    hash_token,
)
from core.settings.repository import SettingsRepository
from features.user.repository import UserRepository
from features.user.schemas import (
    LoginRequest,
    RefreshTokenRequest,
    RefreshTokenResponse,
    TokenResponse,
    UserMeResponse,
)
from features.user.strategies import (
    MicrosoftAuthStrategy,
    PasswordAuthStrategy,
    verify_password_async,
)

logger = get_logger(__name__)

__all__ = [
    "UserService",
    "create_access_token",
    "decode_access_token",
    "get_platform_access_token_expires",
    "generate_raw_refresh_token",
    "hash_token",
]


class UserService:
    """小灵管理平台身份认证与账户生命周期服务（纯构造器依赖注入，仅支持密码与企业 Microsoft SSO）"""

    def __init__(
        self,
        repo: UserRepository,
        settings_repo: SettingsRepository,
        jwt_secret: str,
        http_client: Optional[httpx.AsyncClient] = None,
        email_code_store: Optional[EmailCodeStore] = None,
        enforcer: Optional[casbin.AsyncEnforcer] = None,
        settings: Any = None,
    ):
        self.repo = repo
        self.settings_repo = settings_repo
        self.jwt_secret = jwt_secret
        self.http_client = http_client
        self.email_code_store = (
            email_code_store if email_code_store is not None else EmailCodeStore()
        )
        self.enforcer = enforcer
        self.settings = settings
        self.email_service = EmailService(settings_repo, settings=settings)
        self._strategies = {
            "password": PasswordAuthStrategy(),
            "microsoft": MicrosoftAuthStrategy(
                settings_repo=settings_repo,
                http_client=http_client,
                settings=settings,
            ),
        }

    @staticmethod
    def _to_user_response(user: Dict[str, Any]) -> UserMeResponse:
        return UserMeResponse(
            id=user["id"],
            email=user["email"],
            status=user["status"],
            created_at=user["created_at"],
            last_login_at=user.get("last_login_at"),
        )

    async def _ensure_active_user(
        self,
        user: Dict[str, Any],
        action: str,
        provider: Optional[str],
        client_platform: Optional[str],
        client_ip: Optional[str],
        user_agent: Optional[str],
    ) -> None:
        if user.get("status") != "active":
            logger.warning(
                f"[UserAuth] 封禁账号尝试操作被拒: user_id={user['id']}, email={user.get('email')}, action={action}"
            )
            await self.repo.record_auth_log(
                action=action,
                status="FAILED",
                user_id=user["id"],
                email=user.get("email"),
                provider=provider,
                client_platform=client_platform,
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="该账户已被封禁，请联系管理员",
            )

    async def _assign_default_user_role(
        self,
        email_or_user_id: Optional[str] = None,
        user_id: Optional[str] = None,
        email: Optional[str] = None,
    ) -> None:
        if self.enforcer is None:
            return
        target_uid = user_id or (
            email_or_user_id if email_or_user_id and "@" not in str(email_or_user_id) else None
        )
        if not target_uid:
            logger.warning("[Casbin] _assign_default_user_role 缺少有效 user_id，跳过分配")
            return

        if self.settings_repo is None:
            raise RuntimeError("未注入 settings_repo，无法读取 sys_settings['auth.default_user_role']")
        setting_role = await self.settings_repo.get_setting("auth.default_user_role")
        if not setting_role or not isinstance(setting_role, str) or not setting_role.strip():
            raise RuntimeError("未在 sys_settings 表中配置新用户默认角色 (auth.default_user_role)")
        default_role = setting_role.strip()

        uid_str = str(target_uid)
        if not await self.enforcer.has_role_for_user(uid_str, default_role):
            await self.enforcer.add_role_for_user(uid_str, default_role)
            logger.info(f"[Casbin] 自动为用户 [{uid_str}] 分配默认角色: {default_role}")

    async def issue_token_pair(
        self,
        user_id: str,
        email: str,
        client_platform: Optional[str] = None,
        device_info: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> tuple[str, str, int]:
        expires_seconds = get_platform_access_token_expires(client_platform)
        access_token = create_access_token(
            user_id=user_id,
            email=email,
            secret_key=self.jwt_secret,
            expires_seconds=expires_seconds,
        )
        raw_refresh_token = generate_raw_refresh_token()
        rt_hash = hash_token(raw_refresh_token)
        expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=DEFAULT_REFRESH_TOKEN_EXPIRE_SECONDS
        )

        await self.repo.create_token_record(
            user_id=user_id,
            refresh_token_hash=rt_hash,
            expires_at=expires_at,
            client_platform=client_platform,
            device_info=device_info,
            ip_address=ip_address,
        )
        await self.repo.cleanup_user_expired_tokens(user_id)
        return access_token, raw_refresh_token, expires_seconds

    async def _finalize_login(
        self,
        user: Dict[str, Any],
        provider: str,
        client_platform: Optional[str],
        client_ip: Optional[str],
        user_agent: Optional[str],
    ) -> TokenResponse:
        access_token, refresh_token, expires_in = await self.issue_token_pair(
            user_id=user["id"],
            email=user["email"],
            client_platform=client_platform,
            device_info=user_agent[:128] if user_agent else None,
            ip_address=client_ip,
        )
        await self.repo.record_auth_log(
            action="LOGIN_SUCCESS",
            status="SUCCESS",
            user_id=user["id"],
            email=user["email"],
            provider=provider,
            client_platform=client_platform,
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=expires_in,
            user=self._to_user_response(user),
        )

    async def login(
        self,
        req: LoginRequest,
        client_platform: Optional[str] = None,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        platform = client_platform or "web"

        auth_cfg = getattr(self.settings, "auth", None)
        if req.provider == "password" and auth_cfg is not None and not auth_cfg.password_enabled:
            req_email = getattr(req, "email", None)
            logger.warning(
                f"[UserAuth] 账号密码登录已禁用，拒绝请求: email={req_email}, ip={client_ip}"
            )
            await self.repo.record_auth_log(
                action="LOGIN_FAILED",
                status="FAILED",
                email=str(req_email) if req_email else None,
                provider="password",
                client_platform=platform,
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前环境已禁用账号密码登录，请使用 Microsoft Entra ID 登录",
            )

        if req.provider == "microsoft" and auth_cfg is not None and not auth_cfg.microsoft_enabled:
            logger.warning(
                f"[UserAuth] Microsoft Entra ID 登录已禁用，拒绝请求: ip={client_ip}"
            )
            await self.repo.record_auth_log(
                action="LOGIN_FAILED",
                status="FAILED",
                provider="microsoft",
                client_platform=platform,
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前环境已禁用 Microsoft Entra ID 登录，请使用邮箱密码登录",
            )

        strategy = self._strategies.get(req.provider)
        if not strategy:
            req_email = getattr(req, "email", None)
            logger.warning(f"[UserAuth] 不支持的认证方式: provider={req.provider}, ip={client_ip}")
            await self.repo.record_auth_log(
                action="LOGIN_FAILED",
                status="FAILED",
                email=str(req_email) if req_email else None,
                provider=req.provider,
                client_platform=platform,
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"不支持的认证方式: {req.provider}",
            )

        auth_result = await strategy.authenticate(req)

        if req.provider == "password":
            clean_email = auth_result.identifier.strip().lower()
            plain_pwd = auth_result.extra_data.get("plain_password", "")

            user = await self.repo.get_user_by_email(clean_email)
            if (
                not user
                or not user.get("password_hash")
                or not await verify_password_async(plain_pwd, user["password_hash"])
            ):
                logger.warning(
                    f"[UserAuth] 密码登录失败（邮箱或密码错误）: email={auth_result.identifier}, ip={client_ip}"
                )
                await self.repo.record_auth_log(
                    action="LOGIN_FAILED",
                    status="FAILED",
                    user_id=user["id"] if user else None,
                    email=auth_result.identifier,
                    provider="password",
                    client_platform=platform,
                    ip_address=client_ip,
                    user_agent=user_agent,
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="邮箱或密码错误",
                )

            await self._ensure_active_user(
                user, "LOGIN_FAILED", "password", platform, client_ip, user_agent
            )
            await self.repo.update_last_login(user["id"])
            await self._assign_default_user_role(user_id=user["id"])
            return await self._finalize_login(
                user, "password", platform, client_ip, user_agent
            )

        # Microsoft Entra ID 企业 SSO 登录
        clean_email = auth_result.email.strip().lower()
        user = await self.repo.get_user_by_email(clean_email)
        is_first_ms_onboarding = False
        if not user:
            is_first_ms_onboarding = True
            user = await self.repo.create_user(email=clean_email)
            logger.info(f"[UserAuth] Microsoft Entra ID 首次自动开通企业员工账号: {clean_email}")
        elif not user.get("last_login_at"):
            is_first_ms_onboarding = True

        await self._ensure_active_user(
            user, "LOGIN_FAILED", "microsoft", platform, client_ip, user_agent
        )
        await self.repo.update_last_login(user["id"])

        if self.enforcer and is_first_ms_onboarding:
            try:
                uid_str = str(user["id"])
                has_any_existing = False
                get_roles_fn = getattr(self.enforcer, "get_roles_for_user", None)
                if callable(get_roles_fn):
                    roles_by_id = await get_roles_fn(uid_str)
                    if isinstance(roles_by_id, list) and roles_by_id:
                        has_any_existing = True

                if not has_any_existing:
                    if self.settings_repo is None:
                        raise RuntimeError("未注入 settings_repo，无法读取 sys_settings['auth.microsoft_default_role']")
                    setting_role = await self.settings_repo.get_setting("auth.microsoft_default_role")
                    if not setting_role or not isinstance(setting_role, str) or not setting_role.strip():
                        raise RuntimeError("未在 sys_settings 表中配置微软 SSO 默认角色 (auth.microsoft_default_role)")
                    ms_default_role = setting_role.strip()

                    if not await self.enforcer.has_role_for_user(uid_str, ms_default_role):
                        await self.enforcer.add_role_for_user(uid_str, ms_default_role)
                        logger.info(
                            f"[Casbin] 首次微软 SSO 登录授予企业成员 {ms_default_role} 角色: user_id={uid_str}"
                        )
            except Exception as enf_err:
                logger.warning(f"[Casbin] 授予微软用户初始权限警告: {enf_err}")

        return await self._finalize_login(
            user, "microsoft", platform, client_ip, user_agent
        )

    async def refresh(
        self,
        req: RefreshTokenRequest,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> RefreshTokenResponse:
        raw_token = req.refresh_token.strip()
        if not raw_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Refresh token 不能为空"
            )

        rt_hash = hash_token(raw_token)
        record = await self.repo.get_token_by_hash(rt_hash)
        if not record:
            logger.warning(f"[UserAuth] Refresh Token 不存在或无效: ip={client_ip}")
            await self.repo.record_auth_log(
                action="TOKEN_REFRESH_REJECTED",
                status="FAILED",
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh Token 无效或已过期，请重新登录",
            )

        if record.get("is_revoked"):
            logger.warning(
                f"[UserAuth] 尝试使用已撤销 Refresh Token: user_id={record.get('user_id')}, ip={client_ip}"
            )
            await self.repo.record_auth_log(
                action="TOKEN_REFRESH_REJECTED",
                status="FAILED",
                user_id=record.get("user_id"),
                client_platform=record.get("client_platform"),
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token 已被撤销或已在其他设备注销，请重新登录",
            )

        expires_at = record.get("expires_at")
        if expires_at:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > expires_at:
                logger.warning(
                    f"[UserAuth] Refresh Token 已过期: user_id={record.get('user_id')}, ip={client_ip}"
                )
                await self.repo.record_auth_log(
                    action="TOKEN_REFRESH_REJECTED",
                    status="FAILED",
                    user_id=record.get("user_id"),
                    client_platform=record.get("client_platform"),
                    ip_address=client_ip,
                    user_agent=user_agent,
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Refresh Token 已过期，请重新登录",
                )

        user = await self.repo.get_user_by_id(record["user_id"])
        if not user:
            logger.warning(f"[UserAuth] Refresh Token 关联用户不存在: user_id={record.get('user_id')}")
            await self.repo.record_auth_log(
                action="TOKEN_REFRESH_REJECTED",
                status="FAILED",
                user_id=record.get("user_id"),
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")

        await self._ensure_active_user(
            user,
            "TOKEN_REFRESH_REJECTED",
            None,
            record.get("client_platform"),
            client_ip,
            user_agent,
        )
        await self.repo.touch_token(record["id"])

        client_platform = record.get("client_platform")
        expires_seconds = get_platform_access_token_expires(client_platform)
        new_access_token = create_access_token(
            user_id=user["id"],
            email=user["email"],
            secret_key=self.jwt_secret,
            expires_seconds=expires_seconds,
        )

        await self.repo.record_auth_log(
            action="TOKEN_REFRESH",
            status="SUCCESS",
            user_id=user["id"],
            email=user["email"],
            client_platform=client_platform,
            ip_address=client_ip,
            user_agent=user_agent,
        )

        return RefreshTokenResponse(
            access_token=new_access_token,
            token_type="bearer",
            expires_in=expires_seconds,
        )

    async def logout(
        self,
        user_id: Optional[str] = None,
        email: Optional[str] = None,
        refresh_token: Optional[str] = None,
        client_platform: Optional[str] = None,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> None:
        revoked_count = 0
        authenticated_action = False

        if refresh_token and refresh_token.strip():
            rt_hash = hash_token(refresh_token.strip())
            record = await self.repo.get_token_by_hash(rt_hash)
            if record:
                token_owner_id = str(record.get("user_id") or "")
                if user_id and token_owner_id and str(user_id) != token_owner_id:
                    logger.warning(
                        f"[UserAuth] 拦截跨用户注销他人 Refresh Token 尝试: operator={user_id}, owner={token_owner_id}"
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="无权注销其他用户的登录凭证",
                    )
                user_id = user_id or token_owner_id or None
                client_platform = client_platform or record.get("client_platform")
                authenticated_action = True
                if await self.repo.revoke_token_by_hash(rt_hash):
                    revoked_count += 1
            elif user_id:
                authenticated_action = True
        elif user_id:
            authenticated_action = True
            revoked_count = await self.repo.revoke_all_user_tokens(user_id)

        if not authenticated_action:
            return

        if revoked_count:
            logger.info(f"[UserAuth] 用户退出登录并注销 {revoked_count} 条凭据: user_id={user_id}")

        await self.repo.record_auth_log(
            action="LOGOUT",
            status="SUCCESS",
            user_id=user_id,
            email=email,
            client_platform=client_platform,
            ip_address=client_ip,
            user_agent=user_agent,
        )
