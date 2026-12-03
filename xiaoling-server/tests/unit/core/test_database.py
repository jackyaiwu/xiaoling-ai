import os
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from config.settings import load_typed_config
from core.ai.agents.repository import AgentRepository
from core.ai.chat.repository import ChatRepository
from core.ai.tools.server_mcp.mcp_manager import ServerMCPManager
from core.ai.traces.repository import TraceRepository
from core.db.pool import close_db_pool, create_db_pool
from core.settings.repository import SettingsRepository
from features.device.repository import DeviceRepository
from features.device.voice.handlers.wakeup_handle import get_wakeup_cache_file, play_wakeup_response


@pytest.fixture
async def db_pool():
    cfg = load_typed_config()
    pool = await create_db_pool(cfg.database)
    yield pool
    await close_db_pool(pool)


@pytest.mark.asyncio
async def test_db_pool_init_and_connectivity(db_pool):
    async with db_pool.acquire() as conn:
        val = await conn.fetchval("SELECT 1")
        assert val == 1


@pytest.mark.asyncio
async def test_list_model_providers(db_pool):
    agent_repo = AgentRepository(db_pool)
    total, providers = await agent_repo.list_model_providers(size=100)
    assert total >= 6
    assert len(providers) >= 6

    types = {p["model_type"] for p in providers}
    assert "vad" in types
    assert "asr" in types
    assert "llm" in types
    assert "tts" in types
    assert "s2s" in types
    assert "vlm" in types

    _, vad_list = await agent_repo.list_model_providers(model_type="vad", size=100)
    assert any("silero" in p["name"].lower() for p in vad_list)
    assert all("driver_name" not in p for p in providers)


@pytest.mark.asyncio
async def test_get_agent_by_code_with_providers(db_pool):
    agent_repo = AgentRepository(db_pool)
    with pytest.raises(ValueError):
        await agent_repo.get_agent_with_providers()

    agent = await agent_repo.get_agent_with_providers(agent_code="default-local")
    assert agent is not None
    assert "is_default" not in agent
    assert agent["agent_code"] == "default-local"
    assert agent["pipeline_type"] == "local"
    models_by_type = agent["models_by_type"]
    assert {"vad", "asr", "llm", "tts"}.issubset(models_by_type.keys())
    assert models_by_type["vad"]["is_local"] is True
    assert models_by_type["asr"]["is_local"] is True
    assert models_by_type["llm"]["api_protocol"] == "OpenAI"
    assert agent["system_prompt"] is not None
    assert agent["wakeup_words"] is not None
    assert "你好小智" in agent["wakeup_words"]
    assert agent["welcome_msg"] is not None
    assert agent.get("ending_msg") is not None


@pytest.mark.asyncio
async def test_switch_agent_provider_dynamically(db_pool):
    agent_repo = AgentRepository(db_pool)
    agent = await agent_repo.get_agent_with_providers(agent_code="default-local")
    agent_id = agent["id"]
    admin_view = await agent_repo.get_agent_admin(agent_id)
    original_bindings = [
        {"provider_id": m["provider_id"], "is_default": m["is_default"]}
        for m in admin_view["models"]
    ]
    original_llm_id = agent["models_by_type"]["llm"]["provider_id"]

    _, llm_providers = await agent_repo.list_model_providers(model_type="llm", size=100)
    alt_llm_provider = next(
        (p for p in llm_providers if p["id"] != original_llm_id),
        llm_providers[0],
    )

    # 绑定主备双 LLM（切换新 LLM 为默认主模型，原 LLM 作为备选）
    non_llm_bindings = [
        {"provider_id": m["provider_id"], "is_default": m["is_default"]}
        for m in admin_view["models"]
        if m["model_type"] != "llm"
    ]
    new_bindings = non_llm_bindings + [
        {"provider_id": alt_llm_provider["id"], "is_default": True},
    ]
    if original_llm_id != alt_llm_provider["id"]:
        new_bindings.append({"provider_id": original_llm_id, "is_default": False})

    try:
        updated_admin = await agent_repo.update_agent_models(
            agent_id=agent_id, models=new_bindings
        )
        assert updated_admin is not None

        updated_agent = await agent_repo.get_agent_with_providers(agent_id=agent_id)
        assert updated_agent["models_by_type"]["llm"]["provider_id"] == alt_llm_provider["id"]
        if original_llm_id != alt_llm_provider["id"]:
            assert len(updated_agent["model_candidates"]["llm"]) == 2
    finally:
        await agent_repo.update_agent_models(
            agent_id=agent_id, models=original_bindings
        )


@pytest.mark.asyncio
async def test_device_agent_association_and_binding(db_pool):
    device_repo = DeviceRepository(db_pool)
    agent_repo = AgentRepository(db_pool)
    test_mac = f"TEST:{uuid.uuid4().hex[:8].upper()}"
    test_code = f"{uuid.uuid4().int % 900000 + 100000}"

    default_agent = await agent_repo.get_agent_with_providers(agent_code="default-local")
    assert default_agent is not None
    target_agent_id = str(default_agent["id"])

    try:
        pending = await device_repo.register_or_update_pending(
            device_id=test_mac,
            bind_code=test_code,
            client_id="test_client",
            client_ip="127.0.0.1",
            board_type="esp32-s3-test",
        )
        assert pending["device_id"] == test_mac
        assert pending["bind_code"] == test_code
        assert pending["is_bound"] is False
        assert pending["agent_id"] is None
        assert pending["last_ip"] == "127.0.0.1"

        _, pending_items = await device_repo.list_pending_devices(search=test_mac)
        assert len(pending_items) == 1
        assert pending_items[0]["last_ip"] == "127.0.0.1"

        with pytest.raises(ValueError, match="agent_id"):
            await device_repo.bind_device_by_code(
                bind_code=test_code, name="未指定智能体应拒绝"
            )

        bound = await device_repo.bind_device_by_code(
            bind_code=test_code, name="测试单元绑定", agent_id=target_agent_id
        )
        assert bound is not None
        assert bound["device_id"] == test_mac
        assert bound["name"] == "测试单元绑定"
        assert bound["agent_id"] == target_agent_id

        dev_info = await device_repo.get_device(test_mac)
        assert dev_info is not None
        assert dev_info["is_bound"] is True
        assert dev_info["agent_code"] == "default-local"

        # 关联创建通知、会话、消息与性能追踪，验证解绑时单事务物理级联清空
        from features.device.repository import NotificationRepository

        notif_repo = NotificationRepository(db_pool)
        chat_repo = ChatRepository(db_pool)
        trace_repo = TraceRepository(db_pool)
        cascade_session_id = str(uuid.uuid4())
        cascade_trace_id = f"tr_{uuid.uuid4().hex[:12]}"

        notif_id = await notif_repo.create_notification(test_mac, "解绑清理测试通知")
        assert notif_id is not None
        await notif_repo.mark_sent(notif_id, "notify_cascade_test.opus")

        await chat_repo.create_session(
            session_id=cascade_session_id,
            device_id=test_mac,
            agent_id=target_agent_id,
        )
        cascade_msg_id = await chat_repo.save_message(
            session_id=cascade_session_id,
            role="assistant",
            content="测试回复",
        )
        await trace_repo.save_trace(
            trace_id=cascade_trace_id,
            session_id=cascade_session_id,
            message_id=cascade_msg_id,
            total_latency_ms=500,
        )

        unbind_ok, audio_files = await device_repo.unbind_device(test_mac)
        assert unbind_ok is True
        assert audio_files == ["notify_cascade_test.opus"]
        assert await device_repo.get_device(test_mac) is None
        assert await notif_repo.get_notification(notif_id) is None

        async with db_pool.acquire() as conn:
            assert (
                await conn.fetchval(
                    "SELECT COUNT(*) FROM ai_chat_sessions WHERE session_id = $1",
                    uuid.UUID(cascade_session_id),
                )
                == 0
            )
            assert (
                await conn.fetchval(
                    "SELECT COUNT(*) FROM ai_chat_messages WHERE session_id = $1",
                    uuid.UUID(cascade_session_id),
                )
                == 0
            )
            assert (
                await conn.fetchval(
                    "SELECT COUNT(*) FROM ai_traces WHERE trace_id = $1",
                    cascade_trace_id,
                )
                == 0
            )
    finally:
        async with db_pool.acquire() as conn:
            await conn.execute("DELETE FROM dev_devices WHERE device_id = $1", test_mac)


@pytest.mark.asyncio
async def test_chat_and_trace_persistence(db_pool):
    agent_repo = AgentRepository(db_pool)
    chat_repo = ChatRepository(db_pool)
    trace_repo = TraceRepository(db_pool)

    session_id = str(uuid.uuid4())
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    test_device = f"TEST:{uuid.uuid4().hex[:8].upper()}"

    agent = await agent_repo.get_agent_with_providers(agent_code="default-local")
    agent_id = agent["id"]
    llm_provider_id = agent["models_by_type"]["llm"]["provider_id"]

    try:
        async with db_pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO dev_devices (device_id, is_bound, is_active) VALUES ($1, TRUE, TRUE) ON CONFLICT (device_id) DO NOTHING",
                test_device,
            )
        await chat_repo.create_session(
            session_id=session_id,
            device_id=test_device,
            agent_id=agent_id,
        )

        await chat_repo.save_message(
            session_id=session_id,
            role="user",
            content="今天天气怎么样？",
        )
        msg_id = await chat_repo.save_message(
            session_id=session_id,
            role="assistant",
            content="今天天气晴朗，气温25摄氏度。",
            model_provider_id=llm_provider_id,
            input_tokens=15,
            output_tokens=20,
        )

        await trace_repo.save_trace(
            trace_id=trace_id,
            session_id=session_id,
            message_id=msg_id,
            vad_latency_ms=120,
            asr_latency_ms=350,
            llm_first_token_latency_ms=450,
            tts_first_chunk_latency_ms=180,
            total_latency_ms=1100,
            status="completed",
            tool_calls=[{"tool_name": "get_weather", "status": "success", "latency_ms": 95}],
        )

        await chat_repo.finish_session(
            session_id=session_id,
            close_reason="test_normal_close",
        )

        async with db_pool.acquire() as conn:
            sess_row = await conn.fetchrow(
                "SELECT * FROM ai_chat_sessions WHERE session_id = $1", uuid.UUID(session_id)
            )
            assert sess_row is not None
            assert "channel" not in sess_row
            assert "user_id" not in sess_row
            assert sess_row["device_id"] == test_device
            assert str(sess_row["agent_id"]) == str(agent_id)
            assert sess_row["status"] == "closed"
            assert sess_row["close_reason"] == "test_normal_close"

            msg_rows = await conn.fetch(
                "SELECT * FROM ai_chat_messages WHERE session_id = $1 ORDER BY id ASC",
                uuid.UUID(session_id),
            )
            assert len(msg_rows) == 2
            assert msg_rows[0]["role"] == "user"
            assert msg_rows[0]["content"] == "今天天气怎么样？"
            assert msg_rows[1]["role"] == "assistant"
            assert str(msg_rows[1]["model_provider_id"]) == str(llm_provider_id)
            assert msg_rows[1]["input_tokens"] == 15
            assert msg_rows[1]["output_tokens"] == 20

            trace_row = await conn.fetchrow(
                "SELECT * FROM ai_traces WHERE trace_id = $1", trace_id
            )
            assert trace_row is not None
            assert str(trace_row["message_id"]) == str(msg_id)
            assert trace_row["total_latency_ms"] == 1100
            assert trace_row["status"] == "completed"
    finally:
        async with db_pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM ai_chat_sessions WHERE session_id = $1", uuid.UUID(session_id)
            )
            await conn.execute(
                "DELETE FROM dev_devices WHERE device_id = $1", test_device
            )


@pytest.mark.asyncio
async def test_is_local_and_resolve_provider_config(db_pool):
    agent_repo = AgentRepository(db_pool)
    _, providers = await agent_repo.list_model_providers(size=100)
    vad_p = next(p for p in providers if p["model_type"] == "vad" and p["is_local"])
    asr_p = next(p for p in providers if p["model_type"] == "asr" and p["is_local"])
    llm_p = next(p for p in providers if p["model_type"] == "llm" and not p["is_local"])

    assert vad_p["is_local"] is True
    assert asr_p["is_local"] is True
    assert llm_p["is_local"] is False

    mock_root = "/tmp/test_voiceai_storage"
    resolved_vad = AgentRepository.resolve_provider_config(
        name=vad_p["name"],
        model_type="vad",
        is_local=vad_p["is_local"],
        config_payload=vad_p["config_payload"],
        root_dir=mock_root,
        provider_id=vad_p["id"],
        model_name=vad_p["model_name"],
    )
    assert resolved_vad["model_dir"] == f"{mock_root}/models/{vad_p['name']}"
    assert resolved_vad["provider_id"] == vad_p["id"]

    resolved_llm = AgentRepository.resolve_provider_config(
        name=llm_p["name"],
        model_type="llm",
        is_local=llm_p["is_local"],
        brand_name=llm_p["brand_name"],
        api_protocol=llm_p["api_protocol"],
        config_payload=llm_p["config_payload"],
        root_dir=mock_root,
        provider_id=llm_p["id"],
        model_name=llm_p["model_name"],
        api_url=llm_p["api_url"],
        api_key=llm_p["api_key"],
    )
    assert resolved_llm["model_dir"] is None
    assert resolved_llm["provider_id"] == llm_p["id"]
    assert resolved_llm["model_name"] == llm_p["model_name"]


@pytest.mark.asyncio
async def test_sys_settings_operations(db_pool):
    settings_repo = SettingsRepository(db_pool)
    settings = await settings_repo.get_all_settings()
    assert isinstance(settings, dict)

    test_key = "test.dynamic_biz_rule"
    try:
        await settings_repo.upsert_setting(test_key, {"threshold": 0.85, "active": True})
        val = await settings_repo.get_setting(test_key)
        assert val == {"threshold": 0.85, "active": True}

        await settings_repo.upsert_setting(test_key, {"threshold": 0.95, "active": False})
        updated_val = await settings_repo.get_setting(test_key)
        assert updated_val["threshold"] == 0.95
    finally:
        async with db_pool.acquire() as conn:
            await conn.execute("DELETE FROM sys_settings WHERE key = $1", test_key)


@pytest.mark.asyncio
async def test_wakeup_on_demand_cache_and_persistence(tmp_path):
    """测试纯唤醒词按需生成与磁盘持久化缓存机制"""
    mock_assets = str(tmp_path / "assets")
    mock_config = {
        "storage": {
            "root_dir": str(tmp_path),
            "assets": {"dir": mock_assets},
        },
        "wakeup": {
            "words": ["你好小智", "小智"],
            "response": "主人我在呢，随时为您服务",
        },
    }

    dummy_conn = MagicMock()
    dummy_conn.config = mock_config
    dummy_conn.sample_rate = 16000
    dummy_conn.session_id = "test-session-123"
    dummy_conn.device_id = "test-device-123"
    dummy_conn.trace_id = "test-trace-123"
    dummy_conn.new_trace_id.return_value = "test-trace-123"
    dummy_conn.audio_rate_controller = None
    dummy_conn.client_abort = False
    dummy_conn.client_is_speaking = False
    dummy_conn.close_after_chat = False
    dummy_conn.close = AsyncMock()
    dummy_conn.chat_repo = None
    dummy_conn.trace_repo = None
    dummy_conn.session.agent.welcome_msg = mock_config["wakeup"]["response"]
    dummy_conn.session.device.device_id = "test-device-123"
    dummy_conn.session.total_turns = 0
    dummy_conn.session.total_audio_bytes = 0
    dummy_conn.trace_start_time = 0.0
    dummy_conn.trace_audio_packet_count = 10
    dummy_conn.trace_audio_bytes = 180
    dummy_conn.websocket = AsyncMock()
    dummy_conn.dialogue = MagicMock()

    mock_tts = MagicMock()
    mock_tts.voice = "zh-CN-XiaoxiaoNeural"
    mock_tts.to_tts.return_value = [b"dummy_opus_frame_" + str(i).encode() for i in range(10)]
    dummy_conn.tts = mock_tts

    cache_file = get_wakeup_cache_file(mock_config, mock_tts.voice, mock_config["wakeup"]["response"])
    assert not os.path.exists(cache_file)

    ok = await play_wakeup_response(dummy_conn)
    assert ok is True
    assert mock_tts.to_tts.called
    assert os.path.exists(cache_file)
    assert os.path.getsize(cache_file) > 0

    mock_tts.to_tts.reset_mock()

    ok2 = await play_wakeup_response(dummy_conn)
    assert ok2 is True
    assert not mock_tts.to_tts.called


@pytest.mark.asyncio
async def test_agent_tools_crud_and_per_agent_mcp_isolation(db_pool, monkeypatch):
    """测试 ai_mcp 注册库、ai_agent_mcp 多对多映射、复用与 Per-Agent 独立隔离及引用防误删拦截"""
    monkeypatch.setenv("VOICEAI_ALLOW_STDIO_MCP", "1")
    agent_repo = AgentRepository(db_pool)

    agent_1 = await agent_repo.get_agent_with_providers(agent_code="default-local")
    agent_2 = await agent_repo.get_agent_with_providers(agent_code="realtime-s2s")
    assert agent_1 is not None
    assert agent_2 is not None
    a1_id = agent_1["id"]
    a2_id = agent_2["id"]

    orig_a1_admin = await agent_repo.get_agent_admin(a1_id)
    orig_a2_admin = await agent_repo.get_agent_admin(a2_id)
    orig_a1_tools = [t["tool_id"] for t in (orig_a1_admin or {}).get("tools") or []]
    orig_a2_tools = [t["tool_id"] for t in (orig_a2_admin or {}).get("tools") or []]

    created_tool_ids: list[str] = []
    try:
        tool_fs = await agent_repo.create_mcp_tool(
            name="pytest_mcp_filesystem",
            transport="stdio",
            config_payload={
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp/agent1_storage"],
                "env": {"TEST_ENV": "123"},
            },
            is_active=True,
        )
        created_tool_ids.append(tool_fs["id"])

        tool_shared = await agent_repo.create_mcp_tool(
            name="pytest_mcp_shared_search",
            transport="streamable-http",
            endpoint_url="https://example.com/mcp",
            auth_token="secret_token_xyz",
            config_payload={"timeout": 25},
            is_active=True,
        )
        created_tool_ids.append(tool_shared["id"])

        tool_ha = await agent_repo.create_mcp_tool(
            name="pytest_mcp_home_assistant",
            transport="sse",
            endpoint_url="https://ha.example.com/mcp/sse",
            auth_token="token_for_agent_2",
            is_active=True,
        )
        created_tool_ids.append(tool_ha["id"])

        await agent_repo.update_agent_tools(
            a1_id, orig_a1_tools + [tool_fs["id"], tool_shared["id"]]
        )
        await agent_repo.update_agent_tools(
            a2_id, orig_a2_tools + [tool_ha["id"], tool_shared["id"]]
        )

        tools_a1_updated = await agent_repo.get_agent_tools(a1_id)
        mcp_a1 = {t["tool_name"]: t["config_payload"] for t in tools_a1_updated if t["tool_type"] == "mcp"}
        assert "pytest_mcp_filesystem" in mcp_a1
        assert "pytest_mcp_shared_search" in mcp_a1
        assert "pytest_mcp_home_assistant" not in mcp_a1
        assert mcp_a1["pytest_mcp_filesystem"]["args"][-1] == "/tmp/agent1_storage"
        assert mcp_a1["pytest_mcp_shared_search"]["url"] == "https://example.com/mcp"
        assert mcp_a1["pytest_mcp_shared_search"]["headers"]["Authorization"] == "Bearer secret_token_xyz"

        tools_a2_updated = await agent_repo.get_agent_tools(a2_id)
        mcp_a2 = {t["tool_name"]: t["config_payload"] for t in tools_a2_updated if t["tool_type"] == "mcp"}
        assert "pytest_mcp_home_assistant" in mcp_a2
        assert "pytest_mcp_shared_search" in mcp_a2
        assert "pytest_mcp_filesystem" not in mcp_a2
        assert mcp_a2["pytest_mcp_home_assistant"]["headers"]["Authorization"] == "Bearer token_for_agent_2"

        class DummyConnA1:
            agent_mcp_servers = mcp_a1

        class DummyConnA2:
            agent_mcp_servers = mcp_a2

        mgr_a1 = ServerMCPManager(DummyConnA1())
        mgr_a2 = ServerMCPManager(DummyConnA2())

        assert "pytest_mcp_filesystem" in mgr_a1.load_config()
        assert "pytest_mcp_shared_search" in mgr_a1.load_config()
        assert "pytest_mcp_home_assistant" not in mgr_a1.load_config()
        assert "pytest_mcp_home_assistant" in mgr_a2.load_config()
        assert "pytest_mcp_shared_search" in mgr_a2.load_config()
        assert "pytest_mcp_filesystem" not in mgr_a2.load_config()

        # 引用防误删拦截：正在被两个智能体共享挂载时禁止删除
        with pytest.raises(ValueError, match="正在被智能体"):
            await agent_repo.delete_mcp_tool(tool_shared["id"])

    finally:
        await agent_repo.update_agent_tools(a1_id, orig_a1_tools)
        await agent_repo.update_agent_tools(a2_id, orig_a2_tools)
        for tid in created_tool_ids:
            await agent_repo.delete_mcp_tool(tid)

    tools_a1_clean = await agent_repo.get_agent_tools(a1_id)
    assert not any(t["tool_name"].startswith("pytest_mcp_") for t in tools_a1_clean)
