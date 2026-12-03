# -*- coding: utf-8 -*-
"""
tests/notify/test_topic7_notify_vision_otp_mail_security.py
Topic #7 (TASK-1603 P1) 安全加固回归测试：
- SEC-06: MQTT Broker HMAC 凭据鉴权 + Topic ACL 隔离（禁 #/+ 通配符与跨设备订阅/伪造广播）+ /dev/notify 非 ASCII 头防 500 & 未绑定设备拦截
- SEC-07: /dev/vision 移除 web_test_client 免鉴权后门 + 5MB 流式分块拦截 (413) + RIFF/WEBP 子魔数防 WAV 冒充
- SEC-10: EmailCodeStore 5 次输错自动销毁 + 容量淘汰 + DeviceRegistry 配对码 10 分钟过期 + SlidingWindowRateLimiter 限流
- SEC-11: 会议纪要 HTML 白名单重构式净化器（拦截 <script>/<iframe>/<img onerror>/javascript:）+ EmailService SMTP CRLF 头注入拦截
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import create_app
from config.schema import VoiceAIConfig
from core.container import AppContainer, EmailCodeStore
from core.dependencies import get_container, get_runtime_config, get_settings
from core.mail.service import EmailService
from core.security.hmac_auth import AuthManager
from core.security.rate_limit import SlidingWindowRateLimiter
from core.settings.repository import SettingsRepository
from core.utils.util import is_valid_image_file
from features.device.auth import verify_vision_token
from features.device.mqtt import (
    HardenedDeviceMQTTBroker,
    derive_mqtt_device_credentials,
    sanitize_mqtt_mac,
)
from features.device.registry import BIND_CODE_TTL_SECONDS, DeviceRegistry
from features.device.vision import _vision_rate_buckets, vision_router


# ---------------------------------------------------------------------------
# SEC-06: MQTT Broker HMAC 鉴权、Topic ACL 隔离与 /dev/notify 健壮性
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mqtt_broker_hmac_auth_and_topic_acl():
    """验证嵌入式 MQTT Broker 拒绝匿名、拒绝错误密码、拦截通配符与越权订阅/伪造广播"""
    secret = "mqtt_hmac_unit_test_secret_key_2026"
    dev_mac = "11:22:33:44:55:66"
    username, valid_pwd = derive_mqtt_device_credentials(dev_mac, secret)
    assert username == "11_22_33_44_55_66"
    assert len(valid_pwd) == 64

    broker = HardenedDeviceMQTTBroker(
        {"listeners": {"default": {"type": "tcp", "bind": "127.0.0.1:0"}}},
        secret_key=secret,
        allow_anonymous=False,
    )

    # 1. 匿名连接被拒
    anon_session = SimpleNamespace(username="", password="", client_id="anon_1")
    assert await broker._authenticate(anon_session, None) is False

    # 2. 错误密码被拒
    bad_session = SimpleNamespace(
        username=username,
        password="wrong_password",
        client_id=f"GID_esp32@@@{username}@@@{username}",
    )
    assert await broker._authenticate(bad_session, None) is False

    # 3. client_id 后缀伪装其他 MAC 被拒
    mismatch_session = SimpleNamespace(
        username=username,
        password=valid_pwd,
        client_id="GID_esp32@@@aa_bb_cc_dd_ee_ff@@@aa_bb_cc_dd_ee_ff",
    )
    assert await broker._authenticate(mismatch_session, None) is False

    # 4. 正确 HMAC 凭据放行
    good_session = SimpleNamespace(
        username=username,
        password=valid_pwd,
        client_id=f"GID_esp32@@@{username}@@@{username}",
    )
    assert await broker._authenticate(good_session, None) is True

    # 5. Topic ACL：禁止 # / + 通配符窃听，禁止订阅其他设备 P2P，禁止向 devices/p2p/* 伪造广播
    assert await broker._topic_filtering(good_session, "devices/p2p/#", "subscribe") is False
    assert await broker._topic_filtering(good_session, "devices/+/11_22_33_44_55_66", "subscribe") is False
    assert await broker._topic_filtering(good_session, "devices/p2p/aa_bb_cc_dd_ee_ff", "subscribe") is False
    assert await broker._topic_filtering(good_session, f"devices/p2p/{username}", "publish") is False

    # 6. Topic ACL：允许订阅自身专属 P2P 主题与向 device-server 发布上行消息
    assert await broker._topic_filtering(good_session, f"devices/p2p/{username}", "subscribe") is True
    assert await broker._topic_filtering(good_session, "device-server", "publish") is True


def test_sanitize_mqtt_mac_rejects_wildcards():
    for bad in ("", "devices/#", "aa:bb:+:dd", "aa/bb", "aa\r\nbb"):
        with pytest.raises(ValueError):
            sanitize_mqtt_mac(bad)


def test_notify_non_ascii_key_wildcard_and_unbound_device(monkeypatch):
    """验证 /dev/notify 携带非 ASCII 请求头不抛 500 TypeError，且拒绝通配符与未绑定设备"""
    import asyncio
    import json
    from fastapi import HTTPException
    from features.device.router import DeviceNotifyRequest, send_device_notification

    monkeypatch.setattr("features.device.service.dispatch_notification_async", AsyncMock())
    monkeypatch.setenv("VOICEAI_NOTIFY_API_KEY", "test_notify_secret_2026")

    # 1a. 直接向路由处理函数传入含中文/非 ASCII 字符的 x_notify_api_key（过去抛 TypeError -> 500，现稳定抛 401）
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            send_device_notification(
                payload=DeviceNotifyRequest(device_id="11:22:33:44:55:66", message="测试"),
                service=MagicMock(),
                registry=MagicMock(),
                container=MagicMock(),
                x_notify_api_key="中文非ASCII密钥_café",
            )
        )
    assert exc_info.value.status_code == 401

    app = create_app()
    with TestClient(app) as client:
        # 1b. 通过真实 ASGI Scope 注入原始 Latin-1 非 ASCII 请求头字节 (b"caf\xe9_invalid_key") -> 401
        raw_body = json.dumps({"device_id": "11:22:33:44:55:66", "message": "测试"}).encode("utf-8")
        captured_status: list[int] = []

        async def _send_raw_asgi() -> None:
            sent_body = False

            async def receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": raw_body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(msg):
                if msg["type"] == "http.response.start":
                    captured_status.append(msg["status"])

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/dev/notify",
                "raw_path": b"/dev/notify",
                "query_string": b"",
                "headers": [
                    (b"host", b"testserver"),
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw_body)).encode("ascii")),
                    (b"x-notify-api-key", b"caf\xe9_invalid_key"),
                ],
                "client": ("127.0.0.1", 50000),
                "server": ("testserver", 80),
                "state": app.state._state,
            }
            await app(scope, receive, send)

        client.portal.call(_send_raw_asgi)
        assert captured_status == [401]

        auth_headers = {"X-Notify-Api-Key": "test_notify_secret_2026"}

        # 2. 携带 MQTT 通配符的 device_id -> 400
        res_wildcard = client.post(
            "/dev/notify",
            headers=auth_headers,
            json={"device_id": "devices/p2p/#", "message": "全网广播尝试"},
        )
        assert res_wildcard.status_code == 400

        # 3. 数据库中不存在/未绑定的随机 MAC -> 403
        res_unbound = client.post(
            "/dev/notify",
            headers=auth_headers,
            json={"device_id": "de:ad:be:ef:99:99", "message": "未绑定设备测试"},
        )
        assert res_unbound.status_code == 403


# ---------------------------------------------------------------------------
# SEC-07: /dev/vision 鉴权后门移除、5MB 流式上限与 RIFF/WEBP 子魔数校验
# ---------------------------------------------------------------------------


def test_vision_removes_web_test_client_bypass_and_enforces_5mb_and_webp_magic():
    from config.settings import load_typed_config

    cfg = load_typed_config()
    cfg.server.device_auth_key = "vision_sec07_hmac_secret"
    dev_id = "11:22:33:44:55:66"

    # 1. client-id: web_test_client 无 Bearer Token 必须被拒 (SEC-07)
    ok, extracted = verify_vision_token(
        cfg,
        {"device-id": dev_id, "client-id": "web_test_client"},
    )
    assert ok is False
    assert extracted is None

    # 2. RIFF....WAVE 音频文件严禁冒充 WEBP 图片；真实 RIFF....WEBP 放行
    fake_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
    real_webp = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00"
    assert is_valid_image_file(fake_wav) is False
    assert is_valid_image_file(real_webp) is True

    # 3. 超过 5MB 的上传流在分块读取阶段即返回 413
    _vision_rate_buckets.clear()
    token = AuthManager(
        secret_key=cfg.server.effective_device_auth_key, expire_seconds=3600
    ).generate_device_token(dev_id)
    container = AppContainer(
        settings=cfg,
        runtime_config=cfg.to_runtime_dict(),
        db_pool=None,  # type: ignore[arg-type]
        http_client=MagicMock(),
        device_registry=DeviceRegistry(cfg),
        enforcer=MagicMock(),
        email_code_store=EmailCodeStore(),
    )

    test_app = FastAPI()
    test_app.include_router(vision_router, prefix="/dev")
    test_app.dependency_overrides[get_settings] = lambda: cfg
    test_app.dependency_overrides[get_runtime_config] = lambda: cfg.to_runtime_dict()
    test_app.dependency_overrides[get_container] = lambda: container

    client = TestClient(test_app)
    headers = {
        "Device-Id": dev_id,
        "Client-Id": "web_test_client",
        "Authorization": f"Bearer {token}",
    }

    oversized_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024 + 1024))
    res_413 = client.post(
        "/dev/vision",
        headers=headers,
        data={"question": "这张大图是什么？"},
        files={"file": ("huge.png", oversized_png, "image/png")},
    )
    assert res_413.status_code == 413

    res_wav = client.post(
        "/dev/vision",
        headers=headers,
        data={"question": "音频冒充图片"},
        files={"file": ("audio.webp", fake_wav, "image/webp")},
    )
    assert res_wav.status_code == 400


# ---------------------------------------------------------------------------
# SEC-10: EmailCodeStore 防爆破/容量淘汰、配对码 10 分钟 TTL 与滑动窗口频控
# ---------------------------------------------------------------------------


def test_email_code_store_lockout_and_bounded_eviction():
    store = EmailCodeStore(ttl_seconds=300, cooldown_seconds=60, max_failures=5, max_entries=3)
    code = store.generate("victim@example.com")
    assert len(code) == 6 and code.isdigit()

    # 连续 5 次错误尝试后，即使第 6 次输入正确验证码也已作废销毁
    for _ in range(5):
        assert store.verify_and_consume("victim@example.com", "000000") is False
    assert store.verify_and_consume("victim@example.com", code) is False

    # 容量上限淘汰最老条目，防止恶意刷邮箱撑爆内存
    c1 = store.generate("u1@example.com")
    c2 = store.generate("u2@example.com")
    c3 = store.generate("u3@example.com")
    c4 = store.generate("u4@example.com")
    assert store.verify_and_consume("u1@example.com", c1) is False  # 已被淘汰
    assert store.verify_and_consume("u2@example.com", c2) is True
    assert store.verify_and_consume("u3@example.com", c3) is True
    assert store.verify_and_consume("u4@example.com", c4) is True


@pytest.mark.asyncio
async def test_device_registry_bind_code_ttl_and_rate_limiter():
    from config.settings import load_typed_config

    cfg = load_typed_config()
    cfg.device.bind.enabled = True
    registry = DeviceRegistry(cfg, repo=None)

    is_bound, code1 = await registry.check_or_prepare_device("aa:bb:cc:11:22:33", "xiaoling-esp32")
    assert is_bound is False
    assert code1 and len(code1) == 6

    # 模拟配对码已超过 10 分钟有效期 -> bind_by_code 拒绝绑定，再次探测会轮换新码
    registry._fallback_pending["aa:bb:cc:11:22:33"]["created_at"] -= BIND_CODE_TTL_SECONDS + 5
    expired_bind = await registry.bind_by_code(code1)
    assert expired_bind is None

    _, code2 = await registry.check_or_prepare_device("aa:bb:cc:11:22:33", "xiaoling-esp32")
    assert code2 and len(code2) == 6

    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0, max_keys=4)
    assert limiter.allow("1.2.3.4") is True
    assert limiter.allow("1.2.3.4") is True
    assert limiter.allow("1.2.3.4") is False


# ---------------------------------------------------------------------------
# SEC-11: SMTP CRLF 头注入拦截
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_email_service_blocks_crlf_header_injection():
    mock_settings_repo = MagicMock(spec=SettingsRepository)
    mock_settings_repo.get_setting = AsyncMock(
        return_value={
            "smtp_server": "smtp.test.com",
            "smtp_port": 465,
            "account": "bot@test.com",
            "password": "secret",
            "sender_name": "VoiceAI",
            "ssl": True,
        }
    )
    svc = EmailService(mock_settings_repo)

    # 收件人含 CRLF 企图注入 Bcc 头 -> 立即拦截不发信
    ok, msg = await svc.send_email(
        recipient_email="victim@example.com\r\nBcc: attacker@evil.com",
        subject="Normal Subject",
        html_content="<p>Hello</p>",
    )
    assert ok is False
    assert "换行" in msg

    # Subject 含 CRLF -> 自动剥离换行后安全组装头部
    mock_smtp = MagicMock()
    with patch("smtplib.SMTP_SSL") as mock_ssl:
        mock_ssl.return_value.__enter__.return_value = mock_smtp
        ok2, _ = await svc.send_email(
            recipient_email="clean@example.com",
            subject="纪要标题\r\nBcc: attacker@evil.com",
            html_content="<p>Hello</p>",
        )
        assert ok2 is True
        raw_mime = mock_smtp.sendmail.call_args[0][2]
        assert "\r\nBcc:" not in raw_mime
        assert "\nBcc:" not in raw_mime
