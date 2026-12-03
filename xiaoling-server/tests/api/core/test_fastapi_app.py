import asyncio
import json
import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import config.settings as settings_mod
from config.schema import VoiceAIConfig
from config.settings import load_typed_config
from core.db.pool import close_db_pool, create_db_pool
from core.dependencies import get_device_registry
from core.security.dependencies import check_permissions
from core.security.jwt import AppUser
from core.settings.repository import SettingsRepository
from features.device.registry import DeviceRegistry
from app import create_app


def test_fastapi_http_and_device_bind_and_ws():
    """测试 FastAPI 应用的全套 HTTP 接口、6位绑定码闭环以及 WebSocket 握手协议（/dev/ota, /dev/vision, /dev/ws）"""
    device_mac = "AA:BB:CC:DD:EE:FF"
    ota_dev_mac = "AA:BB:CC:11:22:33"

    admin_uid = None

    async def _cleanup():
        nonlocal admin_uid
        cfg = load_typed_config()
        pool = await create_db_pool(cfg.database)
        try:
            async with pool.acquire() as db_conn:
                await db_conn.execute("DELETE FROM ai_chat_sessions WHERE device_id IN ($1, $2)", device_mac, ota_dev_mac)
                await db_conn.execute("DELETE FROM dev_devices WHERE device_id IN ($1, $2)", device_mac, ota_dev_mac)
                row = await db_conn.fetchrow("SELECT id FROM usr_users LIMIT 1")
                if row:
                    admin_uid = str(row["id"])
        finally:
            await close_db_pool(pool)

    try:
        asyncio.run(_cleanup())
    except Exception:
        pass

    app = create_app(enable_admin=True)

    with TestClient(app) as client:
        registry = app.state.container.device_registry
        registry.require_bind = True

        async def _get_valid_client_id(pool):
            async with pool.acquire() as db_conn:
                row = await db_conn.fetchrow(
                    "SELECT item_code FROM sys_dictionaries WHERE dict_type = 'device_client_id' AND is_active = TRUE ORDER BY item_code ASC LIMIT 1"
                )
                return row["item_code"] if row else "xiaoling-esp32"

        valid_client_id = client.portal.call(_get_valid_client_id, app.state.container.db_pool)

        # 1. 测试公共探活接口 /pbl/health
        res_health = client.get("/pbl/health")
        assert res_health.status_code == 200
        assert res_health.text == "OK"

        # 2. 测试 /dev/ota 标准端点 (GET 与 POST) 及 /dev/ota/activate 激活轮询探测
        res_ota_get = client.get("/dev/ota")
        assert res_ota_get.status_code == 200
        assert "OTA接口运行正常" in res_ota_get.text

        # 2.1 非法/未登记的 client_id 应被直接拦截并返回 403 Forbidden
        res_unauthorized = client.post(
            "/dev/ota",
            headers={"Device-Id": ota_dev_mac, "Client-Id": "unauthorized-client"},
            json={"application": {"version": "1.0.0"}, "board": {"type": "esp32-s3"}},
        )
        assert res_unauthorized.status_code == 403

        # 2.2 白名单登记的 client_id 正常放行并生成 6 位配对验证码
        res_ota_post = client.post(
            "/dev/ota",
            headers={"Device-Id": ota_dev_mac, "Client-Id": valid_client_id},
            json={"application": {"version": "1.0.0"}, "board": {"type": "esp32-s3"}},
        )
        assert res_ota_post.status_code == 200
        ota_json = res_ota_post.json()
        assert "websocket" in ota_json
        assert ota_json["websocket"]["url"].startswith(("ws://", "wss://"))
        assert "activation" in ota_json
        assert len(ota_json["activation"]["code"]) == 6

        # 未绑定时轮询 /dev/ota/activate 应返回 202
        res_act_pending = client.post(
            "/dev/ota/activate",
            headers={"Device-Id": ota_dev_mac, "Client-Id": valid_client_id},
        )
        assert res_act_pending.status_code == 202

        # 3. 测试 /dev/vision GET
        res_vision_get = client.get("/dev/vision")
        assert res_vision_get.status_code == 200
        assert "Vision" in res_vision_get.text

        # 4. 测试 WebSocket 未携带 device-id 时的友好提示
        with client.websocket_connect("/dev/ws") as ws_no_dev:
            msg = ws_no_dev.receive_text()
            assert "device-id" in msg

        # 5. 验证 /adm/* 未携带鉴权凭据时被 Casbin RBAC 拦截 (401)，通过 DI 授权后可管理设备绑定
        res_unauth = client.get("/adm/devices")
        assert res_unauth.status_code == 401

        app.dependency_overrides[check_permissions] = lambda: AppUser(
            id=admin_uid,
            email="admin@voiceai.com",
            status="active",
        )

        # 6. 测试未绑定设备连接 WebSocket（全环境强制 HMAC 鉴权） -> 分配 6 位绑定码 -> 调用 REST API 绑定并实时解锁 -> 发送 hello 握手
        with client.websocket_connect(
            f"/dev/ws?device-id={device_mac}&client-id={valid_client_id}"
        ) as ws_unauth:
            assert ws_unauth.receive_text() == "认证失败"

        res_dev_ota = client.post(
            "/dev/ota",
            headers={"Device-Id": device_mac, "Client-Id": valid_client_id},
            json={"application": {"version": "1.0.0"}, "board": {"type": "esp32-s3"}},
        )
        assert res_dev_ota.status_code == 200
        dev_ws_token = res_dev_ota.json()["websocket"]["token"]
        assert dev_ws_token

        with client.websocket_connect(
            f"/dev/ws?device-id={device_mac}&client-id={valid_client_id}",
            headers={"Authorization": f"Bearer {dev_ws_token}"},
        ) as ws:
            # 轮询等待后台异步注册协程将待绑定设备写入数据库
            devs_json = {}
            for _ in range(20):
                res_devs = client.get("/adm/devices?scope=pending&page=1&size=50")
                assert res_devs.status_code == 200
                body = res_devs.json()
                assert body["success"] is True
                assert body["code"] == "OK"
                devs_json = body["data"]
                matching = [d for d in devs_json.get("items", []) if d["device_id"] == device_mac]
                if matching and matching[0].get("is_online") is True:
                    break
                time.sleep(0.1)

            matching = [d for d in devs_json.get("items", []) if d["device_id"] == device_mac]
            assert len(matching) == 1
            pending = matching[0]
            bind_code = pending["bind_code"]
            assert len(bind_code) == 6 and bind_code.isdigit()
            assert pending["is_online"] is True

            ws.send_text(
                json.dumps(
                    {
                        "type": "hello",
                        "version": 1,
                        "transport": "websocket",
                        "audio_params": {
                            "format": "opus",
                            "sample_rate": 16000,
                            "channels": 1,
                            "frame_duration": 60,
                        },
                    }
                )
            )
            hello_reply = json.loads(ws.receive_text())
            assert hello_reply["type"] == "hello"
            assert "session_id" in hello_reply

            res_agents = client.get("/adm/ai/agents?page=1&size=10")
            assert res_agents.status_code == 200
            target_agent_id = res_agents.json()["data"]["items"][0]["id"]

            res_bind = client.post(
                "/adm/devices/bind",
                json={"bind_code": bind_code, "name": "客厅音箱", "agent_id": target_agent_id},
            )
            assert res_bind.status_code == 200
            bind_data = res_bind.json()

            # 绑定成功后，轮询 /dev/ota/activate 应返回 200；若伪造非法 Client-Id 则拒绝返回 202
            res_act_spoof = client.post(
                "/dev/ota/activate",
                headers={"Device-Id": device_mac, "Client-Id": "unauthorized-client"},
            )
            assert res_act_spoof.status_code == 202

            res_act_bound = client.post(
                "/dev/ota/activate",
                headers={"Device-Id": device_mac, "Client-Id": valid_client_id},
            )
            assert res_act_bound.status_code == 200
            assert res_act_bound.json()["is_bound"] is True
            assert bind_data["success"] is True
            assert bind_data["code"] == "OK"
            assert bind_data["data"]["device"]["device_id"] == device_mac

            ws.send_text(json.dumps({"type": "abort"}))

    async def _cleanup():
        cfg = load_typed_config()
        pool = await create_db_pool(cfg.database)
        try:
            async with pool.acquire() as db_conn:
                await db_conn.execute("DELETE FROM ai_chat_sessions WHERE device_id = $1", device_mac)
                await db_conn.execute("DELETE FROM dev_devices WHERE device_id = $1", device_mac)
        finally:
            await close_db_pool(pool)

    try:
        asyncio.run(_cleanup())
    except Exception:
        pass


def test_dependency_overrides_cleanly_replace_device_registry():
    """验证 FastAPI 原生 dependency_overrides 可在不启动 lifespan 的情况下无侵入替换组件"""
    app = create_app(enable_admin=True)
    cfg = load_typed_config()
    cfg.device.bind.enabled = True
    fake_registry = DeviceRegistry(cfg)
    asyncio.run(fake_registry.check_or_prepare_device("DE:AD:BE:EF:00:01", client_ip="10.0.0.1"))

    app.dependency_overrides[check_permissions] = lambda: AppUser(
        id="00000000-0000-0000-0000-000000000001",
        email="admin@voiceai.com",
        status="active",
    )
    app.dependency_overrides[get_device_registry] = lambda: fake_registry
    client = TestClient(app)

    res = client.get("/adm/devices?scope=pending&page=1&size=20")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["code"] == "OK"
    payload = body["data"]
    assert payload["total"] == 1
    assert len(payload["items"]) == 1
    assert payload["items"][0]["device_id"] == "DE:AD:BE:EF:00:01"


def test_startup_fails_when_websocket_url_missing(monkeypatch):
    """验证未配置 endpoints.websocket_url 时，系统拒绝启动并抛出明确错误信息"""
    orig_load = settings_mod.load_typed_config

    def fake_load_typed_config(config_path=None):
        cfg = orig_load(config_path)
        cfg.endpoints.websocket_url = ""
        return cfg

    monkeypatch.setattr("core.lifespan.load_typed_config", fake_load_typed_config)
    app = create_app(enable_admin=True)
    with pytest.raises(RuntimeError, match="websocket_url"):
        with TestClient(app):
            pass


def test_startup_fails_when_mqtt_enabled_but_endpoint_missing(monkeypatch):
    """验证启用 MQTT 但未配置 mqtt.external_endpoint 时，拒绝启动并 Fail-Fast 报错"""
    orig_load = settings_mod.load_typed_config

    def fake_load_typed_config(config_path=None):
        cfg = orig_load(config_path)
        cfg.mqtt.enabled = True
        cfg.mqtt.external_endpoint = ""
        return cfg

    monkeypatch.setattr("core.lifespan.load_typed_config", fake_load_typed_config)
    app = create_app(enable_admin=True)
    with pytest.raises(RuntimeError, match="external_endpoint"):
        with TestClient(app):
            pass
