from __future__ import annotations

"""
features/user/strategies/microsoft.py
Microsoft Entra ID (原 Azure Active Directory) OAuth 2.0 / OIDC 企业单点登录策略
"""

import os
import re
from typing import List, Optional, Set
from urllib.parse import urlparse
import httpx
from fastapi import HTTPException, status

from config.logger import get_logger
from core.settings.repository import SettingsRepository
from features.user.schemas import MicrosoftLoginRequest
from features.user.strategies.base import AuthResult, BaseAuthStrategy

logger = get_logger(__name__)

DEFAULT_REDIRECT_URI = "http://localhost:8019/auth/callback"
_TENANT_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_FORBIDDEN_MULTI_TENANTS = frozenset({"common", "organizations", "consumers"})
_BUILTIN_ALLOWED_REDIRECT_URIS: Set[str] = {
    "http://localhost:5173/auth/callback",
    "http://127.0.0.1:5173/auth/callback",
    "http://localhost:5174/auth/callback",
    "http://127.0.0.1:5174/auth/callback",
    "http://localhost:8019/auth/callback",
    "http://127.0.0.1:8019/auth/callback",
}


def _validate_single_tenant_id(tenant_id: str) -> str:
    clean = (tenant_id or "").strip()
    if clean.lower() in _FORBIDDEN_MULTI_TENANTS or not _TENANT_UUID_RE.match(clean):
        logger.error(f"[MicrosoftAuth] 拒绝非单租户 UUID 的 azure.tenant_id 配置: {clean}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="服务端 Microsoft Entra ID 租户配置不合规（必须指定企业专属单租户 UUID）",
        )
    return clean


def _validate_redirect_uri(uri: str, extra_allowed: Set[str]) -> str:
    clean = (uri or "").strip()
    parsed = urlparse(clean)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path != "/auth/callback"
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="非法的 Microsoft SSO 回调地址 (redirect_uri)",
        )

    if clean in _BUILTIN_ALLOWED_REDIRECT_URIS or clean in extra_allowed:
        return clean

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="未授权的 Microsoft SSO 回调地址 (redirect_uri 不在服务端白名单中)",
    )


class MicrosoftAuthStrategy(BaseAuthStrategy):
    """Microsoft Entra ID 企业 SSO 认证策略实现"""

    def __init__(
        self,
        settings_repo: Optional[SettingsRepository] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        settings: Any = None,
    ):
        self.settings_repo = settings_repo
        self.http_client = http_client
        self.settings = settings

    async def _get_config(self) -> dict:
        azure_cfg = getattr(self.settings, "azure_auth", None)
        if azure_cfg is not None:
            tenant_id = str(azure_cfg.tenant_id or "").strip()
            client_id = str(azure_cfg.client_id or "").strip()
            client_secret = (
                os.getenv("VOICEAI_AZURE_CLIENT_SECRET")
                or os.getenv("AZURE_CLIENT_SECRET")
                or ""
            ).strip()
            redirect_uri = (
                os.getenv("VOICEAI_AZURE_REDIRECT_URI")
                or os.getenv("AZURE_REDIRECT_URI")
                or DEFAULT_REDIRECT_URI
            ).strip()
            extra_uris: Set[str] = set(azure_cfg.redirect_uris or [])
            if redirect_uri:
                extra_uris.add(redirect_uri)
            if not tenant_id or not client_id or not client_secret:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="服务端尚未配置 Microsoft Entra ID SSO 凭证 (azure_auth.tenant_id / azure_auth.client_id / VOICEAI_AZURE_CLIENT_SECRET)",
                )
            validated_tenant = _validate_single_tenant_id(tenant_id)
            return {
                "tenant_id": validated_tenant,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "allowed_redirect_uris": extra_uris,
            }

        # 兼容未注入强类型 settings 的历史/单测模式
        tenant_id = (os.getenv("VOICEAI_AZURE_TENANT_ID") or os.getenv("AZURE_TENANT_ID") or "").strip()
        client_id = (os.getenv("VOICEAI_AZURE_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID") or "").strip()
        client_secret = (os.getenv("VOICEAI_AZURE_CLIENT_SECRET") or os.getenv("AZURE_CLIENT_SECRET") or "").strip()
        redirect_uri = (os.getenv("VOICEAI_AZURE_REDIRECT_URI") or os.getenv("AZURE_REDIRECT_URI") or DEFAULT_REDIRECT_URI).strip()
        extra_uris: Set[str] = {redirect_uri} if redirect_uri else set()
        raw_env_uris = os.getenv("VOICEAI_AZURE_REDIRECT_URIS") or os.getenv("AZURE_REDIRECT_URIS") or ""
        if raw_env_uris:
            for item in raw_env_uris.split(","):
                if item.strip():
                    extra_uris.add(item.strip())

        if self.settings_repo:
            try:
                db_tenant = await self.settings_repo.get_setting("azure.tenant_id")
                if db_tenant:
                    tenant_id = str(db_tenant).strip()
                db_client = await self.settings_repo.get_setting("azure.client_id")
                if db_client:
                    client_id = str(db_client).strip()
                db_secret = await self.settings_repo.get_setting("azure.client_secret")
                if db_secret:
                    client_secret = str(db_secret).strip()
                db_uris = await self.settings_repo.get_setting("azure.redirect_uris")
                if isinstance(db_uris, list):
                    for u in db_uris:
                        if isinstance(u, str) and u.strip():
                            extra_uris.add(u.strip())
                elif isinstance(db_uris, str) and db_uris.strip():
                    for u in db_uris.split(","):
                        if u.strip():
                            extra_uris.add(u.strip())
            except Exception as e:
                logger.warning(f"[MicrosoftAuth] 读取动态配置异常: {e}")

        if not tenant_id or not client_id or not client_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="服务端尚未配置 Microsoft Entra ID SSO 凭证 (azure.tenant_id / azure.client_id / azure.client_secret)",
            )

        validated_tenant = _validate_single_tenant_id(tenant_id)
        return {
            "tenant_id": validated_tenant,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "allowed_redirect_uris": extra_uris,
        }

    async def authenticate(self, request: MicrosoftLoginRequest) -> AuthResult:
        auth_code = request.credential
        if not auth_code or not auth_code.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="缺少 Microsoft 授权码 (credential)",
            )

        cfg = await self._get_config()
        tenant_id = cfg["tenant_id"]
        client_id = cfg["client_id"]
        client_secret = cfg["client_secret"]
        raw_redirect_uri = request.redirect_uri or cfg["redirect_uri"]
        redirect_uri = _validate_redirect_uri(raw_redirect_uri, cfg["allowed_redirect_uris"])

        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        token_payload = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": auth_code.strip(),
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "scope": "openid profile email User.Read",
        }
        if getattr(request, "code_verifier", None) and request.code_verifier.strip():
            token_payload["code_verifier"] = request.code_verifier.strip()

        client = self.http_client or httpx.AsyncClient(timeout=15.0)
        try:
            token_resp = await client.post(token_url, data=token_payload)
            if token_resp.status_code != 200:
                logger.error(
                    f"[MicrosoftAuth] 微软令牌置换失败: status={token_resp.status_code}, body={token_resp.text}"
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Microsoft Entra ID 授权码无效或已过期，请重新发起登录",
                )

            token_data = token_resp.json()
            ms_access_token = token_data.get("access_token")
            if not ms_access_token:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="未能从 Microsoft 响应中获取有效访问凭证",
                )

            # 调用 Microsoft Graph 拉取用户资料并强制校验 userType == 'Member'（拦截外部 B2B Guest NEW-03）
            graph_resp = await client.get(
                "https://graph.microsoft.com/v1.0/me?$select=id,displayName,mail,userPrincipalName,userType",
                headers={"Authorization": f"Bearer {ms_access_token}"},
            )
            if graph_resp.status_code != 200:
                logger.error(
                    f"[MicrosoftAuth] Graph 资料拉取失败: status={graph_resp.status_code}, body={graph_resp.text}"
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="无法通过 Microsoft Graph 验证企业成员身份",
                )

            user_data = graph_resp.json()
            ms_oid = user_data.get("id")
            user_type = str(user_data.get("userType") or "").strip()
            upn = str(user_data.get("userPrincipalName") or "").strip()
            if user_type != "Member" or "#ext#" in upn.lower():
                logger.warning(
                    f"[MicrosoftAuth] 拦截非本企业正式成员 (Guest/External) 登录管理后台: "
                    f"upn={upn}, userType={user_type}, oid={ms_oid}"
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="仅限企业内部正式成员 (Member) 登录，外部访客账号 (Guest) 无权访问",
                )

            email = (user_data.get("mail") or upn or "").strip().lower()
            if not email:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Microsoft 账号未提供有效的企业邮箱 (mail/userPrincipalName)",
                )

            logger.info(
                f"[MicrosoftAuth] 微软企业成员认证成功: email={email}, oid={ms_oid}, name={user_data.get('displayName')}"
            )

            return AuthResult(
                identifier=ms_oid or email,
                email=email,
                extra_data={
                    "display_name": user_data.get("displayName", ""),
                    "user_principal_name": upn,
                    "microsoft_id": ms_oid,
                },
            )
        finally:
            if not self.http_client:
                await client.aclose()
