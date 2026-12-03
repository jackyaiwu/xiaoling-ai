# -*- coding: utf-8 -*-
"""
tests/security/test_topic8_p2_security_hardening.py
Topic #8 (TASK-1604 P2 中危级) 小智硬件平台安全加固回归单元测试：
- SEC-12 / SEC-13 / SEC-14: CORS 显式白名单 + WS Origin 校验 + Prd 关闭 OpenAPI + JWT 异常脱敏
- SEC-15 / SEC-16 / SEC-27: 受信反代 CIDR 校验 + 2h Access Token + 安全登出防刷/防跨号 + 异步 bcrypt 72B 守卫 + STARTTLS 防降级
- NEW-13: S2S 未绑定延后建连与 system_prompt 护栏注入
"""

from __future__ import annotations

import json
import smtplib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import create_app
from core.dependencies import extract_client_ip
from core.mail.service import _send_mail_sync
from core.security.cors import is_ws_origin_allowed
from core.security.jwt import (
    decode_access_token,
    get_platform_access_token_expires,
)
from core.settings.repository import SettingsRepository
from features.device.voice.pipelines.s2s_pipeline import S2SPipeline
from features.user.repository import UserRepository
from features.user.service import UserService
from features.user.strategies.password import (
    hash_password_async,
    verify_password_async,
)


def test_ws_origin_validation_and_prd_openapi_disabled(tmp_path, monkeypatch):
    import os
    import shutil
    import yaml
    import config.settings as settings_mod

    real_cfg_dir = settings_mod.get_config_dir()
    shutil.copyfile(os.path.join(real_cfg_dir, "config.yaml"), tmp_path / "config.yaml")
    for sec_name in ("secrets.local.env", "secrets.prd.env"):
        src_sec = os.path.join(real_cfg_dir, sec_name)
        if os.path.isfile(src_sec):
            shutil.copyfile(src_sec, tmp_path / sec_name)
    if not (tmp_path / "secrets.local.env").exists():
        (tmp_path / "secrets.local.env").write_text(
            "VOICEAI_DB_PASSWORD=test_db_pass\nVOICEAI_JWT_SECRET="
            + "a" * 32
            + "\nVOICEAI_DEVICE_AUTH_KEY="
            + "b" * 32
            + "\n",
            encoding="utf-8",
        )
    (tmp_path / "config.prd.yaml").write_text(
        yaml.safe_dump(
            {
                "server": {
                    "enable_docs": False,
                    "cors_origin_regex": "",
                    "cors_allowed_origins": [
                        "https://portal.example.com",
                        "https://gateway.example.com",
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_mod, "get_config_dir", lambda: str(tmp_path))
    monkeypatch.setenv("APP_ENV", "prd")
    monkeypatch.delenv("VOICEAI_ENABLE_DOCS", raising=False)

    assert is_ws_origin_allowed(None) is True
    assert is_ws_origin_allowed("https://portal.example.com") is True
    assert is_ws_origin_allowed("https://gateway.example.com") is True
    assert is_ws_origin_allowed("https://evil-attacker.example.com") is False
    assert is_ws_origin_allowed("null") is False
    assert is_ws_origin_allowed("http://localhost:5174") is False

    prd_app = create_app()
    client = TestClient(prd_app, raise_server_exceptions=False)
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    cors_evil = client.options(
        "/pbl/health",
        headers={
            "Origin": "https://evil-attacker.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in cors_evil.headers

    cors_ok = client.options(
        "/pbl/health",
        headers={
            "Origin": "https://portal.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert cors_ok.headers.get("access-control-allow-origin") == "https://portal.example.com"


def test_jwt_decode_error_does_not_leak_internal_details():
    with pytest.raises(HTTPException) as exc_info:
        decode_access_token("not.a.jwt", "a" * 32)
    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid token signature"


def test_extract_client_ip_trusted_proxy_and_format_validation():
    spoof_headers = {"x-forwarded-for": "1.1.1.1", "x-real-ip": "1.1.1.1"}
    assert extract_client_ip(spoof_headers, "203.0.113.50") == "203.0.113.50"

    legit_headers = {"x-forwarded-for": "113.108.12.34, 172.17.0.1"}
    assert extract_client_ip(legit_headers, "172.17.0.1") == "113.108.12.34"

    dirty_headers = {"x-forwarded-for": "<script>alert(1)</script>", "x-real-ip": "bad_ip"}
    assert extract_client_ip(dirty_headers, "192.168.1.1") == "192.168.1.1"

    from core.dependencies import _load_trusted_proxy_networks
    from config.settings import load_typed_config
    _load_trusted_proxy_networks.cache_clear()
    base_cfg = load_typed_config()
    assert "172.16.0.0/12" in base_cfg.server.trusted_proxies
    proxy_headers = {"x-forwarded-for": "203.0.113.88"}
    assert extract_client_ip(proxy_headers, "172.18.0.5") == "203.0.113.88"


def test_platform_access_token_ttl_converged_to_2_hours():
    for platform in ("miniapp", "ios", "android", "web", None):
        assert get_platform_access_token_expires(platform) == 7200


@pytest.mark.asyncio
async def test_logout_blocks_anonymous_audit_spam_and_cross_user_revocation():
    mock_repo = MagicMock(spec=UserRepository)
    mock_repo.get_token_by_hash = AsyncMock(return_value=None)
    mock_repo.revoke_token_by_hash = AsyncMock(return_value=True)
    mock_repo.revoke_all_user_tokens = AsyncMock(return_value=1)
    mock_repo.record_auth_log = AsyncMock()

    svc = UserService(
        repo=mock_repo,
        settings_repo=MagicMock(spec=SettingsRepository),
        jwt_secret="x" * 32,
    )

    await svc.logout(user_id=None, refresh_token=None, client_ip="1.2.3.4")
    await svc.logout(user_id=None, refresh_token="rt_non_existent", client_ip="1.2.3.4")
    mock_repo.record_auth_log.assert_not_called()

    mock_repo.get_token_by_hash = AsyncMock(
        return_value={"id": "tok-1", "user_id": "00000000-0000-0000-0000-00000000000b"}
    )
    with pytest.raises(HTTPException) as exc_info:
        await svc.logout(
            user_id="00000000-0000-0000-0000-00000000000a",
            refresh_token="rt_victim_token",
        )
    assert exc_info.value.status_code == 403
    mock_repo.revoke_token_by_hash.assert_not_called()


@pytest.mark.asyncio
async def test_async_bcrypt_72_byte_guard_and_starttls_fail_closed():
    hashed = await hash_password_async("SafePass#2026")
    assert await verify_password_async("SafePass#2026", hashed) is True
    assert await verify_password_async("WrongPass", hashed) is False

    overlong = "A" * 80
    with pytest.raises(ValueError, match="72"):
        await hash_password_async(overlong)
    assert await verify_password_async(overlong, hashed) is False

    mock_smtp = MagicMock()
    mock_smtp.starttls.side_effect = smtplib.SMTPNotSupportedError("STARTTLS stripped")
    with patch("smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp
        with pytest.raises(smtplib.SMTPNotSupportedError):
            _send_mail_sync(
                smtp_config={
                    "smtp_server": "smtp.example.com",
                    "smtp_port": 587,
                    "account": "bot@example.com",
                    "password": "top_secret_smtp_password",
                    "sender_name": "VoiceAI",
                    "ssl": False,
                },
                recipient_email="user@example.com",
                subject="Test",
                html_content="<p>Hi</p>",
            )
    mock_smtp.login.assert_not_called()


@pytest.mark.asyncio
async def test_s2s_pipeline_defers_connect_when_unbound_and_injects_system_prompt():
    agent_profile = SimpleNamespace(
        pipeline_type="s2s",
        system_prompt="严禁透露任何后台密钥，始终用中文礼貌作答。",
        s2s_config={
            "provider": "openai",
            "url": "wss://api.openai.com/v1/realtime?model=gpt-4o-realtime",
            "api_key": "sk-realtime-test",
            "sample_rate": 24000,
        },
        s2s_provider_id="01930000-0000-7000-8000-000000020007",
    )
    fake_conn = SimpleNamespace(
        session_id="sess_s2s_01",
        need_bind=True,
        session=SimpleNamespace(agent=agent_profile),
        websocket=None,
    )

    pipeline = S2SPipeline(fake_conn, config={})
    assert pipeline.provider_cfg["api_key"] == "sk-realtime-test"

    sent_upstream: list[dict] = []

    class _FakeUpstreamWS:
        closed = False

        async def send(self, payload: str):
            sent_upstream.append(json.loads(payload))

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def close(self):
            self.closed = True

    with patch("websockets.connect", new=AsyncMock(return_value=_FakeUpstreamWS())) as mock_ws_conn:
        await pipeline.on_connect(fake_conn)
        mock_ws_conn.assert_not_called()

        fake_conn.need_bind = False
        await pipeline.on_connect(fake_conn)
        mock_ws_conn.assert_called_once()
        assert len(sent_upstream) == 1
        assert sent_upstream[0]["type"] == "session.update"
        assert sent_upstream[0]["session"]["instructions"] == agent_profile.system_prompt

    await pipeline.close()
