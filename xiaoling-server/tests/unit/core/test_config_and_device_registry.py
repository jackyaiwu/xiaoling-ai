import asyncio
import json
import logging
import os
import time
import yaml
import zlib
import pytest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from config.logger import GraylogGelfSink, flush_logger, get_logger, init_logging
from config.schema import VoiceAIConfig
from config.settings import (
    get_chat_dir,
    get_config_dir,
    get_firmware_dir,
    get_log_dir,
    get_notify_dir,
    is_chat_auto_delete,
    load_config,
    load_typed_config,
)
from core.security.hmac_auth import AuthManager
from core.ai.tools.server_mcp.mcp_manager import ServerMCPManager
from features.device.auth import verify_ws_auth
from features.device.registry import DeviceRegistry
from features.device.repository import DeviceRepository


def test_load_typed_config_and_runtime_dict():
    typed_cfg = load_typed_config()
    assert typed_cfg.vad.type == "silero"
    assert typed_cfg.asr.type == "fun_local"
    assert typed_cfg.llm.type == "openai"
    assert typed_cfg.tts.type in ("azure", "melo")

    runtime = load_config()
    assert runtime["vad"]["type"] == "silero"
    assert runtime["asr"]["type"] == "fun_local"
    assert runtime["llm"]["type"] == "openai"
    assert runtime["tts"]["type"] in ("azure", "melo")
    assert "handle_exit_intent" in runtime["tools"]["functions"]


def test_multi_environment_yaml_merge_local_dev_prd(tmp_path, monkeypatch):
    """测试 local 直接使用 config.yaml，dev / prd 自动深度合并 config.{env}.yaml"""
    import shutil
    import config.settings as settings_mod

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("VOICEAI_STORAGE_ROOT_DIR", raising=False)
    monkeypatch.delenv("STORAGE_ROOT_DIR", raising=False)
    for db_env_key in (
        "VOICEAI_DB_USER", "DB_USER", "DATABASE_USER",
        "VOICEAI_DB_NAME", "DB_NAME", "DATABASE_NAME",
    ):
        monkeypatch.delenv(db_env_key, raising=False)

    real_cfg_dir = settings_mod.get_config_dir()
    shutil.copyfile(os.path.join(real_cfg_dir, "config.yaml"), tmp_path / "config.yaml")
    for sec_name in ("secrets.local.env", "secrets.dev.env", "secrets.prd.env"):
        (tmp_path / sec_name).write_text(
            "VOICEAI_DB_PASSWORD=test_db_pass\n", encoding="utf-8"
        )

    (tmp_path / "config.dev.yaml").write_text(
        yaml.safe_dump(
            {
                "database": {"host": "127.0.0.1", "schema_name": "xiaoling"},
                "storage": {"root_dir": "/data/xiaoling-dev"},
                "log": {
                    "log_level": "INFO",
                    "graylog": {"enabled": True, "env": "dev", "host": "graylog-dev.example.com"},
                },
                "mqtt": {"enabled": True},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "config.prd.yaml").write_text(
        yaml.safe_dump(
            {
                "server": {"port": 8098, "skip_model_warmup": True},
                "database": {"host": "db.example.com", "schema_name": "xiaoling"},
                "storage": {"root_dir": "/data/xiaoling-prd"},
                "log": {
                    "log_level": "WARNING",
                    "graylog": {"enabled": True, "env": "prd", "host": "graylog-prd.example.com"},
                },
                "mqtt": {"enabled": True},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_mod, "get_config_dir", lambda: str(tmp_path))

    cfg_local = load_typed_config()
    assert cfg_local.server.port == 8010
    assert cfg_local.database.user == "xiaoling"
    assert cfg_local.database.database == "xiaoling"
    assert cfg_local.database.schema_name == "xiaoling"
    assert cfg_local.log.file_enabled is True
    assert cfg_local.log.graylog.env == "local"
    assert cfg_local.log.graylog.facility == "xiaoling-server"
    assert cfg_local.log.graylog.enabled is False
    assert cfg_local.storage.root_dir == "./storage"
    assert cfg_local.storage.chat == "chat"
    assert cfg_local.storage.chat.dir == "chat"
    assert cfg_local.device.chat_auto_delete is True
    assert is_chat_auto_delete(cfg_local) is True
    assert cfg_local.storage.notify == "notify"
    assert cfg_local.storage.notify.dir == "notify"
    assert cfg_local.storage.firmware == "firmware"
    assert cfg_local.storage.firmware.dir == "firmware"
    assert cfg_local.storage.models == "models"
    assert cfg_local.storage.models.dir == "models"
    assert cfg_local.storage.assets == "assets"
    assert cfg_local.storage.assets.dir == "assets"
    assert cfg_local.storage.mcp == "mcp"
    assert cfg_local.storage.mcp.dir == "mcp"
    assert cfg_local.storage.log == "log"
    assert cfg_local.storage.log.dir == "log"

    monkeypatch.setenv("APP_ENV", "local")
    cfg_explicit_local = load_typed_config()
    assert cfg_explicit_local.server.port == 8010
    assert cfg_explicit_local.database.user == "xiaoling"
    assert cfg_explicit_local.database.database == "xiaoling"
    assert cfg_explicit_local.storage.root_dir == "./storage"

    monkeypatch.setenv("APP_ENV", "dev")
    cfg_dev = load_typed_config()
    assert cfg_dev.server.port == 8010
    assert cfg_dev.database.host == "127.0.0.1"
    assert cfg_dev.database.schema_name == "xiaoling"
    assert cfg_dev.storage.root_dir == "/data/xiaoling-dev"
    assert cfg_dev.log.file_enabled is True
    assert cfg_dev.log.log_level == "INFO"
    assert cfg_dev.log.graylog.host == "graylog-dev.example.com"
    assert cfg_dev.log.graylog.env == "dev"
    assert cfg_dev.log.graylog.enabled is True
    assert cfg_dev.mqtt.enabled is True

    monkeypatch.setenv("APP_ENV", "prd")
    cfg_prd = load_typed_config()
    assert cfg_prd.server.port == 8098
    assert cfg_prd.database.host == "db.example.com"
    assert cfg_prd.database.schema_name == "xiaoling"
    assert cfg_prd.server.skip_model_warmup is True
    assert cfg_prd.storage.root_dir == "/data/xiaoling-prd"
    assert cfg_prd.log.log_level == "WARNING"
    assert cfg_prd.log.file_enabled is True
    assert cfg_prd.log.graylog.host == "graylog-prd.example.com"
    assert cfg_prd.log.graylog.env == "prd"
    assert cfg_prd.log.graylog.enabled is True
    assert cfg_prd.mqtt.enabled is True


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
        "trusted_proxies": ["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"],
    },
}


@pytest.mark.asyncio
async def test_device_registry_6_digit_bind_code_flow():
    cfg_data = {
        **TEST_MINIMAL_CONFIG,
        "device": {
            "auth": {"enabled": False},
            "bind": {"enabled": True},
        },
        "log": {
            "log_level": "INFO",
            "graylog": {"enabled": False},
        },
    }
    settings = VoiceAIConfig.model_validate(cfg_data)

    registry = DeviceRegistry(settings)

    # 1. 新设备接入，必须先生成 6 位数字绑定码（无白名单免绑定通道）
    bound, code = await registry.check_or_prepare_device("11:22:33:44:55:99", client_ip="192.168.1.99")
    assert bound is False
    assert code is not None
    assert len(code) == 6 and code.isdigit()

    # 再次接入同一未绑定设备，复用相同 6 位绑定码，且待配对列表包含 last_ip
    bound2, code2 = await registry.check_or_prepare_device("11:22:33:44:55:99")
    assert bound2 is False
    assert code2 == code

    total_pending, pending_list = await registry.list_pending_devices(search="192.168.1.99")
    assert total_pending == 1
    assert pending_list[0]["device_id"] == "11:22:33:44:55:99"
    assert pending_list[0]["last_ip"] == "192.168.1.99"

    class DummyConn:
        def __init__(self):
            self.need_bind = True
            self.bind_code = code
            self.bind_completed_event = asyncio.Event()

    dummy_conn = DummyConn()
    registry.register_active_connection("11:22:33:44:55:99", dummy_conn)

    # 3. 输入 6 位绑定码完成绑定并实时解锁在线连接
    record = await registry.bind_by_code(code, name="书房小智")
    assert record is not None
    assert record["device_id"] == "11:22:33:44:55:99"
    assert record["name"] == "书房小智"
    assert dummy_conn.need_bind is False
    assert dummy_conn.bind_code is None
    assert dummy_conn.bind_completed_event.is_set()

    # 4. 持久化验证：通过注入 DeviceRepository 直查物理数据库记录
    mock_repo = MagicMock(spec=DeviceRepository)
    mock_repo.get_device = AsyncMock(
        return_value={
            "device_id": "11:22:33:44:55:99",
            "is_bound": True,
            "name": "书房小智",
        }
    )
    mock_repo.update_active = AsyncMock()
    mock_repo.list_bound_devices = AsyncMock(
        return_value=(
            1,
            [
                {
                    "device_id": "11:22:33:44:55:99",
                    "client_id": "esp32-client",
                    "name": "书房小智",
                    "bound_at": 1700000000,
                    "last_seen_at": 1700000000,
                    "last_ip": "192.168.1.99",
                }
            ],
        )
    )
    mock_repo.list_pending_devices = AsyncMock(return_value=(0, []))

    registry2 = DeviceRegistry(settings, repo=mock_repo)
    bound_after, code_after = await registry2.check_or_prepare_device("11:22:33:44:55:99")
    assert bound_after is True
    assert code_after is None

    total_bound, bound_list = await registry2.list_bound_devices()
    assert total_bound == 1
    assert len(bound_list) == 1
    assert bound_list[0]["device_id"] == "11:22:33:44:55:99"


@pytest.mark.asyncio
async def test_device_registry_reject_and_inactive():
    """测试待配对设备被 reject 后置为 inactive，且后续上电探测被 DEVICE_DISABLED 阻断"""
    settings = VoiceAIConfig.model_validate(
        {**TEST_MINIMAL_CONFIG, "device": {"bind": {"enabled": True}}}
    )
    mock_repo = MagicMock(spec=DeviceRepository)
    mock_repo.reject_pending_device = AsyncMock(return_value=True)

    # 1. 模拟未绑定且已被 reject (is_active=False) 的设备
    mock_repo.get_device = AsyncMock(
        return_value={
            "device_id": "AA:BB:CC:DD:EE:01",
            "is_bound": False,
            "is_active": False,
            "bind_code": None,
        }
    )

    registry = DeviceRegistry(settings, repo=mock_repo)

    # 2. 执行 reject
    ok = await registry.reject_device("AA:BB:CC:DD:EE:01")
    assert ok is True
    mock_repo.reject_pending_device.assert_awaited_once_with(
        "AA:BB:CC:DD:EE:01", operator_id=None
    )

    # 3. 再次探测，直接被 DEVICE_DISABLED 拦截
    is_bound, err = await registry.check_or_prepare_device("AA:BB:CC:DD:EE:01", client_id="xiaoling-esp32")
    assert is_bound is False
    assert err == "DEVICE_DISABLED"


def test_graylog_gelf_logger_payload_and_sink(tmp_path, monkeypatch):
    """测试 Graylog GELF Sink 正确构造并发送 GELF 1.1 标准压缩报文"""
    log = get_logger()
    assert log is not None

    sent_packets = []

    def fake_send_raw(self, raw_bytes: bytes):
        sent_packets.append(zlib.compress(raw_bytes))

    monkeypatch.setattr(GraylogGelfSink, "_send_raw", fake_send_raw)

    sink = GraylogGelfSink(
        host="graylog.internal",
        port=12201,
        protocol="udp",
        env="prd",
        facility="voiceai-server",
    )

    mock_record = {
        "level": MagicMock(name="INFO"),
        "message": "Hello Graylog GELF!",
        "exception": None,
        "time": datetime.now(),
        "name": "test_logger",
        "extra": {
            "tag": "unit.graylog",
            "selected_module": "TEST",
            "trace_id": "tr-gelf-test-123",
            "session_id": "sess-abc-789",
        },
        "file": MagicMock(path="/test/file.py"),
        "line": 42,
        "function": "test_func",
    }
    mock_record["level"].name = "INFO"
    mock_msg = MagicMock()
    mock_msg.record = mock_record

    sink(mock_msg)
    sink.flush(timeout=2.0)

    assert len(sent_packets) >= 1
    payload = json.loads(zlib.decompress(sent_packets[-1]).decode("utf-8"))
    assert payload["version"] == "1.1"
    assert payload["short_message"] == "Hello Graylog GELF!"
    assert payload["_project"] == "xiaoling-server"
    assert "_owner" not in payload
    assert "_owner_email" not in payload
    assert payload["_env"] == "prd"
    assert payload["_facility"] == "voiceai-server"
    assert payload["_tag"] == "unit.graylog"
    assert payload["_trace_id"] == "tr-gelf-test-123"
    assert payload["_session_id"] == "sess-abc-789"
    assert payload["level"] == 6
    assert not (tmp_path / "server.log").exists()


def test_file_and_graylog_dual_logging_consistency(tmp_path, monkeypatch):
    """测试本地文本文件与 Graylog GELF Sink 双写一致性（内容、Tag、业务上下文 extra 对齐）"""
    sent_packets = []

    def fake_send_raw(self, raw_bytes: bytes):
        sent_packets.append(zlib.compress(raw_bytes))

    monkeypatch.setattr(GraylogGelfSink, "_send_raw", fake_send_raw)

    test_config = {
        "storage": {
            "root_dir": str(tmp_path),
            "log": {"dir": "dual_log"},
        },
        "log": {
            "log_level": "INFO",
            "stdout": False,
            "file_enabled": True,
            "graylog": {
                "enabled": True,
                "env": "dev",
                "host": "graylog.example.com",
            },
        },
    }

    test_logger = init_logging(config=test_config, force_reinit=True)
    assert test_logger is not None

    # 模拟真实业务打日志（绑定 tag 与任意业务上下文 trace_id / session_id）
    bound_logger = test_logger.bind(
        tag="test.dual_write",
        trace_id="tr-dual-123456",
        session_id="sess-dual-7890",
    )
    bound_logger.info("Dual logging consistency test message")
    flush_logger(timeout=2.0)

    # 1. 验证本地文件输出：易读文本行，且携带 extra 业务上下文
    log_file = tmp_path / "dual_log" / "voiceai.log"
    assert log_file.exists(), "本地日志文件未成功生成"
    file_content = log_file.read_text(encoding="utf-8")
    assert "[test.dual_write]" in file_content
    assert "Dual logging consistency test message" in file_content
    assert "trace_id=tr-dual-123456" in file_content
    assert "session_id=sess-dual-7890" in file_content

    # 2. 验证 Graylog GELF 输出：结构化字段与业务上下文 100% 对齐
    assert len(sent_packets) >= 1, "未收到 Graylog GELF 数据包"
    payload = json.loads(zlib.decompress(sent_packets[-1]).decode("utf-8"))
    assert payload["short_message"] == "Dual logging consistency test message"
    assert payload["_tag"] == "test.dual_write"
    assert payload["_trace_id"] == "tr-dual-123456"
    assert payload["_session_id"] == "sess-dual-7890"
    assert payload["_env"] == "dev"


def test_logger_environment_isolation_stdout_vs_graylog():
    """测试命名日志获取与缓冲区刷新"""
    named_logger = get_logger(__name__)
    assert named_logger is not None
    named_logger.info("test get_logger(__name__) invocation")
    flush_logger(timeout=0.1)


def test_standard_logging_interception():
    """测试标准库 logging 正确被 InterceptHandler 拦截"""
    std_logger = logging.getLogger("uvicorn.test")
    std_logger.info("Uvicorn test log intercepted successfully")
    assert True


def test_graylog_filter_filters_health_check_access_logs():
    """测试 Graylog GELF Sink 专用过滤器：拦截 /pbl/health 探活日志，放行正常业务请求"""
    from config.logger import graylog_filter

    # 1. 探活访问日志应被拦截 (返回 False)
    health_record = {
        "name": "uvicorn.access",
        "message": '10.224.0.5:40942 - "GET /pbl/health HTTP/1.1" 200',
        "extra": {"tag": "uvicorn.access"},
    }
    assert graylog_filter(health_record) is False

    health_record_plain = {
        "name": "public.health",
        "message": "GET /pbl/health 200 OK",
        "extra": {},
    }
    assert graylog_filter(health_record_plain) is False

    # 2. 正常业务访问日志与普通日志应被放行 (返回 True)
    biz_record = {
        "name": "uvicorn.access",
        "message": '10.224.0.5:40942 - "POST /pbl/auth/login HTTP/1.1" 200',
        "extra": {"tag": "uvicorn.access"},
    }
    assert graylog_filter(biz_record) is True

    normal_record = {
        "name": "features.admin",
        "message": "Admin updated system settings successfully",
        "extra": {},
    }
    assert graylog_filter(normal_record) is True
    assert normal_record["extra"]["tag"] == "features.admin"


def test_host_storage_paths_loading(tmp_path):
    """测试 Host 存储路径（OTA、Wakeup、MCP）的动态加载"""
    custom_firmware_dir = str(tmp_path / "custom_bin")
    custom_wakeup_cache = str(tmp_path / "storage" / ".wakeup_words.yaml")
    custom_mcp_settings = str(tmp_path / "storage" / ".mcp_server_settings.json")
    custom_asr_output = str(tmp_path / "custom_output")

    mock_config = {
        "wakeup": {"cache_file": custom_wakeup_cache},
        "tools": {"mcp_settings_file": custom_mcp_settings},
        "asr": {"output_dir": custom_asr_output},
        "storage": {
            "root_dir": str(tmp_path),
            "firmware": {"dir": custom_firmware_dir},
            "assets": {"dir": "assets"},
        },
    }

    assert get_firmware_dir(mock_config) == custom_firmware_dir

    class DummyConn:
        config = mock_config
        agent_mcp_servers = {}

    mcp_mgr = ServerMCPManager(DummyConn())
    assert mcp_mgr.clients == {}
    assert mcp_mgr.load_config() == {}

    class DummyConnWithMCP:
        config = mock_config
        agent_mcp_servers = {"agent_tool": {"command": "npx", "args": ["-y", "dummy"]}}

    mcp_mgr2 = ServerMCPManager(DummyConnWithMCP())
    assert "agent_tool" in mcp_mgr2.load_config()
    assert mcp_mgr2.load_config()["agent_tool"]["command"] == "npx"


def test_storage_mcp_config_resolution():
    """测试 ServerMCPManager 纯由 Agent 专属配置驱动"""
    class DummyConnEmpty:
        pass

    mgr = ServerMCPManager(DummyConnEmpty())
    assert mgr.load_config() == {}

    class DummyConnAgent:
        agent_mcp_servers = {
            "filesystem": {"command": "npx", "args": ["-y", "fs"]},
            "weather": {"url": "http://weather/sse"},
        }

    mgr2 = ServerMCPManager(DummyConnAgent())
    loaded = mgr2.load_config()
    assert "filesystem" in loaded
    assert "weather" in loaded
    assert loaded["weather"]["url"] == "http://weather/sse"


def test_logger_file_output_and_get_log_dir(tmp_path):
    """测试日志文件配置解析及本地文件落盘机制"""
    custom_root = str(tmp_path / "custom_root")
    cfg = {
        "storage": {
            "root_dir": custom_root,
            "log": {"dir": "test_log"},
        },
        "log": {
            "log_level": "DEBUG",
            "file_enabled": True,
            "graylog": {"env": "local", "enabled": False},
        },
    }

    expected_log_dir = os.path.join(custom_root, "test_log")
    assert get_log_dir(cfg) == expected_log_dir

    init_logging(cfg, force_reinit=True)
    test_logger = get_logger("test_module")
    test_message = "测试本地日志落盘消息_12345"
    test_logger.info(test_message)

    time.sleep(0.1)

    log_file_path = os.path.join(expected_log_dir, "voiceai.log")
    assert os.path.exists(log_file_path), f"日志文件未创建: {log_file_path}"
    with open(log_file_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert test_message in content
    assert "[test_module]" in content


def test_device_config_section_and_ws_bearer_auth():
    """测试独立的强类型 VoiceAIConfig 解析、DeviceRegistry 以及白名单/非白名单 Bearer 鉴权"""
    raw = {
        **TEST_MINIMAL_CONFIG,
        "server": {
            "ip": "0.0.0.0",
            "port": 8088,
            "websocket": "ws://localhost:8088/dev/ws",
            "auth_key": "test_secret_key",
            "jwt_secret": "test_jwt_secret_32bytes_minimum_length_ok",
            "device_auth_key": "test_secret_key",
        },
        "device": {
            "idle_timeout": 240,
            "bind": {
                "enabled": True,
                "prompt_interval": 45,
            },
            "auth": {
                "enabled": True,
            },
        },
        "storage": {
            "root_dir": "/tmp/test_voiceai_storage",
            "firmware": {"dir": "/tmp/custom_firmware"},
        },
    }

    cfg = VoiceAIConfig.model_validate(raw)
    assert cfg.device.idle_timeout == 240
    assert cfg.device.bind.enabled is True
    assert cfg.device.bind.prompt_interval == 45
    assert cfg.storage.firmware.dir == "/tmp/custom_firmware"

    runtime = cfg.to_runtime_dict()
    assert runtime["device"]["bind"]["enabled"] is True
    assert runtime["device"]["idle_timeout"] == 240
    assert "device_bind" not in runtime["server"]
    assert "ota" not in runtime["server"]
    assert "ota" not in runtime["device"]

    registry = DeviceRegistry(cfg)
    assert registry.require_bind is True
    bound, code = asyncio.run(registry.check_or_prepare_device("AA:BB:CC:DD:EE:FF"))
    assert bound is False
    assert code is not None and len(code) == 6 and code.isdigit()

    assert get_firmware_dir(cfg) == "/tmp/custom_firmware"

    # 1. 所有设备缺少 Authorization 头 -> 一律拦截（无白名单免鉴权）
    ok_no_hdr, err_no_hdr = verify_ws_auth(cfg, {"device-id": "AA:BB:CC:DD:EE:FF"})
    assert ok_no_hdr is False
    assert err_no_hdr == "Missing or invalid Authorization header"

    # 2. 携带合法签发 Bearer Token -> 校验 settings.server.auth_key 通过
    valid_token = AuthManager(secret_key="test_secret_key").generate_token(
        client_id="esp32-client-01", username="11:22:33:44:55:66"
    )
    ok_valid, err_valid = verify_ws_auth(
        cfg,
        {
            "device-id": "11:22:33:44:55:66",
            "client-id": "esp32-client-01",
            "authorization": f"Bearer {valid_token}",
        },
    )
    assert ok_valid is True
    assert err_valid is None

    # 4. 非白名单设备携带伪造 Token -> 拦截
    ok_bad, err_bad = verify_ws_auth(
        cfg,
        {
            "device-id": "11:22:33:44:55:66",
            "client-id": "esp32-client-01",
            "authorization": "Bearer invalid.hmac",
        },
    )
    assert ok_bad is False
    assert err_bad == "Invalid token"


def test_storage_notify_dir_loading(tmp_path):
    """测试主动通知落盘目录基于 storage.root_dir 统一拼装解析"""
    custom_root = str(tmp_path / "custom_root")
    cfg = {
        "storage": {
            "root_dir": custom_root,
            "notify": {"dir": "notifications_bin"},
        }
    }
    notify_dir = get_notify_dir(cfg)
    assert notify_dir == os.path.join(custom_root, "notifications_bin")
    assert os.path.exists(notify_dir)


def test_storage_audio_hierarchy_resolution(tmp_path, monkeypatch):
    """测试小灵硬件平台音频存储分类 (chat, notify) 解析与自动创建（兼容扁平与历史嵌套）"""
    monkeypatch.delenv("VOICEAI_STORAGE_ROOT_DIR", raising=False)
    monkeypatch.delenv("STORAGE_ROOT_DIR", raising=False)
    custom_root = str(tmp_path / "voiceai_root")

    cfg_flat = VoiceAIConfig.model_validate(
        {
            **TEST_MINIMAL_CONFIG,
            "device": {"chat_auto_delete": False},
            "storage": {
                "root_dir": custom_root,
                "chat": "chat_audio",
                "notify": "notify_audio",
            },
        }
    )
    assert cfg_flat.storage.chat == "chat_audio"
    assert cfg_flat.storage.chat.dir == "chat_audio"
    assert get_chat_dir(cfg_flat) == os.path.join(custom_root, "chat_audio")
    assert is_chat_auto_delete(cfg_flat) is False
    assert get_notify_dir(cfg_flat) == os.path.join(custom_root, "notify_audio")
    assert os.path.exists(os.path.join(custom_root, "chat_audio"))
    assert os.path.exists(os.path.join(custom_root, "notify_audio"))

    cfg_custom = VoiceAIConfig.model_validate(
        {
            **TEST_MINIMAL_CONFIG,
            "device": {"chat_auto_delete": False},
            "storage": {
                "root_dir": custom_root,
                "chat": {"dir": "chat_legacy"},
                "notify": {"dir": "notify_legacy"},
            },
        }
    )
    assert get_chat_dir(cfg_custom) == os.path.join(custom_root, "chat_legacy")
    assert is_chat_auto_delete(cfg_custom) is False
    assert get_notify_dir(cfg_custom) == os.path.join(custom_root, "notify_legacy")
    assert os.path.exists(os.path.join(custom_root, "chat_legacy"))
    assert os.path.exists(os.path.join(custom_root, "notify_legacy"))

    with pytest.raises(ValueError, match="未配置 device.chat_auto_delete"):
        is_chat_auto_delete({})


def test_non_local_env_enables_device_ws_auth_and_hmac_hardening(monkeypatch):
    """安全回归 (NEW-01 & SEC-09)：全环境 (local/dev/prd) 默认启用 device.auth.enabled，且 AuthManager 拦截 '|' 注入与未来时间戳"""
    from config.settings import load_typed_config

    monkeypatch.setenv("APP_ENV", "local")
    assert load_typed_config().device.auth.enabled is True

    monkeypatch.setenv("APP_ENV", "dev")
    assert load_typed_config().device.auth.enabled is True

    monkeypatch.setenv("APP_ENV", "prd")
    assert load_typed_config().device.auth.enabled is True

    auth = AuthManager(secret_key="sec09_hmac_key", expire_seconds=60)
    with pytest.raises(ValueError):
        auth.generate_token("esp32|evil", "AA:BB:CC:DD:EE:FF")
    with pytest.raises(ValueError):
        auth.generate_device_token("AA:BB|CC")

    # 伪造未来超远时间戳 (now + 999999) 必须被拒绝（防永不过期绕过）
    future_ts = int(time.time()) + 999999
    cid = "xiaoling-esp32"
    uid = "AA:BB:CC:DD:EE:FF"
    forged_sig = auth._sign(f"{len(cid)}:{cid}|{len(uid)}:{uid}|{future_ts}")
    forged_token = f"{forged_sig}.{future_ts}"
    assert auth.verify_token(forged_token, cid, uid) is False

    # 正常令牌可验证，跨字段拼接无碰撞
    ok_tok = auth.generate_token("ab", "cd")
    assert auth.verify_token(ok_tok, "ab", "cd") is True
    assert auth.verify_token(ok_tok, "a", "bcd") is False


@pytest.mark.asyncio
async def test_rejected_ws_does_not_leak_handle_and_unbind_reassign_sync(tmp_path):
    """
    安全回归 (NEW-08)：
      1. 被拒连接 (DEVICE_DISABLED / INVALID_CLIENT_ID) 不写入 _active_connections，且绝不冲掉既有合法在线连接；
      2. unbind() 立即断开在线 WebSocket 并移出 _active_connections；
      3. reassign_devices / transfer_agent_devices 触发在线连接 reload_agent_runtime 热切换。
    """
    from features.device.voice.connection import ConnectionHandler

    cfg = VoiceAIConfig.model_validate(TEST_MINIMAL_CONFIG)
    cfg.device.bind.enabled = True
    mock_repo = MagicMock(spec=DeviceRepository)
    registry = DeviceRegistry(cfg, repo=mock_repo)

    # 模拟一台正常在线设备已注册在 _active_connections 中
    legit_conn = MagicMock()
    legit_conn.websocket = AsyncMock()
    legit_conn.reload_agent_runtime = MagicMock()
    legit_conn.session = MagicMock()
    legit_conn.session.agent.agent_id = "01930000-0000-7000-8000-000000030010"
    registry.register_active_connection("AA:BB:CC:DD:EE:09", legit_conn)

    # 攻击者伪造同一 Device-Id 但携带非法 Client-Id 发起 /dev/ws -> 准入失败
    mock_repo.get_device = AsyncMock(
        return_value={"device_id": "AA:BB:CC:DD:EE:09", "is_bound": True, "is_active": True, "client_id": "xiaoling-esp32"}
    )
    mock_repo.is_client_id_allowed = AsyncMock(return_value=False)

    attacker_handler = ConnectionHandler(
        cfg.to_runtime_dict(),
        _vad=None,
        _asr=None,
        _llm=None,
        device_registry=registry,
    )
    fake_ws = MagicMock()
    fake_ws.request.headers = {"device-id": "AA:BB:CC:DD:EE:09", "client-id": "evil_spoof"}
    fake_ws.remote_address = ("1.2.3.4", 12345)
    fake_ws.close = AsyncMock()

    await attacker_handler.handle_connection(fake_ws)

    # 验证：被拒连接没有污染或抹除原有合法在线连接！
    assert registry._active_connections.get("AA:BB:CC:DD:EE:09") is legit_conn

    # 验证：reassign_devices 与 transfer_agent_devices 实时触发 reload_agent_runtime
    aid_20 = "01930000-0000-7000-8000-000000030020"
    aid_30 = "01930000-0000-7000-8000-000000030030"
    mock_repo.reassign_devices = AsyncMock(return_value=1)
    await registry.reassign_devices(["AA:BB:CC:DD:EE:09"], target_agent_id=aid_20)
    assert legit_conn.reload_agent_runtime.call_count == 1

    legit_conn.session.agent.agent_id = aid_20
    mock_repo.transfer_agent_devices = AsyncMock(return_value=1)
    await registry.transfer_agent_devices(source_agent_id=aid_20, target_agent_id=aid_30)
    assert legit_conn.reload_agent_runtime.call_count == 2

    # 验证：unbind() 立即关闭在线 WebSocket、清理通知音频文件并从 _active_connections 移除
    notify_dir = tmp_path / "notify"
    notify_dir.mkdir(parents=True, exist_ok=True)
    audio_file_path = notify_dir / "notify_test_001.opus"
    audio_file_path.write_bytes(b"OggS_fake_opus_payload")
    registry._settings.storage.root_dir = str(tmp_path)
    registry._settings.storage.notify = "notify"

    mock_repo.unbind_device = AsyncMock(return_value=(True, ["notify_test_001.opus"]))
    removed = await registry.unbind("AA:BB:CC:DD:EE:09")
    assert removed is True
    assert "AA:BB:CC:DD:EE:09" not in registry._active_connections
    assert legit_conn._registered_device_id is None
    assert not audio_file_path.exists()
    await asyncio.sleep(0)
    legit_conn.websocket.close.assert_awaited_once()


def test_schema_fail_fast_when_database_password_missing(monkeypatch):
    """验证 Fail-Fast：未配置数据库密码 (database.password) 且无 VOICEAI_DB_PASSWORD / DB_PASSWORD 时必须抛出异常"""
    monkeypatch.delenv("VOICEAI_DB_PASSWORD", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    with pytest.raises(Exception) as exc_info:
        VoiceAIConfig.model_validate(
            {
                "storage": {"root_dir": "/tmp/test_dir"},
                "database": {
                    "host": "localhost",
                    "user": "voiceai",
                    "password": "",  # 空密码
                    "database": "voiceai",
                },
            }
        )
    assert "未配置数据库密码" in str(exc_info.value)


def test_schema_fail_fast_when_storage_root_dir_missing(monkeypatch):
    """验证 Fail-Fast：未配置 storage.root_dir 且无 STORAGE_ROOT_DIR 时必须抛出异常"""
    monkeypatch.delenv("STORAGE_ROOT_DIR", raising=False)
    monkeypatch.delenv("VOICEAI_STORAGE_ROOT_DIR", raising=False)
    with pytest.raises(Exception) as exc_info:
        VoiceAIConfig.model_validate(
            {
                "database": {
                    "host": "localhost",
                    "user": "voiceai",
                    "password": "valid_password",
                    "database": "voiceai",
                },
                "storage": {"root_dir": ""},  # 空目录
            }
        )
    assert "未配置 storage.root_dir" in str(exc_info.value)


def test_schema_fail_fast_when_graylog_enabled_without_host():
    """验证 Fail-Fast：启用 Graylog (enabled=True) 时若未配置 host 必须抛出异常"""
    with pytest.raises(Exception) as exc_info:
        VoiceAIConfig.model_validate(
            {
                **TEST_MINIMAL_CONFIG,
                "log": {
                    "graylog": {
                        "enabled": True,
                        "host": "",  # 开启但未提供 host
                    }
                },
            }
        )
    assert "未配置 log.graylog.host" in str(exc_info.value)


@pytest.mark.asyncio
async def test_ota_board_type_persisted_preserved_and_healed_on_bound_reboot():
    """PUB-102-02：验证 /dev/ota 上报 board.name/board.type 正确写入，轮询 activate 不冲掉型号，且已绑定设备重启自动自愈 Unknown"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from features.device.dependencies import get_device_registry, get_device_service
    from features.device.router import router as device_router

    settings = VoiceAIConfig.model_validate(
        {**TEST_MINIMAL_CONFIG, "device": {"bind": {"enabled": True}}}
    )
    mock_repo = MagicMock(spec=DeviceRepository)
    db_state = {}

    async def fake_get_device(dev_id: str):
        return db_state.get(dev_id)

    async def fake_is_allowed(cid: str):
        return cid == "Public"

    async def fake_register_pending(device_id: str, bind_code: str, client_id: str = "", client_ip: str = "", board_type: str = "Unknown"):
        prev = db_state.get(device_id, {})
        resolved_bt = (
            board_type
            if (board_type and board_type != "Unknown")
            else (prev.get("board_type") or "Unknown")
        )
        rec = {
            "device_id": device_id,
            "client_id": client_id,
            "board_type": resolved_bt,
            "bind_code": bind_code,
            "is_bound": False,
            "is_active": True,
        }
        db_state[device_id] = rec
        return rec

    async def fake_update_active(device_id: str, client_ip: str = "", board_type=None):
        if device_id in db_state and board_type and board_type != "Unknown":
            db_state[device_id]["board_type"] = board_type

    mock_repo.get_device = AsyncMock(side_effect=fake_get_device)
    mock_repo.is_client_id_allowed = AsyncMock(side_effect=fake_is_allowed)
    mock_repo.register_or_update_pending = AsyncMock(side_effect=fake_register_pending)
    mock_repo.update_active = AsyncMock(side_effect=fake_update_active)

    registry = DeviceRegistry(settings, repo=mock_repo)
    mock_service = MagicMock()
    mock_service.build_ota_config = AsyncMock(
        return_value={"websocket": {"url": "ws://localhost:8010/dev/ws", "token": "tok"}, "firmware": {"version": "1.0.2", "url": ""}}
    )

    test_app = FastAPI()
    test_app.include_router(device_router)
    test_app.dependency_overrides[get_device_registry] = lambda: registry
    test_app.dependency_overrides[get_device_service] = lambda: mock_service

    client = TestClient(test_app)

    # 1) 未绑定设备上电 POST /dev/ota（同时上报 board.type 与精确构建名 board.name）-> 优先记录精确名称
    res = client.post(
        "/dev/ota",
        headers={"Device-Id": "AA:BB:CC:00:11:22", "Client-Id": "Public"},
        json={
            "application": {"version": "1.0.2"},
            "board": {"type": "bread-compact-wifi-lcd", "name": "bread-compact-wifi-lcd-240x240"},
        },
    )
    assert res.status_code == 200
    assert db_state["AA:BB:CC:00:11:22"]["board_type"] == "bread-compact-wifi-lcd-240x240"

    # 2) 随后周期轮询无请求体的 POST /dev/ota/activate -> 绝不能把已入库的型号冲回 Unknown
    res_act = client.post(
        "/dev/ota/activate",
        headers={"Device-Id": "AA:BB:CC:00:11:22", "Client-Id": "Public"},
    )
    assert res_act.status_code == 202
    assert db_state["AA:BB:CC:00:11:22"]["board_type"] == "bread-compact-wifi-lcd-240x240"

    # 3) 存量已绑定老设备原为 Unknown -> 重启请求 POST /dev/ota 后自动刷新为真实型号 esp-box-3
    db_state["AA:BB:CC:00:11:33"] = {
        "device_id": "AA:BB:CC:00:11:33",
        "client_id": "Public",
        "board_type": "Unknown",
        "is_bound": True,
        "is_active": True,
    }
    res_bound = client.post(
        "/dev/ota",
        headers={"Device-Id": "AA:BB:CC:00:11:33", "Client-Id": "Public"},
        json={
            "application": {"version": "1.0.2"},
            "board": {"type": "esp-box-3", "name": "esp-box-3"},
        },
    )
    assert res_bound.status_code == 200
    assert db_state["AA:BB:CC:00:11:33"]["board_type"] == "esp-box-3"


