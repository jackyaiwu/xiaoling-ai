# -*- coding: utf-8 -*-
"""
tests/integration/admin/test_casbin_rbac.py
Casbin RBAC 细粒度权限控制全链路测试（纯构造器依赖注入 + dependency_overrides）
"""

import os
import uuid
import casbin
import pytest
from unittest.mock import AsyncMock, MagicMock
from casbin.persist.adapters.asyncio import AsyncFileAdapter
from fastapi import FastAPI, HTTPException, status
from fastapi.testclient import TestClient

from core.security.dependencies import check_permissions
from core.security.jwt import AppUser
from features.admin.dependencies import get_admin_service
from features.admin.repository import AdminRepository
from features.admin.service import AdminService, extract_controlled_endpoints
from features.user.repository import UserRepository


@pytest.mark.asyncio
async def test_sync_api_endpoints_extraction():
    """测试从 FastAPI 应用中正确提取受控 HTTP 端点 (/adm/*, /usr/*) 与通配路径"""
    test_app = FastAPI()

    @test_app.get("/adm/devices", summary="查看设备", tags=["Admin"])
    def get_devices():
        return []

    @test_app.delete("/adm/devices/{device_id}", summary="删除设备", tags=["Admin"])
    def del_device(device_id: str):
        return {}

    @test_app.get("/usr/me", summary="查询个人信息", tags=["User"])
    def get_me():
        return {}

    @test_app.post("/usr/logout", summary="退出登录", tags=["User"])
    def post_logout():
        return {}

    @test_app.put("/usr/legacy", summary="旧版废弃接口", tags=["User"], deprecated=True)
    def put_deprecated():
        return {}

    @test_app.get("/pbl/health")
    def health():
        return "OK"

    @test_app.get("/dev/ota")
    def ota():
        return {}

    mock_conn = AsyncMock()
    mock_conn.fetch.side_effect = [
        [{"id": 101}],  # migrated legacy * rules -> :param
        [{"endpoint": "/adm/old", "action": "GET"}],  # stale endpoints removed
        [{"id": 202}],  # stale casbin p rules removed
    ]
    mock_pool = MagicMock()
    mock_pool.acquire.return_value.__aenter__.return_value = mock_conn

    admin_repo = AdminRepository(mock_pool)
    user_repo = UserRepository(mock_pool)
    mock_enforcer = MagicMock()
    mock_enforcer.load_policy = AsyncMock()
    service = AdminService(repo=admin_repo, user_repo=user_repo, enforcer=mock_enforcer)

    extracted = extract_controlled_endpoints(test_app)
    assert len(extracted) > 0

    count = await service.sync_api_endpoints(test_app)
    assert count == len(extracted)
    assert mock_conn.executemany.called
    mock_enforcer.load_policy.assert_awaited_once()

    call_args = mock_conn.executemany.call_args[0]
    records = call_args[1]
    endpoints = [(r[1], r[2]) for r in records]

    assert ("/adm/devices", "GET") in endpoints
    assert ("/adm/devices/:device_id", "DELETE") in endpoints
    assert ("/adm/*", "*") in endpoints
    assert ("/usr/*", "*") in endpoints
    assert ("/usr/me", "GET") in endpoints
    assert ("/usr/logout", "POST") not in endpoints
    assert ("/usr/legacy", "PUT") not in endpoints
    assert ("/pbl/health", "GET") not in endpoints
    assert ("/dev/ota", "GET") not in endpoints


@pytest.mark.asyncio
async def test_check_permissions_allow_and_deny():
    """测试 HTTP 请求依据注入的 Casbin enforcer 鉴权通过与 403 阻断"""
    mock_enforcer = MagicMock()
    mock_enforcer.enforce.return_value = True

    mock_request = MagicMock()
    mock_request.method = "GET"
    mock_request.url.path = "/adm/devices"

    user = AppUser(id=str(uuid.uuid4()), email="admin@voiceai.com", status="active")
    result_user = await check_permissions(mock_request, user=user, enforcer=mock_enforcer)
    assert result_user.email == "admin@voiceai.com"
    mock_enforcer.enforce.assert_called_with(str(user.id), "/adm/devices", "GET")

    # 场景 2: 无权限 (触发 403)
    mock_enforcer.enforce.return_value = False
    mock_request.method = "DELETE"
    mock_request.url.path = "/adm/devices/dev_001"

    normal_user = AppUser(id=str(uuid.uuid4()), email="user@voiceai.com", status="active")
    with pytest.raises(HTTPException) as exc_info:
        await check_permissions(mock_request, user=normal_user, enforcer=mock_enforcer)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "无访问权限" in exc_info.value.detail


@pytest.mark.asyncio
async def test_role_crud_service():
    """测试角色的创建、查询、更新、分配与删除 (包括内置角色防删保护与批量策略写入)"""
    mock_enforcer = MagicMock()
    mock_enforcer.get_filtered_policy.return_value = []
    mock_enforcer.has_policy.return_value = False
    mock_enforcer.add_policy = AsyncMock()
    mock_enforcer.add_policies = AsyncMock()
    mock_enforcer.remove_filtered_policy = AsyncMock()
    mock_enforcer.remove_filtered_grouping_policy = AsyncMock()
    mock_enforcer.delete_roles_for_user = AsyncMock()
    mock_enforcer.add_role_for_user = AsyncMock()
    mock_enforcer.get_roles_for_user = AsyncMock(return_value=["auditor"])
    mock_enforcer.get_users_for_role = MagicMock(return_value=[])

    fake_ep_id = str(uuid.uuid4())
    fake_endpoints = [
        {"id": fake_ep_id, "endpoint": "/adm/devices", "action": "GET", "summary": "查看设备"}
    ]

    mock_admin_repo = MagicMock(spec=AdminRepository)
    mock_admin_repo.get_role = AsyncMock(return_value=None)
    mock_admin_repo.insert_role = AsyncMock()
    mock_admin_repo.get_endpoints_by_ids = AsyncMock(return_value=fake_endpoints)
    mock_admin_repo.delete_role = AsyncMock()

    mock_user_repo = MagicMock(spec=UserRepository)
    mock_user_repo.get_user_by_email = AsyncMock(return_value=None)
    mock_user_repo.revoke_user_tokens = AsyncMock()

    service = AdminService(repo=mock_admin_repo, user_repo=mock_user_repo, enforcer=mock_enforcer)

    # 1. 创建角色
    await service.create_role(
        role_code="auditor",
        role_name="审计员",
        endpoint_ids=[fake_ep_id],
    )
    mock_admin_repo.insert_role.assert_called_once_with(
        "auditor", "审计员", "", operator_id=None
    )
    mock_enforcer.add_policies.assert_called_once_with(
        [["auditor", "/adm/devices", "GET"]]
    )

    # 2. 测试删除内置角色时被拦截抛出异常
    mock_admin_repo.get_role = AsyncMock(
        side_effect=lambda code: (
            {"role_code": code, "is_system": True}
            if code in ("admin", "user")
            else {"role_code": code, "is_system": False}
        )
    )
    with pytest.raises(ValueError, match="禁止删除"):
        await service.delete_role("admin")

    with pytest.raises(ValueError, match="禁止删除"):
        await service.delete_role("user")

    # 2.1 测试删除仍有用户绑定的角色时被业务层强拦截
    mock_enforcer.get_users_for_role = MagicMock(return_value=["user_uuid_1"])
    with pytest.raises(ValueError, match="仍有 1 位用户关联绑定中，禁止删除"):
        await service.delete_role("auditor")
    mock_enforcer.get_users_for_role = MagicMock(return_value=[])

    # 3. 删除自定义角色
    await service.delete_role("auditor")
    mock_admin_repo.delete_role.assert_called_once_with("auditor")
    mock_enforcer.remove_filtered_policy.assert_called_with(0, "auditor")
    mock_enforcer.remove_filtered_grouping_policy.assert_called_with(1, "auditor")

    # 4. 安全回归 (SEC-01)：禁止创建含逗号/特殊字符的 role_code，禁止清空内置系统角色策略，禁止管理员自我禁用或移除自身 admin
    with pytest.raises(ValueError, match="格式非法"):
        await service.create_role(role_code="admin,evil", role_name="注入角色")

    mock_admin_repo.update_role_metadata = AsyncMock()
    with pytest.raises(ValueError, match="禁止修改或清空"):
        await service.update_role("admin", endpoint_ids=[])
    with pytest.raises(ValueError, match="禁止清空"):
        await service.update_role("user", endpoint_ids=[])

    self_uid = str(uuid.uuid4())
    mock_user_repo.get_user_by_id = AsyncMock(
        return_value={"id": self_uid, "email": "boss@voiceai.com", "status": "active"}
    )
    with pytest.raises(ValueError, match="禁止禁用当前登录管理员自身"):
        await service.update_user(user_id=self_uid, status="disabled", operator_id=self_uid)
    with pytest.raises(ValueError, match="禁止移除当前登录管理员自身的 admin"):
        await service.update_user(user_id=self_uid, roles=["user"], operator_id=self_uid)


def test_admin_rbac_api_endpoints():
    """测试通过 dependency_overrides 注入 Mock AdminService 调用 /adm/* RBAC 路由"""
    from app import create_app

    app = create_app()
    mock_service = MagicMock(spec=AdminService)
    mock_service.list_api_endpoints = AsyncMock(
        return_value={
            "items": [{"id": "ep-1", "endpoint": "/adm/devices", "action": "GET", "summary": "查看设备"}],
            "total": 1,
            "page": 1,
            "size": 200,
        }
    )
    mock_service.list_roles = AsyncMock(
        return_value={
            "items": [{"role_code": "admin", "role_name": "超级管理员", "is_system": True, "permissions": []}],
            "page": 1,
            "size": 20,
            "total": 1,
        }
    )
    mock_service.get_role_names = AsyncMock(
        return_value=[
            {"role_code": "admin", "role_name": "超级管理员", "is_system": True},
            {"role_code": "auditor", "role_name": "审计员", "is_system": False},
        ]
    )
    mock_service.create_role = AsyncMock(return_value=True)
    mock_service.update_role = AsyncMock(return_value=True)
    mock_service.delete_role = AsyncMock(return_value=True)

    app.dependency_overrides[check_permissions] = lambda: AppUser(
        id=str(uuid.uuid4()), email="admin@voiceai.com", status="active"
    )
    app.dependency_overrides[get_admin_service] = lambda: mock_service
    client = TestClient(app)

    res = client.get("/adm/endpoints")
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["code"] == "OK"
    assert res.json()["data"]["total"] == 1
    assert len(res.json()["data"]["items"]) == 1

    res = client.get("/adm/roles?page=1&size=10")
    assert res.status_code == 200
    assert res.json()["data"]["total"] == 1

    res = client.get("/adm/roles/names")
    assert res.status_code == 200
    assert len(res.json()["data"]["roles"]) == 2

    res = client.post(
        "/adm/roles",
        json={
            "role_code": "auditor",
            "role_name": "审计员",
            "endpoint_ids": ["ep-1"],
        },
    )
    assert res.status_code == 200
    assert res.json()["data"]["role_code"] == "auditor"
    assert res.json()["data"]["role_name"] == "审计员"

    res = client.put(
        "/adm/roles/auditor",
        json={
            "role_name": "高级审计员",
            "endpoint_ids": ["ep-1", "ep-2"],
        },
    )
    assert res.status_code == 200
    assert res.json()["data"]["role_code"] == "auditor"

    res = client.delete("/adm/roles/auditor")
    assert res.status_code == 200
    assert res.json()["data"]["deleted_role"] == "auditor"

    # 验证已下线的重叠路由 /adm/users/{email}/roles 返回 404/405
    res_removed = client.get("/adm/users/admin@voiceai.com/roles")
    assert res_removed.status_code in (404, 405)


@pytest.mark.asyncio
async def test_admin_create_user_assigns_default_role():
    """测试后台管理员新增账号未显式指定角色时，自动赋予 user 角色"""
    mock_enforcer = MagicMock()
    mock_enforcer.add_role_for_user = AsyncMock()
    mock_enforcer.get_roles_for_user = AsyncMock(return_value=["user"])

    new_uid = str(uuid.uuid4())
    mock_user = {
        "id": new_uid,
        "email": "newbie@voiceai.com",
        "status": "active",
        "created_at": "2026-11-10T00:00:00Z",
        "last_login_at": None,
    }

    mock_admin_repo = MagicMock(spec=AdminRepository)
    mock_admin_repo.get_role = AsyncMock(return_value={"role_code": "user", "is_system": True})

    mock_user_repo = MagicMock(spec=UserRepository)
    mock_user_repo.get_user_by_email = AsyncMock(return_value=None)
    mock_user_repo.create_user = AsyncMock(return_value=mock_user)

    service = AdminService(
        repo=mock_admin_repo,
        user_repo=mock_user_repo,
        enforcer=mock_enforcer,
    )
    created = await service.create_user(
        email="newbie@voiceai.com",
        password="SecretPassword123!",
        roles=[],
    )
    assert created["id"] == new_uid
    mock_enforcer.add_role_for_user.assert_called_once_with(new_uid, "user")


@pytest.mark.asyncio
async def test_user_role_can_access_user_profile_and_logout(tmp_path):
    """测试具有 'user' 角色的普通用户基于不可变 UUID 能够正常通过 Casbin 鉴权，且邮箱字符串无权通行"""
    import core.security.casbin as casbin_pkg
    model_path = os.path.join(os.path.dirname(casbin_pkg.__file__), "model.conf")
    model = casbin.Model()
    model.load_model(model_path)

    policy_file = str(tmp_path / "policy_user.csv")
    with open(policy_file, "w") as f:
        f.write("")
    adapter = AsyncFileAdapter(policy_file)
    enforcer = casbin.AsyncEnforcer(model, adapter)

    user_uid = str(uuid.uuid4())
    user_email = "normal_user@voiceai.com"

    await enforcer.add_policy("user", "/usr/*", "*")
    await enforcer.add_grouping_policy(user_uid, "user")

    # 基于不可变 UUID 主体鉴权通过
    assert enforcer.enforce(user_uid, "/usr/me", "GET") is True
    assert enforcer.enforce(user_uid, "/usr/logout", "POST") is True
    assert enforcer.enforce(user_uid, "/adm/devices", "GET") is False

    # 邮箱主体未分配角色，无法通过鉴权（纯净收敛至 UUID）
    assert enforcer.enforce(user_email, "/usr/me", "GET") is False


@pytest.mark.asyncio
async def test_init_default_admin_rules_does_not_insert_admin_account():
    """测试系统启动 init_default_admin_rules 仅初始化内置系统角色与基础策略，不插入或绑定任何 admin 账号"""
    mock_admin_repo = MagicMock(spec=AdminRepository)
    mock_admin_repo.ensure_builtin_roles = AsyncMock()

    mock_enforcer = MagicMock()
    mock_enforcer.has_policy.return_value = False
    mock_enforcer.add_policy = AsyncMock()
    mock_enforcer.add_role_for_user = AsyncMock()

    service = AdminService(
        repo=mock_admin_repo,
        user_repo=MagicMock(spec=UserRepository),
        enforcer=mock_enforcer,
    )

    await service.init_default_admin_rules()

    # 验证确保内置角色被调用
    mock_admin_repo.ensure_builtin_roles.assert_called_once()

    # 验证系统内置策略被添加 (小智平台仅管控 /adm/* 与 /usr/*)
    mock_enforcer.add_policy.assert_any_call("admin", "/*", "*")
    mock_enforcer.add_policy.assert_any_call("user", "/usr/*", "*")

    # 验证严禁绑定或插入任何 admin 账号/邮箱
    assert mock_enforcer.add_role_for_user.called is False
