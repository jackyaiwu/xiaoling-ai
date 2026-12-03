# -*- coding: utf-8 -*-
"""
tests/admin/test_casbin_adapter.py
Casbin 原生 asyncpg 适配器与 RBAC 执行器单元测试
"""

import os
import casbin
import pytest
from unittest.mock import AsyncMock, MagicMock
from casbin.persist.adapters.asyncio import AsyncFileAdapter

from core.security.casbin.adapter import AsyncpgAdapter
from core.security.casbin.enforcer import create_enforcer


@pytest.mark.asyncio
async def test_casbin_rbac_model_matching_rules(tmp_path):
    """验证 model.conf 规则配置下的 RBAC 与 keyMatch2 RESTful 路径匹配"""
    import core.security.casbin as casbin_pkg
    model_path = os.path.join(os.path.dirname(casbin_pkg.__file__), "model.conf")
    model = casbin.Model()
    model.load_model(model_path)

    policy_file = str(tmp_path / "policy.csv")
    with open(policy_file, "w") as f:
        f.write("")
    adapter = AsyncFileAdapter(policy_file)
    e = casbin.AsyncEnforcer(model, adapter)

    # 1. 超管通配策略
    await e.add_policy("admin", "/*", "*")
    await e.add_grouping_policy("user_admin@voiceai.com", "admin")

    # 2. 运营专员策略（含单段 :param 占位符防跨斜杠越权）
    await e.add_policy("operator", "/adm/devices", "GET")
    await e.add_policy("operator", "/adm/roles/:role_code", "PUT")
    await e.add_policy("operator", "/adm/ai/agents/:agent_id", "PUT")
    await e.add_grouping_policy("user_op@voiceai.com", "operator")

    # 验证超管拥有全权限
    assert e.enforce("user_admin@voiceai.com", "/adm/devices", "GET") is True
    assert e.enforce("user_admin@voiceai.com", "/adm/devices/123", "DELETE") is True
    assert e.enforce("user_admin@voiceai.com", "/adm/roles/admin/users", "PUT") is True

    # 验证运营专员单段匹配权限，且严禁跨斜杠越界放行子资源
    assert e.enforce("user_op@voiceai.com", "/adm/devices", "GET") is True
    assert e.enforce("user_op@voiceai.com", "/adm/devices", "POST") is False
    assert e.enforce("user_op@voiceai.com", "/adm/roles/operator", "PUT") is True
    assert e.enforce("user_op@voiceai.com", "/adm/roles/admin/users", "PUT") is False
    assert e.enforce("user_op@voiceai.com", "/adm/ai/agents/ag_001", "PUT") is True
    assert e.enforce("user_op@voiceai.com", "/adm/ai/agents/ag_001/models", "PUT") is False

    # 验证普通未授权用户拦截
    assert e.enforce("anonymous_user", "/adm/devices", "GET") is False
    assert e.enforce("anonymous_user", "/adm/roles/operator", "PUT") is False


@pytest.mark.asyncio
async def test_asyncpg_adapter_load_and_save():
    """测试 AsyncpgAdapter 的 SQL 交互行为与映射解析"""
    mock_conn = AsyncMock()
    mock_pool = MagicMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    mock_conn.fetch.return_value = [
        {"ptype": "p", "v0": "admin", "v1": "/*", "v2": "*", "v3": None, "v4": None, "v5": None},
        {"ptype": "p", "v0": "auditor", "v1": "/rec/records", "v2": "GET", "v3": None, "v4": None, "v5": None},
        {"ptype": "g", "v0": "0194e432-1a2b-7c8d-9e0f-123456789abc", "v1": "admin", "v2": None, "v3": None, "v4": None, "v5": None},
    ]

    adapter = AsyncpgAdapter(pool=mock_pool)
    import core.security.casbin as casbin_pkg
    model_path = os.path.join(os.path.dirname(casbin_pkg.__file__), "model.conf")
    model = casbin.Model()
    model.load_model(model_path)

    # 1. 验证 load_policy
    await adapter.load_policy(model)
    assert mock_conn.fetch.called
    policies = model.get_policy("p", "p")
    assert len(policies) == 2
    assert ["admin", "/*", "*"] in policies
    assert ["auditor", "/rec/records", "GET"] in policies

    grouping = model.get_policy("g", "g")
    assert len(grouping) == 1
    assert ["0194e432-1a2b-7c8d-9e0f-123456789abc", "admin"] in grouping

    # 2. 验证 add_policy (带幂等 ON CONFLICT DO NOTHING)
    await adapter.add_policy("p", "p", ["manager", "/adm/ai/agents", "GET"])
    mock_conn.execute.assert_called_with(
        "INSERT INTO sys_casbin_rules (ptype, v0, v1, v2, v3, v4, v5) VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING;",
        "p", "manager", "/adm/ai/agents", "GET", None, None, None,
    )

    # 3. 验证 remove_filtered_policy
    await adapter.remove_filtered_policy("p", "p", 0, "manager")
    assert "DELETE FROM sys_casbin_rules WHERE ptype = $1 AND v0 = $2;" in str(mock_conn.execute.call_args)

    # 4. 验证多副本安全护栏：调用全表清空重写的 save_policy 必须立即抛出 RuntimeError
    with pytest.raises(RuntimeError, match="严禁调用全量 save_policy"):
        await adapter.save_policy(model)


@pytest.mark.asyncio
async def test_create_enforcer_isolated_instances():
    """测试 create_enforcer 基于注入连接池构造独立隔离实例（无全局单例污染）"""
    mock_conn = AsyncMock()
    mock_conn.fetch.return_value = []
    mock_pool = MagicMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    enforcer1 = await create_enforcer(mock_pool)
    enforcer2 = await create_enforcer(mock_pool)
    assert enforcer1 is not enforcer2
    assert mock_conn.fetch.call_count == 2
