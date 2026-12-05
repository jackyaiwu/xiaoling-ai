from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from config.schema import AuthConfig, AzureAuthConfig, VoiceAIConfig
from features.user.router import get_auth_config
from features.user.schemas import MicrosoftLoginRequest, PasswordLoginRequest
from features.user.service import UserService


class TestAuthConfigSchema:
    def test_default_both_enabled(self):
        cfg = VoiceAIConfig()
        assert cfg.auth.password_enabled is True
        assert cfg.auth.microsoft_enabled is True

    def test_both_disabled_raises_validation_error(self):
        with pytest.raises(ValidationError, match="不能同时为 false"):
            AuthConfig(password_enabled=False, microsoft_enabled=False)

    def test_sso_only_requires_azure_credentials(self):
        with pytest.raises(ValidationError, match="未配置 azure_auth.tenant_id"):
            VoiceAIConfig(
                auth=AuthConfig(password_enabled=False, microsoft_enabled=True),
                azure_auth=AzureAuthConfig(tenant_id="", client_id=""),
            )

    def test_sso_only_with_valid_azure_credentials_passes(self):
        cfg = VoiceAIConfig(
            auth=AuthConfig(password_enabled=False, microsoft_enabled=True),
            azure_auth=AzureAuthConfig(
                tenant_id="11111111-2222-3333-4444-555555555555",
                client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            ),
        )
        assert cfg.auth.password_enabled is False
        assert cfg.auth.microsoft_enabled is True


class TestAuthConfigEndpointAndLoginGuard:
    @pytest.mark.asyncio
    async def test_get_auth_config_returns_sso_only(self):
        settings = VoiceAIConfig(
            auth=AuthConfig(password_enabled=False, microsoft_enabled=True),
            azure_auth=AzureAuthConfig(
                tenant_id="11111111-2222-3333-4444-555555555555",
                client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            ),
        )
        res = await get_auth_config(settings=settings)
        assert res.success is True
        assert res.code == "OK"
        assert res.data is not None
        assert res.data.password_enabled is False
        assert res.data.microsoft_enabled is True
        assert res.data.azure_tenant_id == "11111111-2222-3333-4444-555555555555"
        assert res.data.azure_client_id == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    @pytest.mark.asyncio
    async def test_get_auth_config_hides_azure_ids_when_microsoft_disabled(self):
        settings = VoiceAIConfig(
            auth=AuthConfig(password_enabled=True, microsoft_enabled=False),
            azure_auth=AzureAuthConfig(
                tenant_id="11111111-2222-3333-4444-555555555555",
                client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            ),
        )
        res = await get_auth_config(settings=settings)
        assert res.data is not None
        assert res.data.password_enabled is True
        assert res.data.microsoft_enabled is False
        assert res.data.azure_tenant_id == ""
        assert res.data.azure_client_id == ""

    @pytest.mark.asyncio
    async def test_login_blocks_password_when_disabled(self):
        repo = SimpleNamespace(record_auth_log=AsyncMock())
        settings = VoiceAIConfig(
            auth=AuthConfig(password_enabled=False, microsoft_enabled=True),
            azure_auth=AzureAuthConfig(
                tenant_id="11111111-2222-3333-4444-555555555555",
                client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            ),
        )
        svc = UserService(
            repo=repo,
            settings_repo=SimpleNamespace(),
            jwt_secret="unit-test-secret-key-at-least-32-chars",
            settings=settings,
        )
        req = PasswordLoginRequest(email="admin@example.com", password="Password123")
        with pytest.raises(HTTPException) as exc_info:
            await svc.login(req, client_ip="127.0.0.1")
        assert exc_info.value.status_code == 403
        assert "已禁用账号密码登录" in exc_info.value.detail
        repo.record_auth_log.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_login_blocks_microsoft_when_disabled(self):
        repo = SimpleNamespace(record_auth_log=AsyncMock())
        settings = VoiceAIConfig(
            auth=AuthConfig(password_enabled=True, microsoft_enabled=False),
        )
        svc = UserService(
            repo=repo,
            settings_repo=SimpleNamespace(),
            jwt_secret="unit-test-secret-key-at-least-32-chars",
            settings=settings,
        )
        req = MicrosoftLoginRequest(credential="mock-oauth-code")
        with pytest.raises(HTTPException) as exc_info:
            await svc.login(req, client_ip="127.0.0.1")
        assert exc_info.value.status_code == 403
        assert "已禁用 Microsoft Entra ID 登录" in exc_info.value.detail
        repo.record_auth_log.assert_awaited_once()
