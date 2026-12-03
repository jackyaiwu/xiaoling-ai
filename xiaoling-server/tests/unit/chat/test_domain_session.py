"""
单元测试：连接层面向对象 (OOP) 领域模型 (TASK-1403)
验证 DeviceProfile, AgentRuntimeProfile, SessionContext 强类型模型及其与 ConnectionHandler 的协同
"""
import pytest
from unittest.mock import MagicMock, AsyncMock
from config.settings import load_config
from features.device.voice.session import DeviceProfile, AgentRuntimeProfile, SessionContext
from features.device.voice.connection import ConnectionHandler


def test_device_profile_creation_and_defaults():
    # 默认值
    dp = DeviceProfile()
    assert dp.device_id == "unknown_device"
    assert dp.idle_timeout == 120
    assert dp.bind_prompt_interval == 60
    assert dp.sample_rate == 16000
    assert dp.audio_format == "opus"
    assert dp.is_bound is True

    # 从配置与 Headers 构造
    config = {
        "device": {
            "idle_timeout": 90,
            "bind": {"prompt_interval": 45},
            "client_protocol": {"audio_params": {"sample_rate": 24000, "format": "opus"}},
        }
    }
    headers = {"device-id": "dev_test_001", "client-id": "client_test_001"}
    dp2 = DeviceProfile.from_config_and_headers(
        config=config,
        headers=headers,
        client_ip="192.168.1.100",
        is_bound=False,
        bind_code="123456",
    )
    assert dp2.device_id == "dev_test_001"
    assert dp2.client_id == "client_test_001"
    assert dp2.client_ip == "192.168.1.100"
    assert dp2.idle_timeout == 90
    assert dp2.bind_prompt_interval == 45
    assert dp2.sample_rate == 24000
    assert dp2.is_bound is False
    assert dp2.bind_code == "123456"


def test_agent_runtime_profile_from_db_and_config():
    config = {
        "pipeline_type": "local",
        "character": {
            "prompt": "你是一个基础助手",
            "ending_msg": "下次再聊",
            "exit_commands": ["退出", "关机"],
        },
        "wakeup": {"response": "我在呢", "words": ["小智", "你好"], "enable_greeting": True},
    }
    # 从纯配置生成初始 Profile
    prof_default = AgentRuntimeProfile.from_config(config)
    assert prof_default.system_prompt == "你是一个基础助手"
    assert prof_default.welcome_msg == "我在呢"
    assert prof_default.wakeup_words == ["小智", "你好"]
    assert prof_default.ending_msg == "下次再聊"
    assert prof_default.exit_commands == ["退出", "关机"]
    assert prof_default.enable_greeting is True

    # 从数据库 Agent 记录动态组装
    agent_record = {
        "id": "agent_uuid_999",
        "agent_code": "code_assistant",
        "pipeline_type": "s2s",
        "system_prompt": "你是一个资深架构师",
        "welcome_msg": "架构师小智在线，请提问",
        "wakeup_words": ["小智架构师"],
        "ending_msg": "架构设计愉快，再会！",
        "exit_commands": ["告退", "退出"],
    }
    tools = [
        {"tool_name": "calc", "tool_type": "function", "is_enabled": True},
        {"tool_name": "device_cam", "tool_type": "mcp", "config_payload": {"fps": 30}, "is_enabled": True},
    ]

    prof_db = AgentRuntimeProfile.from_db_record(
        agent_data=agent_record,
        tools=tools,
        default_config=config,
    )
    assert prof_db.agent_id == "agent_uuid_999"
    assert prof_db.agent_code == "code_assistant"
    assert prof_db.pipeline_type == "s2s"
    assert prof_db.system_prompt == "你是一个资深架构师"
    assert prof_db.welcome_msg == "架构师小智在线，请提问"
    assert prof_db.wakeup_words == ["小智架构师"]
    assert prof_db.ending_msg == "架构设计愉快，再会！"
    assert prof_db.exit_commands == ["告退", "退出"]
    assert len(prof_db.tools) == 2
    assert "device_cam" in prof_db.mcp_servers
    assert prof_db.mcp_servers["device_cam"] == {"fps": 30}


def test_session_context_aggregation():
    dp = DeviceProfile(device_id="device_88")
    ap = AgentRuntimeProfile(agent_id="agent_88")
    session = SessionContext(
        session_id="session_uuid_123",
        device=dp,
        agent=ap,
    )
    assert session.session_id == "session_uuid_123"
    assert session.device.device_id == "device_88"
    assert session.agent.agent_id == "agent_88"
    assert session.total_turns == 0
    assert session.total_audio_bytes == 0


def test_connection_handler_oop_models_integration():
    config = load_config()
    conn = ConnectionHandler(config, _vad=None, _asr=None, _llm=None)

    # 1. 验证强类型对象挂载与初始值
    assert isinstance(conn.session, SessionContext)
    assert isinstance(conn.session.device, DeviceProfile)
    assert isinstance(conn.session.agent, AgentRuntimeProfile)
    assert conn.device is conn.session.device
    assert conn.agent is conn.session.agent

    # 2. 验证属性同源一致性
    assert conn.session.device.idle_timeout == int(config.get("device", {}).get("idle_timeout", 120))
    assert conn.session.agent.welcome_msg == str(config.get("wakeup", {}).get("response", "在呢，请随时吩咐我"))

    # 3. 验证动态更新 AgentRuntimeProfile 不污染全局 config
    orig_config_prompt = config.get("character", {}).get("prompt")
    db_agent = {
        "id": "test_agent_1",
        "agent_code": "agent_alpha",
        "pipeline_type": "local",
        "system_prompt": "全新的独立人设",
        "welcome_msg": "你好主人",
        "wakeup_words": ["唤醒词一号"],
        "ending_msg": "拜拜",
        "exit_commands": ["退出"],
    }
    new_profile = AgentRuntimeProfile.from_db_record(db_agent, default_config=conn.config)
    conn.session.agent = new_profile

    assert conn.session.agent.system_prompt == "全新的独立人设"
    assert conn.session.agent.welcome_msg == "你好主人"
    # 确认原始配置未被就地篡改
    assert conn.config.get("character", {}).get("prompt") == orig_config_prompt

    # 4. 验证直接从 session 中存取领域变量 (SSOT)
    conn.session.device.device_id = "mac_xx_yy_zz"
    assert conn.device_id == "mac_xx_yy_zz"

    conn.session.device.client_ip = "10.0.0.99"
    assert conn.session.device.client_ip == "10.0.0.99"

    conn.session.device.is_bound = False
    assert conn.need_bind is True

    conn.session.device.bind_code = "654321"
    assert conn.session.device.bind_code == "654321"

    conn.session.total_turns = 5
    assert conn.session.total_turns == 5

    conn.session.total_audio_bytes = 10240
    assert conn.session.total_audio_bytes == 10240

    conn.session.agent.tools = [{"tool_name": "weather", "tool_type": "function"}]
    assert conn.session.agent.tools == [{"tool_name": "weather", "tool_type": "function"}]
