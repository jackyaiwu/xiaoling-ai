from __future__ import annotations

from typing import Mapping, Optional, Tuple

from config.schema import VoiceAIConfig
from core.security.hmac_auth import AuthManager, AuthenticationError


def _normalize_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k.lower(): v for k, v in headers.items()}


def verify_ws_auth(
    settings: VoiceAIConfig,
    headers: Mapping[str, str],
) -> Tuple[bool, Optional[str]]:
    """
    统一校验设备 WebSocket 握手鉴权（HMAC Bearer Token）
    返回: (is_authenticated, error_message)
    """
    auth_cfg = settings.device.auth
    if not auth_cfg.enabled:
        return True, None

    norm = _normalize_headers(headers)
    device_id = norm.get("device-id")
    client_id = norm.get("client-id")

    auth_header = norm.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        return False, "Missing or invalid Authorization header"

    token = auth_header[7:]
    auth_manager = AuthManager(
        secret_key=settings.server.effective_device_auth_key,
        expire_seconds=auth_cfg.expire_seconds,
    )
    try:
        if auth_manager.verify_token(token, client_id=client_id, username=device_id):
            return True, None
        return False, "Invalid token"
    except AuthenticationError as e:
        return False, str(e)


def verify_vision_token(
    settings: VoiceAIConfig,
    headers: Mapping[str, str],
) -> Tuple[bool, Optional[str]]:
    """校验 Vision 视觉分析 HTTP 接口的设备 Token（彻底移除 web_test_client 免鉴权后门 - SEC-07）"""
    norm = _normalize_headers(headers)
    auth_header = norm.get("authorization", "")

    if not auth_header.startswith("Bearer "):
        return False, None

    token = auth_header[7:]
    auth_manager = AuthManager(secret_key=settings.server.effective_device_auth_key)
    return auth_manager.verify_device_token(token)
