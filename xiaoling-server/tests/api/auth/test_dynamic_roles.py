from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock
from src.features.user.service import UserService
from src.features.user.schemas import MicrosoftLoginRequest


@pytest.mark.asyncio
async def test_assign_default_user_role_from_settings():
    # 模拟 Casbin enforcer 与 settings_repo
    mock_enforcer = MagicMock()
    mock_enforcer.has_role_for_user = AsyncMock(return_value=False)
    mock_enforcer.add_role_for_user = AsyncMock(return_value=True)
    mock_enforcer.save_policy = AsyncMock()

    mock_settings_repo = MagicMock()
    # 模拟从 sys_settings 读取到自定义默认普通用户角色
    mock_settings_repo.get_setting = AsyncMock(return_value="custom_member")

    service = UserService(
        repo=MagicMock(),
        settings_repo=mock_settings_repo,
        jwt_secret="test_secret",
        enforcer=mock_enforcer,
    )

    await service._assign_default_user_role(email="test@user.com", user_id="uid-123")

    mock_settings_repo.get_setting.assert_called_with("auth.default_user_role")
    mock_enforcer.add_role_for_user.assert_called_once_with("uid-123", "custom_member")


@pytest.mark.asyncio
async def test_microsoft_login_role_from_settings():
    mock_enforcer = MagicMock()
    mock_enforcer.get_roles_for_user = AsyncMock(return_value=[])
    mock_enforcer.has_role_for_user = AsyncMock(return_value=False)
    mock_enforcer.add_role_for_user = AsyncMock(return_value=True)
    mock_enforcer.save_policy = AsyncMock()

    mock_settings_repo = MagicMock()
    # 模拟从 sys_settings 读取到自定义微软登录默认角色
    mock_settings_repo.get_setting = AsyncMock(return_value="custom_auditor")

    mock_repo = MagicMock()
    mock_user = {"id": "uid-ms-1", "email": "ms@corp.com", "status": "active", "last_login_at": None}
    mock_repo.get_user_by_email = AsyncMock(return_value=mock_user)
    mock_repo.update_last_login = AsyncMock()

    service = UserService(
        repo=mock_repo,
        settings_repo=mock_settings_repo,
        jwt_secret="test_secret",
        enforcer=mock_enforcer,
    )

    # 模拟微软策略成功返回认证用户
    mock_strategy = MagicMock()
    auth_result = MagicMock()
    auth_result.identifier = "ms-oid-123"
    auth_result.email = "ms@corp.com"
    mock_strategy.authenticate = AsyncMock(return_value=auth_result)
    service._strategies["microsoft"] = mock_strategy

    service._finalize_login = AsyncMock(return_value={"access_token": "token", "token_type": "bearer"})

    req = MicrosoftLoginRequest(
        provider="microsoft",
        credential="auth_code_123",
        redirect_uri="http://localhost:5174/auth/callback",
    )

    await service.login(req, client_platform="web", client_ip="127.0.0.1", user_agent="test-agent")

    mock_settings_repo.get_setting.assert_called_with("auth.microsoft_default_role")
    mock_enforcer.add_role_for_user.assert_called_once_with("uid-ms-1", "custom_auditor")

    # 二次登录回归 (NEW-03)：已被管理员降权为普通 ['user'] 的老员工再次微软登录时，严禁自动恢复为 admin！
    mock_enforcer.add_role_for_user.reset_mock()
    mock_enforcer.get_roles_for_user = AsyncMock(return_value=["user"])
    mock_repo.get_user_by_email = AsyncMock(
        return_value={
            "id": "uid-ms-1",
            "email": "ms@corp.com",
            "status": "active",
            "last_login_at": "2026-11-18T10:00:00Z",
        }
    )
    await service.login(req, client_platform="web", client_ip="127.0.0.1", user_agent="test-agent")
    assert mock_enforcer.add_role_for_user.called is False


@pytest.mark.asyncio
async def test_microsoft_strategy_blocks_multi_tenant_guest_and_evil_redirect():
    """安全回归 (NEW-03)：MicrosoftAuthStrategy 强拦截 common 多租户、非法 redirect_uri、外部 B2B Guest 与上游敏感报错回显"""
    import httpx
    from fastapi import HTTPException
    from features.user.strategies.microsoft import MicrosoftAuthStrategy

    valid_tenant = "11111111-2222-3333-4444-555555555555"

    # 1. 禁止将 tenant_id 配为 common / organizations / consumers
    bad_settings = MagicMock()
    bad_settings.get_setting = AsyncMock(
        side_effect=lambda k, default=None: {
            "azure.tenant_id": "common",
            "azure.client_id": "cid",
            "azure.client_secret": "csec",
        }.get(k, default)
    )
    strat_bad_tenant = MicrosoftAuthStrategy(settings_repo=bad_settings, http_client=MagicMock())
    with pytest.raises(HTTPException) as e_tenant:
        await strat_bad_tenant.authenticate(
            MicrosoftLoginRequest(provider="microsoft", credential="code1")
        )
    assert e_tenant.value.status_code == 503

    # 2. 禁止未白名单授权的第三方钓鱼 redirect_uri
    ok_settings = MagicMock()
    ok_settings.get_setting = AsyncMock(
        side_effect=lambda k, default=None: {
            "azure.tenant_id": valid_tenant,
            "azure.client_id": "cid",
            "azure.client_secret": "csec",
            "azure.redirect_uris": ["https://admin.example.com/auth/callback"],
        }.get(k, default)
    )
    mock_http = MagicMock(spec=httpx.AsyncClient)
    strat = MicrosoftAuthStrategy(settings_repo=ok_settings, http_client=mock_http)

    with pytest.raises(HTTPException) as e_uri:
        await strat.authenticate(
            MicrosoftLoginRequest(
                provider="microsoft",
                credential="code1",
                redirect_uri="https://evil.attacker.com/auth/callback",
            )
        )
    assert e_uri.value.status_code == 400

    # 3. 拦截外部 B2B Guest 账号 (userType == 'Guest' 或 #EXT# UPN)
    tok_resp = MagicMock(status_code=200)
    tok_resp.json.return_value = {"access_token": "ms_at_ok"}
    guest_graph_resp = MagicMock(status_code=200)
    guest_graph_resp.json.return_value = {
        "id": "oid-guest",
        "displayName": "External Partner",
        "mail": "partner@vendor.com",
        "userPrincipalName": "partner_vendor.com#EXT#@corp.onmicrosoft.com",
        "userType": "Guest",
    }
    mock_http.post = AsyncMock(return_value=tok_resp)
    mock_http.get = AsyncMock(return_value=guest_graph_resp)

    with pytest.raises(HTTPException) as e_guest:
        await strat.authenticate(
            MicrosoftLoginRequest(
                provider="microsoft",
                credential="code_guest",
                redirect_uri="http://localhost:5174/auth/callback",
            )
        )
    assert e_guest.value.status_code == 403

    # 4. 正式内部员工 (userType == 'Member') 正常通过，且不把 ms_access_token 塞入 extra_data
    member_graph_resp = MagicMock(status_code=200)
    member_graph_resp.json.return_value = {
        "id": "oid-member-1",
        "displayName": "Internal Staff",
        "mail": "staff@example.com",
        "userPrincipalName": "staff@example.com",
        "userType": "Member",
    }
    mock_http.get = AsyncMock(return_value=member_graph_resp)
    res_ok = await strat.authenticate(
        MicrosoftLoginRequest(
            provider="microsoft",
            credential="code_member",
            redirect_uri="https://admin.example.com/auth/callback",
        )
    )
    assert res_ok.email == "staff@example.com"
    assert "access_token" not in res_ok.extra_data

