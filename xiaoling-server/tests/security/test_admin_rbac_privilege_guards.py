# -*- coding: utf-8 -*-
"""
tests/security/test_idor_and_payment_security.py
小智硬件平台垂直越权与 RBAC 安全防御测试套件 (P0 核心安全)
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from app import create_app
from config.settings import load_typed_config
from core.container import AppContainer, EmailCodeStore
from core.dependencies import get_container
from core.security.jwt import create_access_token
from features.device.registry import DeviceRegistry


def _build_security_test_app(
    mock_conn: AsyncMock | None = None,
    enforcer_allow: bool = False,
) -> tuple:
    app = create_app(enable_admin=True)
    settings = load_typed_config()
    secret = "security_test_jwt_secret_strong_32bytes"
    settings.server.jwt_secret = secret
    settings.server.auth_key = secret

    db_conn = mock_conn or AsyncMock()
    db_pool = MagicMock()
    db_pool.acquire.return_value.__aenter__.return_value = db_conn

    mock_enforcer = MagicMock()
    mock_enforcer.enforce.return_value = enforcer_allow
    mock_enforcer.load_policy = AsyncMock()

    container = AppContainer(
        settings=settings,
        runtime_config=settings.to_runtime_dict(),
        db_pool=db_pool,
        http_client=MagicMock(),
        device_registry=DeviceRegistry(settings),
        enforcer=mock_enforcer,
        email_code_store=EmailCodeStore(),
    )

    app.state.container = container
    app.dependency_overrides[get_container] = lambda: container
    return app, db_conn, secret, mock_enforcer


def test_admin_rbac_vertical_privilege_escalation_blocked():
    """
    【垂直越权 (Vertical Privilege Escalation) 防御】
    持有普通 'user' 角色凭证的客户端尝试请求后台管理端点 (/adm/*)：
    Casbin RBAC 策略守卫必须强制拦截并返回 403 Forbidden
    """
    normal_uid = str(uuid.uuid4())
    mock_conn = AsyncMock()
    mock_conn.fetchrow.return_value = {
        "id": normal_uid,
        "email": "normal_user@voiceai.com",
        "status": "active",
    }

    app, _, secret, _ = _build_security_test_app(
        mock_conn=mock_conn, enforcer_allow=False
    )

    token = create_access_token(
        user_id=normal_uid,
        email="normal_user@voiceai.com",
        secret_key=secret,
        expires_seconds=3600,
    )

    with TestClient(app) as client:
        resp_settings = client.get(
            "/adm/settings",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_settings.status_code == 403

        resp_roles = client.post(
            "/adm/roles",
            json={"role_code": "hacker", "role_name": "super_hacker", "endpoint_ids": []},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_roles.status_code == 403

        resp_bind = client.post(
            "/adm/devices/bind",
            json={"device_id": "AA:BB:CC:DD:EE:FF", "agent_id": str(uuid.uuid4())},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp_bind.status_code == 403
