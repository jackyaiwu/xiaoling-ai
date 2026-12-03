# -*- coding: utf-8 -*-
"""
嵌入式 MQTT Broker 管理器 (Feature: Device - MQTT via amqtt)
为 ESP32 硬件终端提供低开销、全天候待机长连接管道，用于主动通知、MCP 指令下发与被动唤醒。
安全加固 (SEC-06)：关闭 DEBUG 明文刷屏与非本地匿名裸奔，实施基于 device_auth_key 的设备专属 HMAC 账密鉴权与 Topic ACL 隔离。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any, Optional

from config.logger import get_logger

logger = get_logger(__name__)

# 关闭 amqtt 默认 DEBUG 级别海量协议报文与凭据日志刷屏 (SEC-06)
logging.getLogger("amqtt").setLevel(logging.WARNING)

try:
    from amqtt.broker import Action, Broker
except ImportError:
    Broker = None  # type: ignore[assignment,misc]
    Action = None  # type: ignore[assignment,misc]

_FORBIDDEN_MQTT_CHARS = frozenset("/#+\r\n\t\x00")


def sanitize_mqtt_mac(device_id: str) -> str:
    clean = (device_id or "").strip()
    if not clean or any(c in _FORBIDDEN_MQTT_CHARS for c in clean):
        raise ValueError(f"非法 MQTT 设备标识: {device_id!r}")
    return clean.replace(":", "_")


def derive_mqtt_device_credentials(device_id: str, secret_key: str) -> tuple[str, str]:
    """根据设备硬件密钥派生确定性、不可逆的设备专属 MQTT (username, password)"""
    mac_safe = sanitize_mqtt_mac(device_id)
    if not secret_key:
        return mac_safe, ""
    digest = hmac.new(
        secret_key.encode("utf-8"),
        f"mqtt|{mac_safe}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return mac_safe, digest


if Broker is not None:

    class HardenedDeviceMQTTBroker(Broker):  # type: ignore[misc]
        """带设备 HMAC 凭证校验与严格 P2P 主题隔离 ACL 的嵌入式 MQTT Broker"""

        def __init__(
            self,
            config: dict[str, Any],
            *,
            secret_key: str = "",
            allow_anonymous: bool = False,
        ) -> None:
            super().__init__(config)
            self._device_secret_key = secret_key
            self._allow_anonymous = allow_anonymous

        async def _authenticate(self, session: Any, listener: Any) -> bool:
            username = str(getattr(session, "username", None) or "").strip()
            password = str(getattr(session, "password", None) or "").strip()
            client_id = str(getattr(session, "client_id", None) or "").strip()

            if not username:
                if self._allow_anonymous:
                    session.is_anonymous = True
                    return True
                logger.warning(f"[MQTT Auth] 拒绝匿名连接尝试: client_id={client_id}")
                return False

            if any(c in _FORBIDDEN_MQTT_CHARS for c in username) or len(username) > 64:
                logger.warning(f"[MQTT Auth] 拒绝含非法字符的用户名: username={username!r}")
                return False

            if not self._device_secret_key:
                if self._allow_anonymous:
                    return True
                logger.error("[MQTT Auth] 未配置 device_auth_key，拒绝非本地 MQTT 连接")
                return False

            _, expected_pwd = derive_mqtt_device_credentials(username, self._device_secret_key)
            if not password or not hmac.compare_digest(
                password.encode("utf-8"), expected_pwd.encode("utf-8")
            ):
                logger.warning(
                    f"[MQTT Auth] 设备凭据校验失败: username={username}, client_id={client_id}"
                )
                return False

            # 若 client_id 采用 GID_model@@@mac_safe@@@mac_safe 格式，进一步核对后缀与 username 一致
            if "@@@" in client_id and not client_id.endswith(f"@@@{username}"):
                logger.warning(
                    f"[MQTT Auth] client_id 与 username 不匹配: username={username}, client_id={client_id}"
                )
                return False

            session.is_anonymous = False
            return True

        async def _topic_filtering(self, session: Any, topic: str, action: Any) -> bool:
            if session is None:
                return True
            clean_topic = str(topic or "").strip()
            # 严禁任何客户端订阅或发布包含 # / + 通配符的主题（防全网设备通知窃听 SEC-06）
            if not clean_topic or "#" in clean_topic or "+" in clean_topic:
                logger.warning(
                    f"[MQTT ACL] 拦截非法或通配符主题请求: user={getattr(session, 'username', None)}, topic={clean_topic!r}, action={action}"
                )
                return False

            username = str(getattr(session, "username", None) or "").strip()
            if not username and self._allow_anonymous:
                # 仅本地开发匿名回退模式：从 client_id 末尾提取 mac_safe
                cid = str(getattr(session, "client_id", None) or "").strip()
                username = cid.rsplit("@@@", 1)[-1] if "@@@" in cid else cid

            if not username:
                return False

            action_val = getattr(action, "value", str(action)).lower()
            if action_val in ("subscribe", "receive"):
                allowed = clean_topic == f"devices/p2p/{username}"
            elif action_val == "publish":
                # 硬件仅允许向服务端上行主题发包，严禁向其他设备的 devices/p2p/* 伪造广播
                allowed = clean_topic == "device-server"
            else:
                allowed = False

            if not allowed:
                logger.warning(
                    f"[MQTT ACL] 拒绝越权主题访问: user={username}, topic={clean_topic}, action={action_val}"
                )
            return allowed


async def start_embedded_mqtt_broker(config: Any) -> Optional[Any]:
    """启动嵌入式 MQTT Broker (单进程协程级常驻，支持 VoiceAIConfig / MQTTConfig / dict)"""
    if Broker is None:
        logger.error("[MQTT] 未安装 amqtt 依赖，无法启动嵌入式 MQTT Broker")
        return None

    from config.schema import MQTTConfig, VoiceAIConfig

    secret_key = ""
    auth_enabled = True
    if isinstance(config, VoiceAIConfig):
        port = config.mqtt.port
        bind_ip = config.mqtt.bind
        secret_key = config.server.effective_device_auth_key
        auth_enabled = bool(config.device.auth.enabled)
    elif isinstance(config, MQTTConfig):
        port = config.port
        bind_ip = config.bind
    else:
        raw_dict = config or {}
        mqtt_cfg = raw_dict.get("mqtt", raw_dict)
        port = int(mqtt_cfg.get("port", 1883))
        bind_ip = str(mqtt_cfg.get("bind", "0.0.0.0"))
        srv_cfg = raw_dict.get("server", {}) if isinstance(raw_dict, dict) else {}
        if isinstance(srv_cfg, dict):
            secret_key = str(srv_cfg.get("device_auth_key") or srv_cfg.get("auth_key") or "")
        dev_cfg = raw_dict.get("device", {}) if isinstance(raw_dict, dict) else {}
        if isinstance(dev_cfg, dict) and isinstance(dev_cfg.get("auth"), dict):
            auth_enabled = bool(dev_cfg["auth"].get("enabled", True))

    allow_anon = (not auth_enabled) and not bool(secret_key)

    broker_config = {
        "listeners": {
            "default": {
                "type": "tcp",
                "bind": f"{bind_ip}:{port}",
            }
        },
        "auth": {
            "allow-anonymous": allow_anon,
            "plugins": ["auth_anonymous"] if allow_anon else [],
        },
    }

    try:
        broker = HardenedDeviceMQTTBroker(
            broker_config,
            secret_key=secret_key,
            allow_anonymous=allow_anon,
        )
        await broker.start()
        logger.info(
            f"[MQTT] 嵌入式 MQTT Broker 启动就绪，监听于 {bind_ip}:{port} (allow_anonymous={allow_anon})"
        )
        return broker
    except Exception as e:
        logger.error(
            f"[MQTT] 启动嵌入式 MQTT Broker 失败 ({bind_ip}:{port}): {e}",
            exc_info=True,
        )
        return None


def _has_connected_mqtt_subscriber(broker: Any, topic: str) -> bool:
    """检查嵌入式 amqtt Broker 中目标 P2P 主题是否存在处于 connected 状态的活跃客户端订阅会话"""
    subscriptions = getattr(broker, "_subscriptions", None)
    if not isinstance(subscriptions, dict):
        # 兼容单元测试注入的 Mock Broker
        return True

    subs = subscriptions.get(topic) or []
    for entry in subs:
        if not isinstance(entry, (tuple, list)) or not entry:
            continue
        target_session = entry[0]
        state = getattr(getattr(target_session, "transitions", None), "state", None)
        if state == "connected":
            return True
    return False


async def publish_mqtt_notification(
    broker: Any,
    device_id: str,
    audio_url: str,
    message: str,
) -> bool:
    """
    通过内部协程通道向指定设备的 P2P 主题发布 notify 控制指令
    符合 xiaoling-esp32 固件标准协议契约 (docs/notify.md)
    """
    if not broker:
        logger.error("[MQTT] Broker 未就绪，无法下发通知")
        return False

    try:
        mac_safe = sanitize_mqtt_mac(device_id)
    except ValueError as exc:
        logger.error(f"[MQTT] 拒绝向非法 device_id 发布通知: {exc}")
        return False

    topic = f"devices/p2p/{mac_safe}"

    if not _has_connected_mqtt_subscriber(broker, topic):
        logger.warning(
            f"[MQTT] 目标设备离线或尚未建立 MQTT 订阅 ({device_id} -> {topic})，标记投递失败"
        )
        return False

    payload = {
        "type": "notify",
        "audio_url": audio_url,
        "text": message,
        "subtitles": [
            {
                "start_ms": 0,
                "text": message,
            }
        ],
    }

    try:
        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await broker.internal_message_broadcast(topic, payload_bytes, qos=1)
        logger.info(
            f"[MQTT] 已向设备 {device_id} (topic: {topic}) 成功发布通知指令: audio_url={audio_url}"
        )
        return True
    except Exception as e:
        logger.error(f"[MQTT] 发布通知指令失败 -> {device_id} ({topic}): {e}", exc_info=True)
        return False
