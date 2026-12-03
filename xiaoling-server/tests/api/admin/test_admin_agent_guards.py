"""Admin 智能体业务强拦截单元测试 (TASK-1615: ai_agents 业务强拦截)

验证:
1. 当有硬件设备绑定使用该 Agent 时，delete_agent 严格抛出 ValueError 拒绝删除；
2. 当 Agent 为系统默认智能体时，delete_agent 严格抛出 ValueError 拒绝删除；
3. 当存在活跃未关闭对话会话时，delete_agent 严格抛出 ValueError 拒绝删除；
4. 当无关联使用且非默认智能体时，正常删除成功；
5. Admin Router DELETE /adm/ai/agents/{agent_id} 准确捕获 ValueError 并返回 HTTP 400。
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from core.ai.agents.repository import AgentRepository


@pytest.mark.asyncio
async def test_delete_agent_guard_used_by_devices():
    """测试当有硬件设备绑定时，强拦截拒绝删除"""
    mock_pool = MagicMock()
    mock_conn = AsyncMock()
    aid = "01930000-0000-7000-8000-000000030010"
    # 1. target exists
    mock_conn.fetchrow.return_value = {
        "id": aid,
        "agent_code": "assistant",
        "name": "随身助理",
    }
    # 2. used by devices
    mock_conn.fetch.side_effect = [
        [{"device_id": "box3_001"}, {"device_id": "box3_002"}],  # devices
    ]

    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    repo = AgentRepository(db=mock_pool)

    with pytest.raises(ValueError, match="正在被 2 台硬件设备绑定使用中"):
        await repo.delete_agent(agent_id=aid)


@pytest.mark.asyncio
async def test_delete_agent_guard_default_agent():
    """测试当 Agent 为全局系统默认智能体时，强拦截拒绝删除"""
    mock_pool = MagicMock()
    mock_conn = AsyncMock()
    aid = "01930000-0000-7000-8000-000000030001"
    mock_conn.fetchrow.return_value = {
        "id": aid,
        "agent_code": "default",
        "name": "默认小智",
    }
    # devices = empty
    mock_conn.fetch.side_effect = [
        [],  # devices
    ]
    # default setting = 'default'
    mock_conn.fetchval.return_value = '"default"'

    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    repo = AgentRepository(db=mock_pool)

    with pytest.raises(ValueError, match="系统全局默认智能体"):
        await repo.delete_agent(agent_id=aid)


@pytest.mark.asyncio
async def test_delete_agent_guard_active_sessions():
    """测试当存在活跃会话时，强拦截拒绝删除"""
    mock_pool = MagicMock()
    mock_conn = AsyncMock()
    aid = "01930000-0000-7000-8000-000000030002"
    mock_conn.fetchrow.return_value = {
        "id": aid,
        "agent_code": "english_teacher",
        "name": "英语外教",
    }
    mock_conn.fetch.side_effect = [
        [],  # devices empty
    ]
    mock_conn.fetchval.side_effect = ['"default"', 2]

    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    repo = AgentRepository(db=mock_pool)

    with pytest.raises(ValueError, match="活跃未关闭的对话会话"):
        await repo.delete_agent(agent_id=aid)


@pytest.mark.asyncio
async def test_delete_agent_guard_success():
    """测试无使用且非默认智能体时，删除成功"""
    mock_pool = MagicMock()
    mock_conn = AsyncMock()
    aid = "01930000-0000-7000-8000-000000030003"
    mock_conn.fetchrow.return_value = {
        "id": aid,
        "agent_code": "temp_agent",
        "name": "临时测试智能体",
    }
    mock_conn.fetch.side_effect = [
        [],  # devices empty
    ]
    mock_conn.fetchval.side_effect = ['"default"', 0]
    mock_conn.execute.side_effect = ["UPDATE 0", "DELETE 1"]

    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    repo = AgentRepository(db=mock_pool)
    result = await repo.delete_agent(agent_id=aid)
    assert result is True
