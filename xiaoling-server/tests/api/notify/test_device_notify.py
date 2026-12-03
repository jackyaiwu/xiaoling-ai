import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from config.schema import VoiceAIConfig
from core.settings.repository import SettingsRepository
from features.device.handlers.notify_handle import dispatch_notification_async
from features.device.mqtt import publish_mqtt_notification
from features.device.repository import NotificationRepository
from app import create_app

TEST_MINIMAL_CONFIG = {
    "storage": {"root_dir": "/tmp/test_voiceai_storage"},
    "database": {
        "host": "localhost",
        "port": 5432,
        "user": "voiceai",
        "password": "test_voiceai_password_2026",
        "database": "voiceai",
    },
    "server": {
        "jwt_secret": "test_jwt_secret_32bytes_minimum_length_ok",
        "device_auth_key": "test_device_auth_key_secret_length_ok",
    },
}


def test_notify_device_validation_and_immediate_response(monkeypatch):
    """测试设备通知 API 参数校验、X-Notify-Api-Key 鉴权与即刻返回 pending 状态"""
    # 屏蔽后台真实 TTS/MQTT 异步任务副作用，专注验证 HTTP API 契约与 DB 记录创建
    monkeypatch.setattr(
        "features.device.service.dispatch_notification_async",
        AsyncMock(),
    )

    app = create_app()
    with TestClient(app) as client:
        # 1. 未配置 notify.api_key 且无环境变量时 -> 503 阻断
        monkeypatch.delenv("VOICEAI_NOTIFY_API_KEY", raising=False)
        res_unconfigured = client.post(
            "/dev/notify",
            json={"device_id": "11:22:33:44:55:66", "message": "测试"},
        )
        assert res_unconfigured.status_code == 503

        # 2. 配置环境变量密钥后：缺失或错误 X-Notify-Api-Key -> 401 阻断
        monkeypatch.setenv("VOICEAI_NOTIFY_API_KEY", "test_notify_secret_2026")
        res_no_key = client.post(
            "/dev/notify",
            json={"device_id": "11:22:33:44:55:66", "message": "测试"},
        )
        assert res_no_key.status_code == 401

        res_wrong_key = client.post(
            "/dev/notify",
            headers={"X-Notify-Api-Key": "wrong_key"},
            json={"device_id": "11:22:33:44:55:66", "message": "测试"},
        )
        assert res_wrong_key.status_code == 401

        # 3. Pydantic 请求体校验
        auth_headers = {"X-Notify-Api-Key": "test_notify_secret_2026"}
        res_missing = client.post(
            "/dev/notify", headers=auth_headers, json={"device_id": "XX:XX:XX"}
        )
        assert res_missing.status_code == 422

        res_no_dev = client.post(
            "/dev/notify", headers=auth_headers, json={"message": "hello"}
        )
        assert res_no_dev.status_code == 422

        res_empty = client.post(
            "/dev/notify",
            headers=auth_headers,
            json={"device_id": "11:22:33:44:55:66", "message": "   "},
        )
        assert res_empty.status_code == 400

        # 4. 正确密钥与参数 -> 200 返回强类型 DeviceNotifyResponse（测试后立即物理清理，防污染本地库）
        created_notif_id = None
        try:
            res_ok = client.post(
                "/dev/notify",
                headers=auth_headers,
                json={
                    "device_id": "11:22:33:44:55:66",
                    "message": "门铃响了，有人按门铃",
                    "category": "alarm",
                },
            )
            assert res_ok.status_code == 200
            data = res_ok.json()
            assert data["success"] is True
            assert data["data"]["device_id"] == "11:22:33:44:55:66"
            assert data["data"]["category"] == "alarm"
            assert data["data"]["status"] == "pending"
            created_notif_id = data["data"]["notification_id"]
            assert isinstance(created_notif_id, str)
        finally:
            if created_notif_id and getattr(app.state, "container", None) and app.state.container.db_pool:
                import uuid as _uuid

                async def _cleanup_notif(pool, nid: str):
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "DELETE FROM dev_notifications WHERE id = $1",
                            _uuid.UUID(nid),
                        )

                client.portal.call(_cleanup_notif, app.state.container.db_pool, created_notif_id)


@pytest.mark.asyncio
async def test_publish_mqtt_notification():
    """测试 MQTT 异步通知报文结构与内部广播"""
    mock_broker = MagicMock()
    mock_broker.internal_message_broadcast = AsyncMock()

    device_id = "AA:BB:CC:DD:EE:01"
    audio_url = "https://media.example.com/notify_1001.opus"
    message = "门铃响了，有人在门外"

    ok = await publish_mqtt_notification(
        broker=mock_broker,
        device_id=device_id,
        audio_url=audio_url,
        message=message,
    )
    assert ok is True

    mock_broker.internal_message_broadcast.assert_called_once()
    call_args = mock_broker.internal_message_broadcast.call_args
    topic = call_args[0][0]
    payload_bytes = call_args[0][1]
    qos = call_args[1].get("qos", call_args[0][2] if len(call_args[0]) > 2 else 1)

    assert topic == "devices/p2p/AA_BB_CC_DD_EE_01"
    assert qos == 1

    payload = json.loads(payload_bytes.decode("utf-8"))
    assert payload["type"] == "notify"
    assert payload["audio_url"] == audio_url
    assert payload["subtitles"][0]["text"] == message


@pytest.mark.asyncio
async def test_dispatch_notification_async_flow(tmp_path):
    """测试后台异步调度全流程 (构造器注入依赖，不耦合 FastAPI app 对象)"""
    settings = VoiceAIConfig.model_validate(
        {
            **TEST_MINIMAL_CONFIG,
            "storage": {
                "root_dir": str(tmp_path),
                "notify": {"dir": "notify"},
            }
        }
    )

    mock_broker = MagicMock()
    mock_broker.internal_message_broadcast = AsyncMock()

    mock_tts = MagicMock()
    mock_tts.text_to_speak = AsyncMock()

    mock_settings_repo = MagicMock(spec=SettingsRepository)
    mock_settings_repo.get_setting = AsyncMock(return_value="https://media.example.com")

    mock_notif_repo = MagicMock(spec=NotificationRepository)
    mock_notif_repo.mark_sent = AsyncMock(return_value=True)
    mock_notif_repo.mark_failed = AsyncMock()

    with patch(
        "features.device.handlers.notify_handle.synthesize_notification_opus",
        new_callable=AsyncMock,
    ) as mock_synth:
        mock_synth.return_value = True

        notif_id = "01935d8a-0000-7000-8000-000000001001"
        await dispatch_notification_async(
            settings=settings,
            settings_repo=mock_settings_repo,
            notif_repo=mock_notif_repo,
            tts_engine=mock_tts,
            mqtt_broker=mock_broker,
            notification_id=notif_id,
            device_id="AA:BB:CC:DD:EE:01",
            message="系统更新已就绪",
            category="system",
        )

        mock_settings_repo.get_setting.assert_called_with("notify.domain")
        mock_synth.assert_called_once()
        call_path = mock_synth.call_args[0][2]
        assert f"notify_{notif_id}.opus" in call_path

        mock_broker.internal_message_broadcast.assert_called_once()
        mock_notif_repo.mark_sent.assert_called_once_with(notif_id, f"notify_{notif_id}.opus")


@pytest.mark.asyncio
async def test_dispatch_notification_async_missing_domain_fail_fast():
    """测试 notify.domain 缺失时，立即更新 DB 为 failed 并抛出 RuntimeError"""
    settings = VoiceAIConfig.model_validate(TEST_MINIMAL_CONFIG)
    settings.endpoints.notify_base_url = ""
    mock_settings_repo = MagicMock(spec=SettingsRepository)
    mock_settings_repo.get_setting = AsyncMock(return_value=None)

    mock_notif_repo = MagicMock(spec=NotificationRepository)
    mock_notif_repo.mark_failed = AsyncMock()
    notif_id = "01935d8a-0000-7000-8000-000000001002"

    with pytest.raises(RuntimeError, match="未配置主动通知对外音频域名"):
        await dispatch_notification_async(
            settings=settings,
            settings_repo=mock_settings_repo,
            notif_repo=mock_notif_repo,
            tts_engine=None,
            mqtt_broker=None,
            notification_id=notif_id,
            device_id="11:22:33:44:55:66",
            message="测试未配置域名",
        )

    mock_notif_repo.mark_failed.assert_called_once_with(notif_id)


def test_vision_explicit_form_fields_and_ota_extra_ignore():
    """验证 POST /dev/vision 显式要求 question + file 表单字段（拒绝旧字段名 image），且 OtaCheckRequest 忽略多余固件字段"""
    from fastapi import FastAPI
    from core.container import AppContainer, EmailCodeStore
    from core.dependencies import get_container, get_runtime_config, get_settings
    from core.security.hmac_auth import AuthManager
    from features.device.registry import DeviceRegistry
    from features.device.router import OtaCheckRequest
    from features.device.vision import vision_router

    # 1. OtaCheckRequest 对 ESP32 扩展诊断字段静默忽略
    ota_req = OtaCheckRequest.model_validate(
        {
            "application": {
                "name": "voiceai-esp32",
                "version": "1.2.3",
                "elf_sha256": "deadbeef",
            },
            "board": {"type": "ESP32-S3-BOX-3", "rssi": -45, "ssid": "office"},
            "flash_size": 16777216,
            "partition_table": [{"label": "app0"}],
        }
    )
    assert ota_req.application.version == "1.2.3"
    assert ota_req.board.type == "ESP32-S3-BOX-3"
    assert not hasattr(ota_req, "flash_size")

    # 2. POST /dev/vision 显式字段名绑定
    cfg = VoiceAIConfig.model_validate(TEST_MINIMAL_CONFIG)
    cfg.server.device_auth_key = "vision_test_hmac_secret"
    cfg.server.auth_key = "vision_test_hmac_secret"
    dev_id = "11:22:33:44:55:66"
    token = AuthManager(
        secret_key=cfg.server.effective_device_auth_key, expire_seconds=3600
    ).generate_device_token(dev_id)
    rt_dict = cfg.to_runtime_dict()
    rt_dict["vlm"] = {
        "model_type": "vlm",
        "is_local": False,
        "api_protocol": "OpenAI",
        "model_name": "gpt-5.6-luna",
        "api_url": "https://example.openai.azure.com/openai/v1",
        "api_key": "sk-test",
    }
    container = AppContainer(
        settings=cfg,
        runtime_config=rt_dict,
        db_pool=None,  # type: ignore[arg-type]
        http_client=MagicMock(),
        device_registry=DeviceRegistry(cfg),
        enforcer=MagicMock(),
        email_code_store=EmailCodeStore(),
    )

    test_app = FastAPI()
    test_app.include_router(vision_router, prefix="/dev")
    test_app.dependency_overrides[get_settings] = lambda: cfg
    test_app.dependency_overrides[get_runtime_config] = lambda: rt_dict
    test_app.dependency_overrides[get_container] = lambda: container

    # Minimal valid 1x1 PNG
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    headers = {
        "Device-Id": dev_id,
        "Client-Id": "esp32-s3-box-3",
        "Authorization": f"Bearer {token}",
    }

    with patch("features.device.vision.create_vlm_provider") as mock_create_vlm:
        mock_vlm = MagicMock()
        mock_vlm.analyze_image = AsyncMock(return_value="这是一张测试图片")
        mock_vlm.close = AsyncMock()
        mock_create_vlm.return_value = mock_vlm

        client = TestClient(test_app)

        # 误传旧字段名 image -> 400 缺少图片文件 (file)
        r_wrong_key = client.post(
            "/dev/vision",
            headers=headers,
            data={"question": "这是什么？"},
            files={"image": ("photo.png", png_1x1, "image/png")},
        )
        assert r_wrong_key.status_code == 400
        assert "file" in r_wrong_key.json()["message"]

        # 传标准字段名 question + file -> 200
        r_ok = client.post(
            "/dev/vision",
            headers=headers,
            data={"question": "这是什么？"},
            files={"file": ("camera.png", png_1x1, "image/png")},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["success"] is True
        assert r_ok.json()["response"] == "这是一张测试图片"


@pytest.mark.asyncio
async def test_publish_mqtt_requires_connected_subscriber_and_resend_only_failed(monkeypatch):
    """验证：1) 真实 amqtt 订阅表无在线会话时返回 False；2) 仅 failed 状态允许 resend"""
    from features.device.service import DeviceService

    # 1. 模拟带真实 _subscriptions 字典的 Broker：离线会话 -> False；connected 会话 -> True
    offline_session = MagicMock()
    offline_session.transitions.state = "disconnected"
    broker = MagicMock()
    broker._subscriptions = {"devices/p2p/11_22_33_44_55_66": [(offline_session, 1)]}
    broker.internal_message_broadcast = AsyncMock()

    ok_offline = await publish_mqtt_notification(
        broker=broker,
        device_id="11:22:33:44:55:66",
        audio_url="http://localhost:8010/pbl/notify/a.opus",
        message="离线测试",
    )
    assert ok_offline is False
    broker.internal_message_broadcast.assert_not_called()

    online_session = MagicMock()
    online_session.transitions.state = "connected"
    broker._subscriptions["devices/p2p/11_22_33_44_55_66"] = [(online_session, 1)]
    ok_online = await publish_mqtt_notification(
        broker=broker,
        device_id="11:22:33:44:55:66",
        audio_url="http://localhost:8010/pbl/notify/a.opus",
        message="在线测试",
    )
    assert ok_online is True
    broker.internal_message_broadcast.assert_awaited_once()

    # 2. resend_notification 仅允许 failed 状态重发
    monkeypatch.setattr("features.device.service.dispatch_notification_async", AsyncMock())
    cfg = VoiceAIConfig.model_validate(TEST_MINIMAL_CONFIG)
    mock_notif_repo = MagicMock()
    mock_notif_repo.reset_status = AsyncMock(return_value=True)
    svc = DeviceService(
        settings=cfg,
        settings_repo=MagicMock(),
        notif_repo=mock_notif_repo,
    )

    for non_failed in ("pending", "sent"):
        mock_notif_repo.get_notification = AsyncMock(
            return_value={
                "id": "01935d8a-0000-7000-8000-000000009001",
                "device_id": "11:22:33:44:55:66",
                "category": "general",
                "message": "测试",
                "status": non_failed,
            }
        )
        with pytest.raises(ValueError, match="仅发送失败的通知支持重新发送"):
            await svc.resend_notification("01935d8a-0000-7000-8000-000000009001")

    mock_notif_repo.get_notification = AsyncMock(
        return_value={
            "id": "01935d8a-0000-7000-8000-000000009002",
            "device_id": "11:22:33:44:55:66",
            "category": "alarm",
            "message": "失败重发测试",
            "status": "failed",
        }
    )
    res = await svc.resend_notification("01935d8a-0000-7000-8000-000000009002")
    assert res is not None
    assert res["status"] == "pending"
