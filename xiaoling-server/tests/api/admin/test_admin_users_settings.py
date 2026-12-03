# -*- coding: utf-8 -*-
"""
tests/api/admin/test_admin_users_settings.py
系统动态配置增删改查 (支持 Key 重命名)、AI 模型/智能体/MCP 工具治理 与 用户角色授权 CRUD 测试
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.settings.repository import SettingsRepository
from core.utils.util import restore_masked_secrets
from features.admin.service import AdminService
from features.admin.router import router as admin_router
from core.settings.dependencies import get_settings_repo
from features.admin.dependencies import get_admin_service
from core.security.dependencies import check_permissions, get_optional_user
from core.security.jwt import AppUser
from core.ai.agents.dependencies import get_agent_repo
from core.ai.agents.repository import AgentRepository

TEST_ADMIN_UUID = "00000000-0000-0000-0000-000000000001"
TEST_AGENT_1_UUID = "01930000-0000-7000-8000-000000030001"
TEST_AGENT_2_UUID = "01930000-0000-7000-8000-000000030002"
TEST_PROV_1_UUID = "01930000-0000-7000-8000-000000020001"
TEST_PROV_2_UUID = "01930000-0000-7000-8000-000000020002"
TEST_TYPE_LLM_UUID = "01930000-0000-7000-8000-000000010013"
TEST_BRAND_2_UUID = "01930000-0000-7000-8000-000000010002"
TEST_BRAND_5_UUID = "01930000-0000-7000-8000-000000010005"
TEST_DICT_1_UUID = "01930000-0000-7000-8000-000000010001"
TEST_DICT_2_UUID = "01930000-0000-7000-8000-000000010002"
TEST_DICT_3_UUID = "01930000-0000-7000-8000-000000010099"


@pytest.fixture
def mock_agent_repo():
    repo = MagicMock(spec=AgentRepository)
    repo.list_agents = AsyncMock(return_value=(1, [
        {
            "id": TEST_AGENT_1_UUID,
            "agent_code": "agent-1",
            "name": "助理1",
            "welcome_msg": "你好",
            "is_active": True,
            "system_prompt": "You are assistant",
            "models": [],
            "tools": [],
        }
    ]))
    repo.get_agent_with_providers = AsyncMock(return_value={
        "id": TEST_AGENT_1_UUID,
        "agent_code": "agent-1",
        "name": "助理1",
        "is_active": True,
        "system_prompt": "You are assistant",
        "interaction_config": {"welcome_msg": "你好"},
    })
    repo.create_agent = AsyncMock(return_value={
        "id": TEST_AGENT_2_UUID,
        "agent_code": "new-agent",
        "name": "新智能体",
        "welcome_msg": "您好！",
        "is_active": True,
        "system_prompt": "Prompt",
        "models": [],
        "tools": [],
    })
    repo.update_agent = AsyncMock(return_value={
        "id": TEST_AGENT_1_UUID,
        "agent_code": "agent-1",
        "name": "更新后的助理",
        "welcome_msg": "修改后的欢迎语",
        "is_active": False,
        "system_prompt": "Updated",
        "models": [],
        "tools": [],
    })
    repo.delete_agent = AsyncMock(return_value=True)
    repo.list_model_providers = AsyncMock(return_value=(1, [
        {
            "id": TEST_PROV_1_UUID,
            "name": "Azure-gpt-5.6-luna",
            "model_type_id": TEST_TYPE_LLM_UUID,
            "model_type": "llm",
            "model_name": "gpt-5.6-luna",
            "is_local": False,
            "api_url": "https://example.openai.azure.com/openai/v1/",
            "api_key": "sk-secret",
            "config_payload": {},
            "is_active": True,
            "provider_brand_id": TEST_BRAND_5_UUID,
            "brand_name": "Azure",
        }
    ]))
    repo.get_model_provider = AsyncMock(return_value={
        "id": TEST_PROV_1_UUID,
        "name": "Azure-gpt-5.6-luna",
        "model_type_id": TEST_TYPE_LLM_UUID,
        "model_type": "llm",
        "model_name": "gpt-5.6-luna",
        "is_local": False,
        "api_url": "https://example.openai.azure.com/openai/v1/",
        "api_key": "sk-secret",
        "config_payload": {},
        "is_active": True,
        "provider_brand_id": TEST_BRAND_5_UUID,
        "brand_name": "Azure",
    })
    repo.create_model_provider = AsyncMock(return_value={
        "id": TEST_PROV_2_UUID,
        "name": "DeepSeek-V3",
        "model_type_id": TEST_TYPE_LLM_UUID,
        "model_type": "llm",
        "model_name": "deepseek-chat",
        "is_local": False,
        "api_url": "https://api.deepseek.com/v1",
        "api_key": "sk-deepseek",
        "config_payload": {},
        "is_active": True,
        "provider_brand_id": TEST_BRAND_2_UUID,
        "brand_name": "DeepSeek",
    })
    repo.update_model_provider = AsyncMock(return_value={
        "id": TEST_PROV_1_UUID,
        "name": "Azure-gpt-5.6-luna-updated",
        "model_type_id": TEST_TYPE_LLM_UUID,
        "model_type": "llm",
        "model_name": "gpt-5.6-luna",
        "is_local": False,
        "api_url": "https://example.openai.azure.com/openai/v1/",
        "api_key": "sk-secret",
        "config_payload": {},
        "is_active": False,
        "provider_brand_id": TEST_BRAND_5_UUID,
        "brand_name": "Azure",
    })
    repo.delete_model_provider = AsyncMock(return_value=True)
    return repo


@pytest.fixture
def mock_settings_repo():
    repo = MagicMock(spec=SettingsRepository)
    repo.list_settings = AsyncMock(return_value=(1, [
        {"key": "test.key", "value": "test_val", "description": "desc", "is_active": True}
    ]))
    repo.get_setting = AsyncMock(return_value=None)
    repo.upsert_setting = AsyncMock(return_value={
        "key": "new.key", "value": 123, "description": "new desc", "is_active": True
    })
    repo.update_setting_with_key = AsyncMock(return_value={
        "key": "renamed.key", "value": 456, "description": "updated desc", "is_active": False
    })
    repo.delete_setting = AsyncMock(return_value=True)
    repo.list_dict_items = AsyncMock(return_value=(2, [
        {"id": TEST_DICT_1_UUID, "dict_type": "ai_provider_brand", "item_code": "DeepSeek", "is_active": True},
        {"id": TEST_DICT_2_UUID, "dict_type": "ai_provider_brand", "item_code": "OpenAI", "is_active": True},
    ]))
    repo.create_dict_item = AsyncMock(return_value={
        "id": TEST_DICT_3_UUID, "dict_type": "ai_provider_brand", "item_code": "Anthropic", "is_active": True,
    })
    repo.update_dict_item = AsyncMock(return_value={
        "id": TEST_DICT_3_UUID, "dict_type": "ai_provider_brand", "item_code": "Claude", "is_active": False,
    })
    repo.delete_dict_item = AsyncMock(return_value=True)
    return repo


@pytest.fixture
def mock_admin_service():
    service = MagicMock(spec=AdminService)
    service.list_users = AsyncMock(return_value={
        "items": [
            {
                "id": "u-123456",
                "email": "user@example.com",
                "status": "active",
                "roles": ["admin", "user"],
                "created_at": "2026-11-15T10:00:00",
                "last_login_at": None,
            }
        ],
        "page": 1,
        "size": 20,
        "total": 1,
    })
    service.create_user = AsyncMock(return_value={
        "id": "u-789012",
        "email": "newuser@example.com",
        "status": "active",
        "roles": ["user"],
    })
    service.update_user = AsyncMock(return_value={
        "id": "u-123456",
        "email": "user@example.com",
        "status": "disabled",
        "roles": ["admin"],
    })
    return service


@pytest.fixture
def test_app(mock_settings_repo, mock_admin_service, mock_agent_repo):
    from core.exceptions import register_exception_handlers

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(admin_router)

    mock_admin_user = AppUser(id=TEST_ADMIN_UUID, email="admin@voiceai.com", status="active")
    app.dependency_overrides[check_permissions] = lambda: mock_admin_user
    app.dependency_overrides[get_optional_user] = lambda: mock_admin_user
    app.dependency_overrides[get_settings_repo] = lambda: mock_settings_repo
    app.dependency_overrides[get_admin_service] = lambda: mock_admin_service
    app.dependency_overrides[get_agent_repo] = lambda: mock_agent_repo

    return app


def test_settings_crud_endpoints(test_app, mock_settings_repo):
    client = TestClient(test_app)

    # 1. GET /adm/settings
    res = client.get("/adm/settings?page=1&size=20")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["code"] == "OK"
    assert data["data"]["total"] == 1
    assert data["data"]["page"] == 1
    assert data["data"]["size"] == 20
    assert len(data["data"]["items"]) == 1

    # 2. POST /adm/settings
    mock_settings_repo.get_setting.return_value = None
    res = client.post(
        "/adm/settings",
        json={"key": "new.key", "value": 123, "description": "new desc", "is_active": True},
    )
    assert res.status_code == 200
    assert res.json()["data"]["setting"]["key"] == "new.key"
    mock_settings_repo.upsert_setting.assert_awaited_once_with(
        key="new.key",
        value=123,
        description="new desc",
        is_active=True,
        operator_id=TEST_ADMIN_UUID,
    )

    # 3. PUT /adm/settings/{key} with new_key (renaming and changing is_active)
    res = client.put(
        "/adm/settings/old.key",
        json={"new_key": "renamed.key", "value": 456, "description": "updated desc", "is_active": False},
    )
    assert res.status_code == 200
    assert res.json()["data"]["setting"]["key"] == "renamed.key"
    mock_settings_repo.update_setting_with_key.assert_awaited_once_with(
        old_key="old.key",
        new_key="renamed.key",
        value=456,
        description="updated desc",
        is_active=False,
        operator_id=TEST_ADMIN_UUID,
    )

    # 4. DELETE /adm/settings/{key}
    res = client.delete("/adm/settings/renamed.key")
    assert res.status_code == 200
    assert res.json()["data"]["deleted_key"] == "renamed.key"
    mock_settings_repo.delete_setting.assert_awaited_once_with("renamed.key")


def test_user_crud_endpoints(test_app, mock_admin_service):
    client = TestClient(test_app)

    # 1. GET /adm/users
    res = client.get("/adm/users?page=1&size=20&search=user")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["data"]["total"] == 1
    assert data["data"]["items"][0]["email"] == "user@example.com"
    mock_admin_service.list_users.assert_awaited_once_with(page=1, size=20, search="user")

    # 2. POST /adm/users
    res = client.post(
        "/adm/users",
        json={"email": "newuser@example.com", "password": "password123", "roles": ["user"], "status": "active"}
    )
    assert res.status_code == 200
    assert res.json()["data"]["user"]["email"] == "newuser@example.com"
    mock_admin_service.create_user.assert_awaited_once_with(
        email="newuser@example.com",
        password="password123",
        roles=["user"],
        status="active",
        operator_id=TEST_ADMIN_UUID,
    )

    # 3. PUT /adm/users/{user_id}
    res = client.put(
        "/adm/users/u-123456",
        json={"status": "disabled", "roles": ["admin"], "password": "newpassword123"}
    )
    assert res.status_code == 200
    assert res.json()["data"]["user"]["status"] == "disabled"
    mock_admin_service.update_user.assert_awaited_once_with(
        user_id="u-123456",
        status="disabled",
        roles=["admin"],
        password="newpassword123",
        operator_id=TEST_ADMIN_UUID,
    )

    # 4. DELETE /adm/users/{user_id} 不应存在 (返回 405)
    res = client.delete("/adm/users/u-123456")
    assert res.status_code == 405


def test_admin_ai_agents_crud(test_app, mock_agent_repo):
    client = TestClient(test_app)

    # 1. GET /adm/ai/agents
    res = client.get("/adm/ai/agents?page=1&size=20")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["data"]["total"] == 1
    assert len(data["data"]["items"]) == 1
    assert data["data"]["items"][0]["is_active"] is True
    mock_agent_repo.list_agents.assert_awaited_once_with(
        page=1, size=20, search=None, active_only=False
    )

    # 2. POST /adm/ai/agents (新建智能体基础信息；模型与 MCP 工具通过独立子资源穿梭框挂载)
    create_payload = {
        "agent_code": "new-agent",
        "name": "新智能体",
        "system_prompt": "Prompt",
        "welcome_msg": "您好！",
        "is_active": True,
    }
    res = client.post("/adm/ai/agents", json=create_payload)
    assert res.status_code == 200
    created = res.json()
    assert created["success"] is True
    assert created["data"]["agent"]["agent_code"] == "new-agent"
    assert created["data"]["agent"]["is_active"] is True
    mock_agent_repo.create_agent.assert_awaited_once()

    # 2.1 验证 extra="forbid" 严格拒绝未知/已废弃冗余字段
    res_extra = client.post(
        "/adm/ai/agents",
        json={**create_payload, "unknown_legacy_field": 123},
    )
    assert res_extra.status_code == 422

    # 3. PUT /adm/ai/agents/{agent_id} (更新智能体与 is_active 状态)
    update_payload = {
        "name": "更新后的助理",
        "is_active": False,
        "welcome_msg": "修改后的欢迎语",
    }
    res = client.put(f"/adm/ai/agents/{TEST_AGENT_1_UUID}", json=update_payload)
    assert res.status_code == 200
    updated = res.json()
    assert updated["success"] is True
    assert updated["data"]["agent"]["is_active"] is False
    mock_agent_repo.update_agent.assert_awaited_once()

    # 4. DELETE /adm/ai/agents/{agent_id} (删除智能体)
    res = client.delete(f"/adm/ai/agents/{TEST_AGENT_1_UUID}")
    assert res.status_code == 200
    deleted = res.json()
    assert deleted["success"] is True
    assert deleted["data"]["agent_id"] == TEST_AGENT_1_UUID
    mock_agent_repo.delete_agent.assert_awaited_once_with(agent_id=TEST_AGENT_1_UUID)

    # 4.1 强拦截测试: 当智能体正在被设备使用或为默认智能体时，返回 400
    mock_agent_repo.delete_agent = AsyncMock(
        side_effect=ValueError("无法删除智能体 [助理1]: 正在被 2 台硬件设备绑定使用中")
    )
    res_blocked = client.delete(f"/adm/ai/agents/{TEST_AGENT_1_UUID}")
    assert res_blocked.status_code == 400
    err_body = res_blocked.json()
    assert err_body["success"] is False
    assert err_body["code"] == "BAD_REQUEST"
    assert "正在被 2 台硬件设备绑定使用中" in err_body["message"]
    mock_agent_repo.delete_agent = AsyncMock(return_value=True)


def test_admin_dict_items_crud(test_app, mock_settings_repo):
    client = TestClient(test_app)

    # 1. GET /adm/dict/items?type=ai_provider_brand
    res = client.get("/adm/dict/items?type=ai_provider_brand&active_only=true&page=1&size=20")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["data"]["total"] == 2
    assert len(data["data"]["items"]) == 2
    assert data["data"]["items"][0]["item_code"] == "DeepSeek"
    mock_settings_repo.list_dict_items.assert_awaited_once_with(
        dict_type="ai_provider_brand", active_only=True, search=None, page=1, size=20
    )

    # 2. POST /adm/dict/items (新增字典项)
    res = client.post("/adm/dict/items", json={
        "dict_type": "ai_provider_brand",
        "item_code": "Anthropic",
        "is_active": True,
    })
    assert res.status_code == 200
    created = res.json()
    assert created["success"] is True
    assert created["data"]["item"]["item_code"] == "Anthropic"
    mock_settings_repo.create_dict_item.assert_awaited_once_with(
        dict_type="ai_provider_brand",
        item_code="Anthropic",
        is_active=True,
        operator_id=TEST_ADMIN_UUID,
    )

    # 3. PUT /adm/dict/items/{item_id} (修改字典项)
    res = client.put(f"/adm/dict/items/{TEST_DICT_3_UUID}", json={
        "item_code": "Claude",
        "is_active": False,
    })
    assert res.status_code == 200
    updated = res.json()
    assert updated["success"] is True
    assert updated["data"]["item"]["item_code"] == "Claude"
    assert updated["data"]["item"]["is_active"] is False
    mock_settings_repo.update_dict_item.assert_awaited_once_with(
        item_id=TEST_DICT_3_UUID,
        item_code="Claude",
        is_active=False,
        operator_id=TEST_ADMIN_UUID,
    )

    # 4. DELETE /adm/dict/items/{item_id} (删除字典项)
    res = client.delete(f"/adm/dict/items/{TEST_DICT_3_UUID}")
    assert res.status_code == 200
    deleted = res.json()
    assert deleted["success"] is True
    assert deleted["data"]["item_id"] == TEST_DICT_3_UUID
    mock_settings_repo.delete_dict_item.assert_awaited_once_with(item_id=TEST_DICT_3_UUID)

    # 5. 已清理的无消费端点 GET /adm/dict/types 返回 404
    assert client.get("/adm/dict/types").status_code == 404


def test_admin_providers_crud(test_app, mock_agent_repo):
    client = TestClient(test_app)

    # 1. GET /adm/ai/providers
    res = client.get(f"/adm/ai/providers?model_type_id={TEST_TYPE_LLM_UUID}&active_only=false&page=1&size=20")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["data"]["total"] == 1
    assert len(data["data"]["items"]) == 1
    assert data["data"]["items"][0]["name"] == "Azure-gpt-5.6-luna"
    mock_agent_repo.list_model_providers.assert_awaited_once_with(
        model_type_id=TEST_TYPE_LLM_UUID, active_only=False, search=None, page=1, size=20
    )

    # 2. POST /adm/ai/providers (新建服务商)
    create_payload = {
        "name": "DeepSeek-V3",
        "model_type_id": TEST_TYPE_LLM_UUID,
        "model_name": "deepseek-chat",
        "is_local": False,
        "api_url": "https://api.deepseek.com/v1",
        "api_key": "sk-deepseek",
        "is_active": True,
        "provider_brand_id": TEST_BRAND_2_UUID,
    }
    res = client.post("/adm/ai/providers", json=create_payload)
    assert res.status_code == 200
    created = res.json()
    assert created["success"] is True
    assert created["data"]["provider"]["name"] == "DeepSeek-V3"
    mock_agent_repo.create_model_provider.assert_awaited_once()

    # 3. PUT /adm/ai/providers/{provider_id} (修改服务商)
    update_payload = {
        "name": "Azure-gpt-5.6-luna-updated",
        "is_active": False,
    }
    res = client.put(f"/adm/ai/providers/{TEST_PROV_1_UUID}", json=update_payload)
    assert res.status_code == 200
    updated = res.json()
    assert updated["success"] is True
    assert updated["data"]["provider"]["is_active"] is False
    mock_agent_repo.update_model_provider.assert_awaited_once()

    # 4. DELETE /adm/ai/providers/{provider_id} (删除服务商成功)
    res = client.delete(f"/adm/ai/providers/{TEST_PROV_1_UUID}")
    assert res.status_code == 200
    deleted = res.json()
    assert deleted["success"] is True
    assert deleted["data"]["provider_id"] == TEST_PROV_1_UUID
    mock_agent_repo.delete_model_provider.assert_awaited_once_with(provider_id=TEST_PROV_1_UUID)


def test_admin_providers_delete_in_use_forbidden(test_app, mock_agent_repo):
    client = TestClient(test_app)

    mock_agent_repo.delete_model_provider.side_effect = ValueError(
        "无法删除该模型提供商: 正在被智能体 [小智助理, 英语教练] 引用使用中，请先在智能体配置中解除绑定。"
    )

    res = client.delete(f"/adm/ai/providers/{TEST_PROV_1_UUID}")
    assert res.status_code == 400
    body = res.json()
    assert body["success"] is False
    assert body["code"] == "BAD_REQUEST"
    assert "正在被智能体 [小智助理, 英语教练] 引用使用中" in body["message"]


def test_task_1536_admin_contract_governance(test_app, mock_settings_repo):
    """验证管理端 API 契约收敛：局部更新配置、绑定码透传参数、移除重叠路由与智能体精简视图"""
    from features.device.dependencies import get_device_registry

    mock_registry = MagicMock()
    mock_registry.bind_by_code = AsyncMock(
        return_value={
            "device_id": "AA:BB:CC:00:11:22",
            "name": "会议室音箱",
            "client_id": "xiaoling-esp32",
            "agent_id": TEST_AGENT_1_UUID,
            "is_active": False,
        }
    )
    mock_registry.reassign_devices = AsyncMock(return_value=3)
    mock_registry.transfer_agent_devices = AsyncMock(return_value=5)
    test_app.dependency_overrides[get_device_registry] = lambda: mock_registry

    client = TestClient(test_app)

    # 1. PUT /adm/settings/{key} 支持不传 value 仅切换 is_active
    res_partial = client.put("/adm/settings/some.key", json={"is_active": False})
    assert res_partial.status_code == 200
    mock_settings_repo.update_setting_with_key.assert_awaited_with(
        old_key="some.key",
        new_key="some.key",
        value=None,
        description=None,
        is_active=False,
        operator_id=TEST_ADMIN_UUID,
    )

    # 2. POST /adm/devices/bind 同时缺失 bind_code 与 device_id 时由 @model_validator 拦截 (422)
    res_bind_empty = client.post("/adm/devices/bind", json={"agent_id": TEST_AGENT_1_UUID, "name": "test"})
    assert res_bind_empty.status_code == 422

    # 3. POST /adm/devices/bind 传 bind_code 时不再静默丢弃 is_active 与 client_id
    res_bind_code = client.post(
        "/adm/devices/bind",
        json={
            "bind_code": "123456",
            "name": "会议室音箱",
            "agent_id": TEST_AGENT_1_UUID,
            "is_active": False,
            "client_id": "xiaoling-esp32",
        },
    )
    assert res_bind_code.status_code == 200
    mock_registry.bind_by_code.assert_awaited_once_with(
        "123456",
        name="会议室音箱",
        agent_id=TEST_AGENT_1_UUID,
        is_active=False,
        client_id="xiaoling-esp32",
        operator_id=TEST_ADMIN_UUID,
    )

    # 4. POST /adm/devices/reassign 与 /transfer-agent 响应 data 仅含 count
    res_reassign = client.post(
        "/adm/devices/reassign",
        json={"device_ids": ["D1", "D2", "D3"], "target_agent_id": TEST_AGENT_2_UUID},
    )
    assert res_reassign.status_code == 200
    assert res_reassign.json()["data"] == {"count": 3}

    res_transfer = client.post(
        "/adm/devices/transfer-agent",
        json={"source_agent_id": TEST_AGENT_1_UUID, "target_agent_id": TEST_AGENT_2_UUID},
    )
    assert res_transfer.status_code == 200
    assert res_transfer.json()["data"] == {"count": 5}

    # 5. 已下线的重叠路由 PUT /adm/ai/agents/{id}/slots 不存在
    res_slots = client.put(f"/adm/ai/agents/{TEST_AGENT_1_UUID}/slots", json={"slots": {"llm": TEST_PROV_1_UUID}})
    assert res_slots.status_code in (404, 405)

    # 6. AgentRepository._format_admin_agent_row 严格输出精简契约字段，不含冗余同义键
    test_aid_10 = "01930000-0000-7000-8000-000000030010"
    test_pid_5 = "01930000-0000-7000-8000-000000020005"
    formatted = AgentRepository._format_admin_agent_row(
        {
            "id": test_aid_10,
            "agent_code": "test-agent",
            "name": "测试智能体",
            "system_prompt": "sys",
            "interaction_config": '{"welcome_msg": "hi"}',
            "is_active": True,
        },
        bound_models=[
            {
                "provider_id": test_pid_5,
                "name": "Azure-GPT",
                "is_local": False,
                "model_type": "llm",
                "model_name": "gpt-5.6-luna",
                "is_active": True,
                "is_default": True,
            }
        ],
    )
    assert formatted["id"] == test_aid_10
    assert formatted["name"] == "测试智能体"
    assert formatted["welcome_msg"] == "hi"
    assert formatted["models"][0]["provider_id"] == test_pid_5
    assert "provider_ids" not in formatted
    assert "tool_ids" not in formatted
    assert "interaction_config" not in formatted
    assert "slots" not in formatted
    assert "agent_id" not in formatted


def test_sec01_providers_and_settings_secret_masking_and_restore(test_app, mock_agent_repo, mock_settings_repo):
    """
    安全回归 (SEC-01)：
      1. GET /adm/ai/providers 与 GET /adm/settings 掩码敏感密钥，保留普通数值字段；
      2. restore_masked_secrets 从现有记录回填 '***' 为真实密钥；
      3. 系统核心配置键（如 websocket.endpoint）禁止物理删除或重命名。
    """
    client = TestClient(test_app)
    prov_11_uuid = "01930000-0000-7000-8000-000000020011"
    existing_cfg = {
        "api_key": "real_azure_key_secret",
        "subscription_key": "real_tts_sub_key",
        "max_completion_tokens": 500,
        "temperature": 0.7,
    }

    mock_agent_repo.list_model_providers = AsyncMock(
        return_value=(
            1,
            [
                {
                    "id": prov_11_uuid,
                    "name": "Azure-Full",
                    "model_type_id": TEST_TYPE_LLM_UUID,
                    "model_type": "llm",
                    "model_name": "gpt-5.6-luna",
                    "is_local": False,
                    "api_url": "https://example.openai.azure.com/openai/v1/",
                    "api_key": "sk-top-secret",
                    "is_active": True,
                    "config_payload": existing_cfg,
                }
            ],
        )
    )
    res_prov = client.get("/adm/ai/providers?page=1&size=20")
    assert res_prov.status_code == 200
    prov_item = res_prov.json()["data"]["items"][0]
    assert prov_item["api_key"] == "***"
    prov_cfg = prov_item["config_payload"]
    assert prov_cfg["api_key"] == "***"
    assert prov_cfg["subscription_key"] == "***"
    assert prov_cfg["max_completion_tokens"] == 500
    assert prov_cfg["temperature"] == 0.7

    mock_agent_repo.update_model_provider = AsyncMock(
        side_effect=lambda **kwargs: {
            "id": kwargs["provider_id"],
            "name": "Azure-Full",
            "model_type_id": TEST_TYPE_LLM_UUID,
            "model_type": "llm",
            "model_name": "gpt-5.6-luna",
            "is_local": False,
            "api_url": "https://example.openai.azure.com/openai/v1/",
            "api_key": "sk-top-secret",
            "is_active": True,
            "config_payload": restore_masked_secrets(kwargs["config_payload"], existing_cfg),
        }
    )
    res_put_prov = client.put(
        f"/adm/ai/providers/{prov_11_uuid}",
        json={
            "api_key": "***",
            "config_payload": {
                "api_key": "***",
                "subscription_key": "new_sub_key_999",
                "max_completion_tokens": 800,
                "temperature": 0.3,
            },
        },
    )
    assert res_put_prov.status_code == 200
    # 路由层对 '***' api_key 自动转为 None，交由仓储保留原密钥；响应依然脱敏
    assert mock_agent_repo.update_model_provider.await_args.kwargs["api_key"] is None
    assert res_put_prov.json()["data"]["provider"]["api_key"] == "***"
    assert res_put_prov.json()["data"]["provider"]["config_payload"]["api_key"] == "***"
    assert res_put_prov.json()["data"]["provider"]["config_payload"]["subscription_key"] == "***"

    # 验证 restore_masked_secrets 函数本身准确恢复 '***'
    restored = restore_masked_secrets(
        {"api_key": "***", "subscription_key": "new_sub_key_999", "max_completion_tokens": 800},
        existing_cfg,
    )
    assert restored["api_key"] == "real_azure_key_secret"
    assert restored["subscription_key"] == "new_sub_key_999"
    assert restored["max_completion_tokens"] == 800

    # 系统设置列表脱敏 + 核心键防删/防重命名保护
    mock_settings_repo.list_settings = AsyncMock(
        return_value=(
            2,
            [
                {
                    "key": "azure.client_secret",
                    "value": "oh18Q_super_secret",
                    "description": "Entra Secret",
                    "is_active": True,
                },
                {
                    "key": "notify.webhook.config",
                    "value": {
                        "app_id": "xiaozhi-01",
                        "app_secret": "real_prod_key",
                        "callback_token": "real_cb_tok",
                    },
                    "description": "webhook",
                    "is_active": True,
                },
            ],
        )
    )
    res_set = client.get("/adm/settings?page=1&size=20")
    assert res_set.status_code == 200
    s_items = {it["key"]: it["value"] for it in res_set.json()["data"]["items"]}
    assert s_items["azure.client_secret"] == "***"
    assert s_items["notify.webhook.config"]["app_id"] == "xiaozhi-01"
    assert s_items["notify.webhook.config"]["app_secret"] == "***"
    assert s_items["notify.webhook.config"]["callback_token"] == "***"

    assert client.delete("/adm/settings/websocket.endpoint").status_code == 400
    assert (
        client.put(
            "/adm/settings/websocket.endpoint",
            json={"new_key": "websocket.hacked", "value": "wss://x"},
        ).status_code
        == 400
    )


def test_role_users_transfer_and_user_status_filter(test_app, mock_admin_service):
    """验证角色关联用户穿梭框读写接口 (/adm/roles/{role_code}/users) 与用户状态筛选"""
    client = TestClient(test_app)

    res_status = client.get("/adm/users?page=1&size=20&status=disabled")
    assert res_status.status_code == 200
    mock_admin_service.list_users.assert_awaited_with(
        page=1, size=20, search=None, status="disabled"
    )

    mock_admin_service.list_role_users = AsyncMock(
        return_value={
            "role_code": "operator",
            "assigned_user_ids": ["u-1"],
            "users": [
                {"id": "u-1", "email": "op1@example.com", "status": "active"},
                {"id": "u-2", "email": "op2@example.com", "status": "active"},
            ],
        }
    )
    res_get_ru = client.get("/adm/roles/operator/users")
    assert res_get_ru.status_code == 200
    assert res_get_ru.json()["data"]["assigned_user_ids"] == ["u-1"]
    assert len(res_get_ru.json()["data"]["users"]) == 2

    mock_admin_service.update_role_users = AsyncMock(
        return_value={"role_code": "operator", "user_count": 2}
    )
    res_put_ru = client.put(
        "/adm/roles/operator/users",
        json={"user_ids": ["u-1", "u-2"]},
    )
    assert res_put_ru.status_code == 200
    assert res_put_ru.json()["data"]["user_count"] == 2
    mock_admin_service.update_role_users.assert_awaited_once_with(
        role_code="operator",
        user_ids=["u-1", "u-2"],
        operator_id=TEST_ADMIN_UUID,
    )

    mock_admin_service.update_role_users = AsyncMock(
        side_effect=ValueError("安全保护：禁止移除当前登录管理员自身的 admin 核心权限")
    )
    res_self_lock = client.put("/adm/roles/admin/users", json={"user_ids": []})
    assert res_self_lock.status_code == 400
    assert "安全保护" in res_self_lock.json()["message"]


def test_cloud_local_dual_mode_providers_and_agent_models(test_app, mock_agent_repo):
    """验证云端/本地双态模型配置、测试连接接口、顶层 api_key 掩码及智能体关联模型穿梭框接口"""
    client = TestClient(test_app)
    type_llm_uuid = "01930000-0000-7000-8000-000000010011"
    type_vad_uuid = "01930000-0000-7000-8000-000000010014"
    proto_openai_uuid = "01930000-0000-7000-8000-000000010021"

    mock_agent_repo.list_model_providers = AsyncMock(
        return_value=(
            2,
            [
                {
                    "id": TEST_PROV_1_UUID,
                    "name": "Azure-GPT",
                    "model_type_id": type_llm_uuid,
                    "model_type": "llm",
                    "provider_brand_id": TEST_BRAND_5_UUID,
                    "brand_name": "Azure",
                    "api_protocol_id": proto_openai_uuid,
                    "api_protocol": "OpenAI",
                    "model_name": "gpt-5.6-luna",
                    "is_local": False,
                    "api_url": "https://example.openai.azure.com/openai/v1/",
                    "api_key": "sk-real-secret",
                    "config_payload": {"max_completion_tokens": 500},
                    "is_active": True,
                },
                {
                    "id": TEST_PROV_2_UUID,
                    "name": "SileroVAD",
                    "model_type_id": type_vad_uuid,
                    "model_type": "vad",
                    "provider_brand_id": None,
                    "brand_name": None,
                    "api_protocol_id": None,
                    "api_protocol": None,
                    "model_name": "SileroVAD",
                    "is_local": True,
                    "api_url": "",
                    "api_key": "",
                    "config_payload": {"threshold": 0.5},
                    "is_active": True,
                },
            ],
        )
    )
    res_list = client.get(f"/adm/ai/providers?model_type_id={type_llm_uuid}&page=1&size=20")
    assert res_list.status_code == 200
    items = res_list.json()["data"]["items"]
    assert items[0]["api_key"] == "***"
    assert "driver_name" not in items[0]
    assert items[1]["is_local"] is True
    assert items[1]["api_key"] == ""

    mock_agent_repo.create_model_provider = AsyncMock(
        return_value={
            "id": TEST_PROV_2_UUID,
            "name": "SileroVAD",
            "model_type_id": type_vad_uuid,
            "model_type": "vad",
            "model_name": "SileroVAD",
            "is_local": True,
            "api_url": "",
            "api_key": "",
            "config_payload": {"threshold": 0.5},
            "is_active": True,
        }
    )
    res_create_local = client.post(
        "/adm/ai/providers",
        json={
            "name": "SileroVAD",
            "is_local": True,
            "model_type_id": type_vad_uuid,
            "is_active": True,
            "config_payload": {"threshold": 0.5},
        },
    )
    assert res_create_local.status_code == 200
    assert res_create_local.json()["data"]["provider"]["is_local"] is True

    mock_agent_repo.test_model_provider_connection = AsyncMock(
        return_value={"ok": True, "latency_ms": 128, "detail": "OpenAI 兼容接口连通正常"}
    )
    res_test = client.post(
        "/adm/ai/providers/test",
        json={
            "is_local": False,
            "model_type_id": type_llm_uuid,
            "provider_brand_id": TEST_BRAND_5_UUID,
            "api_protocol_id": proto_openai_uuid,
            "model_name": "gpt-5.6-luna",
            "api_url": "https://example.openai.azure.com/openai/v1/",
            "api_key": "sk-test",
        },
    )
    assert res_test.status_code == 200
    assert res_test.json()["data"]["ok"] is True
    assert res_test.json()["data"]["latency_ms"] == 128

    mock_agent_repo.update_agent_models = AsyncMock(
        return_value={
            "id": TEST_AGENT_1_UUID,
            "agent_code": "agent-1",
            "name": "助理1",
            "welcome_msg": "",
            "is_active": True,
            "system_prompt": "You are assistant",
            "models": [
                {
                    "provider_id": TEST_PROV_1_UUID,
                    "name": "Azure-GPT",
                    "is_local": False,
                    "model_type_id": type_llm_uuid,
                    "model_type": "llm",
                    "provider_brand_id": TEST_BRAND_5_UUID,
                    "brand_name": "Azure",
                    "api_protocol_id": proto_openai_uuid,
                    "api_protocol": "OpenAI",
                    "model_name": "gpt-5.6-luna",
                    "is_active": True,
                    "is_default": True,
                },
                {
                    "provider_id": TEST_PROV_2_UUID,
                    "name": "SileroVAD",
                    "is_local": True,
                    "model_type_id": type_vad_uuid,
                    "model_type": "vad",
                    "provider_brand_id": None,
                    "brand_name": None,
                    "api_protocol_id": None,
                    "api_protocol": None,
                    "model_name": "SileroVAD",
                    "is_active": True,
                    "is_default": True,
                },
            ],
            "tools": [],
        }
    )
    res_models = client.put(
        f"/adm/ai/agents/{TEST_AGENT_1_UUID}/models",
        json={
            "models": [
                {"provider_id": TEST_PROV_1_UUID, "is_default": True},
                {"provider_id": TEST_PROV_2_UUID, "is_default": True},
            ]
        },
    )
    assert res_models.status_code == 200
    agent_data = res_models.json()["data"]["agent"]
    assert len(agent_data["models"]) == 2
    assert "slots" not in agent_data
    assert "provider_ids" not in agent_data
    assert [m["provider_id"] for m in agent_data["models"]] == [TEST_PROV_1_UUID, TEST_PROV_2_UUID]


def test_admin_mcp_tools_crud_and_agent_tool_bindings(test_app, mock_agent_repo):
    client = TestClient(test_app)
    tool_1_uuid = "019c0000-0000-7000-8000-000000000801"
    tool_2_uuid = "019c0000-0000-7000-8000-000000000802"

    mock_agent_repo.list_mcp_tools = AsyncMock(
        return_value=(
            2,
            [
                {
                    "id": tool_1_uuid,
                    "name": "tavily",
                    "transport": "streamable-http",
                    "endpoint_url": "https://mcp.tavily.com/mcp",
                    "auth_token": "tvly-secret",
                    "config_payload": {"timeout": 30},
                    "is_active": True,
                },
                {
                    "id": tool_2_uuid,
                    "name": "weather_mcp",
                    "transport": "streamable-http",
                    "endpoint_url": "https://weather.example.com/mcp",
                    "auth_token": "",
                    "config_payload": {},
                    "is_active": True,
                },
            ],
        )
    )
    res_list = client.get("/adm/ai/mcp-tools?page=1&size=20")
    assert res_list.status_code == 200
    items = res_list.json()["data"]["items"]
    assert len(items) == 2
    assert items[0]["auth_token"] == "***"
    assert items[1]["auth_token"] == ""

    mock_agent_repo.create_mcp_tool = AsyncMock(
        return_value={
            "id": tool_1_uuid,
            "name": "tavily",
            "transport": "streamable-http",
            "endpoint_url": "https://mcp.tavily.com/mcp",
            "auth_token": "tvly-secret",
            "config_payload": {"timeout": 30},
            "is_active": True,
        }
    )
    res_create = client.post(
        "/adm/ai/mcp-tools",
        json={
            "name": "tavily",
            "transport": "streamable-http",
            "endpoint_url": "https://mcp.tavily.com/mcp",
            "auth_token": "tvly-secret",
            "config_payload": {"timeout": 30},
            "is_active": True,
        },
    )
    assert res_create.status_code == 200
    assert res_create.json()["data"]["tool"]["auth_token"] == "***"

    mock_agent_repo.test_mcp_tool_connection = AsyncMock(
        return_value={
            "ok": True,
            "latency_ms": 88,
            "detail": "MCP 握手成功 (streamable-http)，共发现 2 个工具: [search, extract]",
        }
    )
    res_test = client.post(
        "/adm/ai/mcp-tools/test",
        json={
            "tool_id": tool_1_uuid,
            "transport": "streamable-http",
            "endpoint_url": "https://mcp.tavily.com/mcp",
            "auth_token": "***",
            "config_payload": {"timeout": 30},
        },
    )
    assert res_test.status_code == 200
    assert res_test.json()["data"]["ok"] is True

    mock_agent_repo.update_agent_tools = AsyncMock(
        return_value={
            "id": TEST_AGENT_1_UUID,
            "agent_code": "agent-1",
            "name": "助理1",
            "welcome_msg": "",
            "is_active": True,
            "system_prompt": "You are assistant",
            "models": [],
            "tools": [
                {
                    "tool_id": tool_1_uuid,
                    "name": "tavily",
                    "transport": "streamable-http",
                },
                {
                    "tool_id": tool_2_uuid,
                    "name": "weather_mcp",
                    "transport": "streamable-http",
                },
            ],
        }
    )
    res_bind = client.put(
        f"/adm/ai/agents/{TEST_AGENT_1_UUID}/tools",
        json={"tool_ids": [tool_1_uuid, tool_2_uuid]},
    )
    assert res_bind.status_code == 200
    bound_agent = res_bind.json()["data"]["agent"]
    assert "tool_ids" not in bound_agent
    assert [t["tool_id"] for t in bound_agent["tools"]] == [tool_1_uuid, tool_2_uuid]


def test_admin_provider_agents_binding(test_app, mock_agent_repo):
    """验证模型配置反向关联智能体接口 (PUT /adm/ai/providers/{provider_id}/agents)"""
    client = TestClient(test_app)
    mock_agent_repo.update_provider_agents = AsyncMock(
        return_value={
            "id": TEST_PROV_1_UUID,
            "name": "DeepSeek 主模型",
            "model_type_id": TEST_TYPE_LLM_UUID,
            "model_type": "llm",
            "provider_brand_id": TEST_BRAND_2_UUID,
            "brand_name": "DeepSeek",
            "api_protocol_id": "01930000-0000-7000-8000-000000010021",
            "api_protocol": "OpenAI",
            "model_name": "deepseek-chat",
            "is_local": False,
            "api_url": "https://api.deepseek.com/v1",
            "api_key": "sk-secret",
            "config_payload": {},
            "is_active": True,
            "agents": [
                {
                    "agent_id": TEST_AGENT_1_UUID,
                    "agent_code": "agent-1",
                    "name": "助理1",
                    "is_active": True,
                }
            ],
        }
    )

    res = client.put(
        f"/adm/ai/providers/{TEST_PROV_1_UUID}/agents",
        json={"agent_ids": [TEST_AGENT_1_UUID]},
    )
    assert res.status_code == 200
    prov = res.json()["data"]["provider"]
    assert prov["api_key"] == "***"
    assert len(prov["agents"]) == 1
    assert prov["agents"][0]["agent_id"] == TEST_AGENT_1_UUID
    mock_agent_repo.update_provider_agents.assert_awaited_once_with(
        provider_id=TEST_PROV_1_UUID,
        agent_ids=[TEST_AGENT_1_UUID],
        operator_id=TEST_ADMIN_UUID,
    )


def test_admin_mcp_tool_agents_binding(test_app, mock_agent_repo):
    """验证 MCP 工具库反向关联智能体接口 (PUT /adm/ai/mcp-tools/{tool_id}/agents)"""
    client = TestClient(test_app)
    tool_uuid = "01930000-0000-7000-8000-000000050001"
    mock_agent_repo.update_mcp_tool_agents = AsyncMock(
        return_value={
            "id": tool_uuid,
            "name": "tavily",
            "transport": "streamable-http",
            "endpoint_url": "https://mcp.tavily.com/mcp",
            "auth_token": "tvly-secret",
            "config_payload": {},
            "is_active": True,
            "agents": [
                {
                    "agent_id": TEST_AGENT_1_UUID,
                    "agent_code": "agent-1",
                    "name": "助理1",
                    "is_active": True,
                }
            ],
        }
    )

    res = client.put(
        f"/adm/ai/mcp-tools/{tool_uuid}/agents",
        json={"agent_ids": [TEST_AGENT_1_UUID]},
    )
    assert res.status_code == 200
    tool = res.json()["data"]["tool"]
    assert tool["auth_token"] == "***"
    assert len(tool["agents"]) == 1
    assert tool["agents"][0]["agent_id"] == TEST_AGENT_1_UUID
    mock_agent_repo.update_mcp_tool_agents.assert_awaited_once_with(
        tool_id=tool_uuid,
        agent_ids=[TEST_AGENT_1_UUID],
        operator_id=TEST_ADMIN_UUID,
    )
