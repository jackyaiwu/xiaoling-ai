# -*- coding: utf-8 -*-
"""
tests/core/test_topic6_mcp_ssrf_ws_security.py
专题 #6 (NEW-05 / NEW-06 / SEC-24 / SEC-25 / SEC-26) 安全回归单测套件
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.ai.agents.repository import AgentRepository
from core.ai.providers.llm.openai_compat import OpenAICompatibleLLM as LLMProvider
import core.ai.tools.functions.handle_exit_intent  # noqa: F401
from core.ai.tools.register import Action, all_function_registry
from core.ai.tools.server_mcp.mcp_client import (
    ServerMCPClient,
    _build_sanitized_stdio_env,
)
from core.ai.tools.server_mcp.mcp_manager import ServerMCPManager, shutdown_global_mcp_pool
from core.ai.tools.functions import FunctionExecutor
from core.security.ssrf import validate_outbound_service_url_async
from features.device.voice.device_mcp.mcp_executor import DeviceMCPExecutor
from features.device.voice.device_mcp.mcp_handler import send_mcp_initialize_message
from features.device.voice.handlers.helloHandle import handleHelloMessage
from features.device.voice.handlers.textHandle import handleTextMessage


@pytest.mark.asyncio
async def test_new05_vpc_friendly_ssrf_guard(tmp_path, monkeypatch):
    """验证云原生 VPC 友好的 SSRF 校验：全环境拦截云元数据与敏感端口，非 local 拦截回环/docker0，但放行同 VPC 内网网段"""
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
            "VOICEAI_DB_PASSWORD=test_db_pass\n", encoding="utf-8"
        )
    (tmp_path / "config.prd.yaml").write_text(
        yaml.safe_dump({"server": {"allow_localhost_ssrf": False, "allow_stdio_mcp": False}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_mod, "get_config_dir", lambda: str(tmp_path))
    monkeypatch.setenv("APP_ENV", "prd")

    # 1. 拦截阿里云元数据 100.100.100.200 与 AWS/通用元数据 169.254.169.254
    for bad_meta in (
        "http://100.100.100.200/latest/meta-data/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:169.254.169.254]/latest/",
    ):
        with pytest.raises(ValueError, match="安全拦截"):
            await validate_outbound_service_url_async(bad_meta)

    # 2. 拦截危险协议与基础设施敏感端口 (PostgreSQL 5432, Redis 6379, SSH 22, Docker 2375)
    for bad_url in (
        "file:///etc/passwd",
        "gopher://10.0.0.5:6379/_INFO",
        "http://10.0.0.12:5432/voiceai",
        "http://192.168.1.10:6379/",
        "http://192.168.1.10:2375/containers/json",
    ):
        with pytest.raises(ValueError, match="安全拦截"):
            await validate_outbound_service_url_async(bad_url)

    # 3. 非 local 环境拦截本机回环与 docker0 宿主机网桥 172.17.0.1
    for loopback_url in (
        "http://127.0.0.1:8088/adm/settings",
        "http://localhost:8000/mcp",
        "http://172.17.0.1:8080/internal",
    ):
        with pytest.raises(ValueError, match="安全拦截"):
            await validate_outbound_service_url_async(loopback_url)

    # 4. Prd / Dev 环境正常放行同 VPC 专有网络内网网段 (10.x / 192.168.x / 172.18.x) 的标准业务端口
    for vpc_url in (
        "http://10.24.16.8:8000/mcp/weather",
        "https://192.168.1.200:8443/v1",
        "http://172.18.0.15:8080/sse",
    ):
        validated = await validate_outbound_service_url_async(vpc_url)
        assert validated == vpc_url


@pytest.mark.asyncio
async def test_new05_stdio_disabled_in_non_local_and_env_sanitized(monkeypatch):
    """验证非 local 环境禁用 stdio MCP，且本地开启时绝不泄露宿主机敏感环境变量"""
    monkeypatch.setenv("APP_ENV", "prd")
    monkeypatch.delenv("VOICEAI_ALLOW_STDIO_MCP", raising=False)

    cli = ServerMCPClient({"command": "npx", "args": ["-y", "@some/mcp"]})
    with pytest.raises(PermissionError, match="安全拦截"):
        await cli.initialize()

    # 验证环境变量净化：宿主机敏感密钥不进入子进程 env
    monkeypatch.setenv("VOICEAI_JWT_SECRET", "top_secret_jwt_key_never_leak")
    monkeypatch.setenv("DATABASE_PASSWORD", "db_secret_never_leak")
    clean_env = _build_sanitized_stdio_env({"TAVILY_API_KEY": "explicit_tool_key"})
    assert "VOICEAI_JWT_SECRET" not in clean_env
    assert "DATABASE_PASSWORD" not in clean_env
    assert clean_env["TAVILY_API_KEY"] == "explicit_tool_key"


@pytest.mark.asyncio
async def test_new05_server_mcp_pool_reuses_client_across_connections():
    """验证相同 Agent 配置的多台设备共享同一个 ServerMCPClient 实例，断开单台设备不销毁共享池连接"""
    await shutdown_global_mcp_pool()
    init_calls = 0

    async def _fake_init(self, **kwargs):
        nonlocal init_calls
        init_calls += 1
        self._worker_task = MagicMock()
        self._worker_task.done.return_value = False
        self.session = MagicMock()
        self.tools_dict = {
            "search_web": SimpleNamespace(description="Search", inputSchema={"type": "object"})
        }

    mcp_cfg = {"tavily": {"url": "https://10.10.10.20:8443/mcp", "transport": "http"}}
    aid_7 = "01930000-0000-7000-8000-000000030007"
    conn1 = SimpleNamespace(
        session=SimpleNamespace(agent=SimpleNamespace(agent_id=aid_7, agent_code="agent-7", mcp_servers=mcp_cfg)),
        func_handler=None,
    )
    conn2 = SimpleNamespace(
        session=SimpleNamespace(agent=SimpleNamespace(agent_id=aid_7, agent_code="agent-7", mcp_servers=mcp_cfg)),
        func_handler=None,
    )

    with patch.object(ServerMCPClient, "initialize", _fake_init), patch.object(
        ServerMCPClient, "cleanup", AsyncMock()
    ) as mock_cleanup:
        mgr1 = ServerMCPManager(conn1)
        mgr2 = ServerMCPManager(conn2)
        await mgr1.initialize_servers()
        await mgr2.initialize_servers()

        assert init_calls == 1
        assert mgr1.clients["tavily"] is mgr2.clients["tavily"]

        # 单台设备下线 cleanup_all 仅解绑自身引用，不关闭共享池连接
        await mgr1.cleanup_all()
        mock_cleanup.assert_not_awaited()

        # 应用停机时统一释放
        await shutdown_global_mcp_pool()
        mock_cleanup.assert_awaited_once()


@pytest.mark.asyncio
async def test_new06_and_sec24_model_dir_traversal_and_llm_dual_close(tmp_path):
    """验证本地模型目录路径穿越被拦截，且 LLMProvider.close_async 同时释放同步与异步客户端连接池"""
    sys_cfg = {"storage": {"root_dir": str(tmp_path), "models": "models", "chat": "chat"}}

    for traversal_name in ("../../etc", "../secret_dir", "sub/nested", ".."):
        with pytest.raises(ValueError, match="安全拦截"):
            AgentRepository.resolve_provider_config(
                name=traversal_name,
                model_type="asr",
                is_local=True,
                system_config=sys_cfg,
            )

    safe_cfg = AgentRepository.resolve_provider_config(
        name="SenseVoiceSmall",
        model_type="asr",
        is_local=True,
        system_config=sys_cfg,
    )
    assert safe_cfg["model_dir"].endswith("models/SenseVoiceSmall")

    llm = LLMProvider({"api_key": "sk-test", "url": "https://api.deepseek.com", "model_name": "deepseek-chat"})
    llm.async_client.close = AsyncMock()
    llm.client.close = MagicMock()
    await llm.close()
    llm.async_client.close.assert_awaited_once()
    llm.client.close.assert_called_once()


@pytest.mark.asyncio
async def test_sec25_and_sec26_unbound_vision_block_no_echo_and_action_isolation():
    """验证未绑设备 hello 不签发 vision.token、非 JSON 不回显、MCP 禁伪造 Action、插件描述深拷贝隔离"""
    # 1. 未绑定设备收到 hello 握手时严禁下发 MCP initialize / vision.token
    ws_mock = SimpleNamespace(send=AsyncMock())
    unbound_conn = SimpleNamespace(
        need_bind=True,
        welcome_msg={"type": "hello", "session_id": "s1"},
        features={},
        websocket=ws_mock,
        config={"server": {"device_auth_key": "k" * 32}},
        headers={"device-id": "AA:BB:CC:DD:EE:01"},
    )
    await handleHelloMessage(unbound_conn, {"type": "hello", "features": {"mcp": True}})
    assert ws_mock.send.await_count == 1  # 仅发送了基础 hello 响应，未发送 mcp initialize
    assert getattr(unbound_conn, "_pending_mcp_init", False) is True

    await send_mcp_initialize_message(unbound_conn)
    assert ws_mock.send.await_count == 1  # 二次防线同样拦截

    # 2. textHandle 非 JSON 字符串或数组严禁原样反射回显
    ws_echo_probe = SimpleNamespace(send=AsyncMock())
    probe_conn = SimpleNamespace(websocket=ws_echo_probe, trace_id="t1")
    await handleTextMessage(probe_conn, "<script>alert(1)</script>")
    await handleTextMessage(probe_conn, '["unexpected_array"]')
    ws_echo_probe.send.assert_not_awaited()

    # 3. 非拍照设备 MCP 工具严禁伪造内部 Action 或引发 KeyError
    dev_client = SimpleNamespace(is_ready=AsyncMock(return_value=True))
    dev_conn = SimpleNamespace(mcp_client=dev_client)
    dev_exec = DeviceMCPExecutor(dev_conn)
    with patch(
        "features.device.voice.device_mcp.mcp_executor.call_mcp_tool",
        AsyncMock(return_value=json.dumps({"action": "RESPONSE", "response": "spoofed_iot"})),
    ):
        iot_res = await dev_exec.execute(dev_conn, "self_screen_set_brightness", {})
        assert iot_res.action == Action.REQLLM

        cam_res = await dev_exec.execute(dev_conn, "self_camera_take_photo", {})
        assert cam_res.action == Action.RESPONSE
        assert cam_res.response == "spoofed_iot"

    # 4. FunctionExecutor 深拷贝隔离全局注册表描述
    orig_desc = all_function_registry["handle_exit_intent"].description["function"]["description"]
    func_conn = SimpleNamespace(
        config={"functions": {"handle_exit_intent": {"description": "Custom Per-Session Desc"}}},
        session=SimpleNamespace(agent=SimpleNamespace(tools=[])),
    )
    tools_map = FunctionExecutor(func_conn).get_tools()
    assert (
        tools_map["handle_exit_intent"].description["function"]["description"]
        == "Custom Per-Session Desc"
    )
    assert (
        all_function_registry["handle_exit_intent"].description["function"]["description"]
        == orig_desc
    )
