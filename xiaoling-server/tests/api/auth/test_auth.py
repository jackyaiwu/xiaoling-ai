# -*- coding: utf-8 -*-
"""
tests/api/auth/test_auth.py
小智硬件管理平台身份认证与用户中心单元测试集合（仅密码与 Microsoft SSO，纯构造器依赖注入 + FastAPI DI）
"""

import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

from core.container import AppContainer, EmailCodeStore
from core.lifespan import _resolve_and_bootstrap_security_secrets
from core.security.dependencies import get_current_user
from core.security.hmac_auth import AuthManager
from core.security.jwt import create_access_token, decode_access_token
from core.settings.repository import SettingsRepository
from features.device.auth import verify_ws_auth
from features.device.registry import DeviceRegistry
from features.user.dependencies import get_user_repo, get_user_service
from features.user.repository import UserRepository
from features.user.router import public_router as auth_router, router as user_router
from features.user.schemas import PasswordLoginRequest, RefreshTokenRequest
from features.user.service import UserService
from features.user.strategies.password import hash_password, verify_password

TEST_SECRET = "test_voiceai_jwt_secret_2026_strong_32bytes"


def _make_user_service(
    repo: UserRepository | None = None,
    settings_repo: SettingsRepository | None = None,
    enforcer: MagicMock | None = None,
    http_client: httpx.AsyncClient | None = None,
    settings: Any = None,
) -> tuple[UserService, MagicMock, MagicMock]:
    mock_repo = repo or MagicMock(spec=UserRepository)
    for m in (
        "record_auth_log",
        "create_token_record",
        "cleanup_user_expired_tokens",
        "update_last_login",
        "touch_token",
    ):
        if not isinstance(getattr(mock_repo, m, None), AsyncMock):
            setattr(mock_repo, m, AsyncMock())

    if settings_repo is None:
        mock_settings_repo = MagicMock(spec=SettingsRepository)

        async def _default_get_setting(key: str, default=None, active_only: bool = True):
            defaults = {
                "auth.default_user_role": "user",
                "auth.microsoft_default_role": "admin",
            }
            return defaults.get(key, default)

        mock_settings_repo.get_setting = AsyncMock(side_effect=_default_get_setting)
    else:
        mock_settings_repo = settings_repo

    svc = UserService(
        repo=mock_repo,
        settings_repo=mock_settings_repo,
        jwt_secret=TEST_SECRET,
        http_client=http_client,
        enforcer=enforcer,
        settings=settings,
    )
    return svc, mock_repo, mock_settings_repo


def test_bcrypt_hash_and_verify():
    raw_pwd = "MySecretPass_2026!"
    hashed = hash_password(raw_pwd)
    assert hashed.startswith("$2b$") or hashed.startswith("$2a$")
    assert verify_password(raw_pwd, hashed) is True
    assert verify_password("WrongPassword", hashed) is False
    assert verify_password("", hashed) is False


def test_jwt_token_creation_and_decoding():
    uid = "0194e432-1a2b-7c8d-9e0f-123456789abc"
    email = "test@company.com"

    token = create_access_token(
        user_id=uid, email=email, secret_key=TEST_SECRET, expires_seconds=3600
    )
    assert isinstance(token, str) and len(token) > 20

    payload = decode_access_token(token, secret_key=TEST_SECRET)
    assert payload["sub"] == uid
    assert payload["email"] == email
    assert payload["token_type"] == "app_user"
    assert payload["exp"] > time.time()


def test_jwt_expired_token():
    uid = "0194e432-1a2b-7c8d-9e0f-123456789abc"
    email = "expired@company.com"

    token = create_access_token(
        user_id=uid, email=email, secret_key=TEST_SECRET, expires_seconds=-10
    )
    with pytest.raises(HTTPException) as exc_info:
        decode_access_token(token, secret_key=TEST_SECRET)
    assert exc_info.value.status_code == 401
    assert "expired" in str(exc_info.value.detail).lower()


def test_jwt_invalid_signature():
    tampered_token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjMifQ.InvalidSignatureString"
    with pytest.raises(HTTPException) as exc_info:
        decode_access_token(tampered_token, secret_key=TEST_SECRET)
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_user_service_password_login_success():
    service, mock_repo, _ = _make_user_service()
    pwd = "ValidPassword123"
    hashed = hash_password(pwd)
    mock_user = {
        "id": "e3b8a1c2-3d4e-4f5a-8b9c-0d1e2f3a4b5c",
        "email": "user@company.com",
        "password_hash": hashed,
        "status": "active",
        "created_at": "2026-11-09T20:00:00Z",
        "last_login_at": None,
    }
    mock_repo.get_user_by_email = AsyncMock(return_value=mock_user)

    req = PasswordLoginRequest(provider="password", email="user@company.com", password=pwd)
    res = await service.login(req)

    assert res.access_token is not None
    assert res.user.id == mock_user["id"]
    mock_repo.update_last_login.assert_called_once_with(mock_user["id"])


@pytest.mark.asyncio
async def test_user_service_password_login_wrong_password():
    service, mock_repo, _ = _make_user_service()
    mock_repo.get_user_by_email = AsyncMock(
        return_value={
            "id": "123",
            "email": "user@company.com",
            "password_hash": hash_password("CorrectPass"),
            "status": "active",
        }
    )

    req = PasswordLoginRequest(provider="password", email="user@company.com", password="WrongPassword")
    with pytest.raises(HTTPException) as exc_info:
        await service.login(req)
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_disabled_account():
    from config.settings import load_typed_config

    uid = "0194e432-1a2b-7c8d-9e0f-123456789abc"
    settings = load_typed_config()
    settings.server.jwt_secret = TEST_SECRET
    settings.server.auth_key = TEST_SECRET
    token = create_access_token(
        user_id=uid, email="disabled@company.com", secret_key=TEST_SECRET
    )

    mock_conn = AsyncMock()
    mock_conn.fetchrow.return_value = {
        "id": uid,
        "email": "disabled@company.com",
        "status": "disabled",
        "created_at": "2026-11-09T20:00:00Z",
        "last_login_at": None,
    }

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    with pytest.raises(HTTPException) as exc_info:
        await get_current_user(settings=settings, conn=mock_conn, credentials=creds)
    assert exc_info.value.status_code == 403
    assert "disabled" in exc_info.value.detail.lower()


def test_api_login_and_me_and_removed_c_end_routes():
    from core.exceptions import register_exception_handlers
    from config.settings import load_typed_config

    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(auth_router)
    test_app.include_router(user_router)

    settings = load_typed_config()
    settings.server.jwt_secret = TEST_SECRET
    settings.server.auth_key = TEST_SECRET

    mock_enforcer = MagicMock()
    mock_enforcer.enforce.return_value = True
    mock_enforcer.has_role_for_user = AsyncMock(return_value=True)

    uid = "0194e432-1a2b-7c8d-9e0f-123456789abc"
    user_record = {
        "id": uid,
        "email": "api_test@company.com",
        "password_hash": hash_password("Password123"),
        "status": "active",
        "created_at": "2026-11-09T20:00:00Z",
        "last_login_at": "2026-11-09T20:00:00Z",
    }

    service, mock_repo, _ = _make_user_service(enforcer=mock_enforcer)

    mock_db_conn = AsyncMock()
    mock_db_conn.fetchrow.return_value = user_record
    mock_db_pool = MagicMock()
    mock_db_pool.acquire.return_value.__aenter__.return_value = mock_db_conn

    test_app.state.container = AppContainer(
        settings=settings,
        runtime_config=settings.to_runtime_dict(),
        db_pool=mock_db_pool,
        http_client=MagicMock(spec=httpx.AsyncClient),
        device_registry=DeviceRegistry(settings),
        enforcer=mock_enforcer,
        email_code_store=EmailCodeStore(),
    )
    test_app.dependency_overrides[get_user_repo] = lambda: mock_repo
    test_app.dependency_overrides[get_user_service] = lambda: service

    client = TestClient(test_app)

    # C 端公开注册、发验证码、自助改邮箱接口已彻底移除
    assert client.post("/pbl/auth/register", json={}).status_code == 404
    assert client.post("/pbl/auth/send-email-code", json={}).status_code == 404
    assert client.put("/usr/email", json={}).status_code == 404

    mock_repo.get_user_by_email = AsyncMock(return_value=user_record)
    res = client.post(
        "/pbl/auth/login",
        json={"provider": "password", "email": "api_test@company.com", "password": "Password123"},
    )
    assert res.status_code == 200
    token = res.json()["data"]["access_token"]

    res = client.get("/usr/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["data"]["id"] == uid
    assert res.json()["data"]["email"] == "api_test@company.com"

    res_no_auth = client.get("/usr/me")
    assert res_no_auth.status_code == 401


@pytest.mark.asyncio
async def test_user_service_refresh_and_logout():
    service, mock_repo, _ = _make_user_service()
    raw_rt = "rt_sample_refresh_token_12345"
    mock_repo.get_token_by_hash = AsyncMock(
        return_value={
            "id": "11111111-2222-3333-4444-555555555555",
            "user_id": "0194e432-1a2b-7c8d-9e0f-123456789abc",
            "is_revoked": False,
            "expires_at": None,
            "client_platform": "web",
        }
    )
    mock_repo.get_user_by_id = AsyncMock(
        return_value={
            "id": "0194e432-1a2b-7c8d-9e0f-123456789abc",
            "email": "user@company.com",
            "status": "active",
        }
    )

    res = await service.refresh(RefreshTokenRequest(refresh_token=raw_rt))
    assert res.access_token is not None

    mock_repo.revoke_token_by_hash = AsyncMock(return_value=True)
    await service.logout(refresh_token=raw_rt)
    mock_repo.revoke_token_by_hash.assert_called_once()


def test_email_code_store_rate_limit_and_one_time_verify():
    """验证 EmailCodeStore 基础验证码存取与防重放能力（预留供 V1.6.5 管理端重置密码使用）"""
    store = EmailCodeStore()
    test_email = "code_test@example.com"
    store.save(test_email, "654321")
    assert store.can_send(test_email) is False
    assert store.verify_and_consume(test_email, "000000") is False
    assert store.verify_and_consume(test_email, "654321") is True
    assert store.verify_and_consume(test_email, "654321") is False


def test_login_discriminated_union_rejects_removed_c_end_providers():
    """验证小智硬件后端仅开放 password 与 microsoft，拒绝 wechat/apple/google 等 C 端登录请求"""
    from core.exceptions import register_exception_handlers

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(auth_router)

    service, mock_repo, _ = _make_user_service()
    user_record = {
        "id": "0194e432-1a2b-7c8d-9e0f-123456789abc",
        "email": "union@company.com",
        "password_hash": hash_password("Password123"),
        "status": "active",
        "created_at": "2026-11-16T10:00:00Z",
        "last_login_at": None,
    }
    mock_repo.get_user_by_email = AsyncMock(return_value=user_record)
    app.dependency_overrides[get_user_repo] = lambda: mock_repo
    app.dependency_overrides[get_user_service] = lambda: service

    client = TestClient(app)

    for removed_provider in ("wechat", "apple", "google"):
        r_removed = client.post(
            "/pbl/auth/login",
            json={"provider": removed_provider, "credential": "some_token"},
        )
        assert r_removed.status_code == 422

    r_ok = client.post(
        "/pbl/auth/login",
        headers={"X-Client-Platform": "web"},
        json={"provider": "password", "email": "union@company.com", "password": "Password123"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["data"]["expires_in"] == 7200


@pytest.mark.asyncio
async def test_sec03_secret_splitting_and_bootstrap_isolation(monkeypatch):
    from config.settings import load_typed_config

    settings = load_typed_config()
    runtime_config = settings.to_runtime_dict()
    monkeypatch.delenv("VOICEAI_JWT_SECRET", raising=False)
    monkeypatch.delenv("VOICEAI_DEVICE_AUTH_KEY", raising=False)

    with pytest.raises(RuntimeError, match="未检测到用户端 JWT 签名密钥"):
        await _resolve_and_bootstrap_security_secrets(
            settings=settings,
            runtime_config=runtime_config,
            dynamic_settings={},
        )

    dynamic_settings = {
        "security.jwt_secret": "a" * 64,
        "security.device_auth_key": "b" * 64,
    }
    await _resolve_and_bootstrap_security_secrets(
        settings=settings,
        runtime_config=runtime_config,
        dynamic_settings=dynamic_settings,
    )

    assert settings.server.jwt_secret != settings.server.device_auth_key
    forged_user_jwt = create_access_token(
        user_id="attacker-id",
        email="admin@voiceai.com",
        secret_key=settings.server.device_auth_key,
    )
    with pytest.raises(HTTPException) as exc_jwt:
        decode_access_token(forged_user_jwt, secret_key=settings.server.effective_jwt_secret)
    assert exc_jwt.value.status_code == 401

    settings.device.auth.enabled = True
    forged_dev_token = AuthManager(secret_key=settings.server.jwt_secret).generate_token(
        "client-1", "AA:BB:CC:DD:EE:FF"
    )
    ok, _ = verify_ws_auth(
        settings,
        {
            "authorization": f"Bearer {forged_dev_token}",
            "client-id": "client-1",
            "device-id": "AA:BB:CC:DD:EE:FF",
        },
    )
    assert ok is False
