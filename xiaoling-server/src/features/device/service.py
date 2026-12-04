from __future__ import annotations

import asyncio
import glob
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from config.logger import get_logger
from config.schema import VoiceAIConfig
from config.settings import get_firmware_dir, get_notify_dir
from core.security.hmac_auth import AuthManager
from core.settings.repository import SettingsRepository
from core.utils.util import get_vision_url
from core.utils.uuid_util import uuid7_str
from features.device.handlers.notify_handle import dispatch_notification_async
from features.device.repository import FirmwareRepository, NotificationRepository

logger = get_logger(__name__)


def _parse_version(ver: str) -> Tuple[int, ...]:
    parts = re.findall(r"\d+", ver)
    return tuple(int(p) for p in parts) if parts else (0,)


def _is_higher_version(a: str, b: str) -> bool:
    ta = _parse_version(a)
    tb = _parse_version(b)
    maxlen = max(len(ta), len(tb))
    for i in range(maxlen):
        ai = ta[i] if i < len(ta) else 0
        bi = tb[i] if i < len(tb) else 0
        if ai > bi:
            return True
        if ai < bi:
            return False
    return False


def _scan_firmware_files(bin_dir: str) -> Dict[str, List[Tuple[str, str]]]:
    files_by_model: Dict[str, List[Tuple[str, str]]] = {}
    if not os.path.isdir(bin_dir):
        os.makedirs(bin_dir, exist_ok=True)
        return files_by_model

    for path in glob.glob(os.path.join(bin_dir, "*.bin")):
        fname = os.path.basename(path)
        m = re.match(r"^(.+?)_([0-9][A-Za-z0-9\.\-_]*)\.bin$", fname)
        if not m:
            continue
        model, version = m.group(1), m.group(2)
        files_by_model.setdefault(model, []).append((version, fname))

    for items in files_by_model.values():
        items.sort(key=lambda it: _parse_version(it[0]), reverse=True)
    return files_by_model


class DeviceService:
    """硬件设备端业务编排服务（OTA 发现、固件下发与主动通知调度）"""

    def __init__(
        self,
        settings: VoiceAIConfig,
        settings_repo: SettingsRepository,
        notif_repo: NotificationRepository,
        firmware_repo: Optional[FirmwareRepository] = None,
        tts_engine: Any = None,
        mqtt_broker: Any = None,
    ) -> None:
        self._settings = settings
        self._settings_repo = settings_repo
        self._notif_repo = notif_repo
        self._firmware_repo = firmware_repo
        self._tts_engine = tts_engine
        self._mqtt_broker = mqtt_broker

    async def probe_ota_endpoint(self) -> str:
        websocket_url = self._settings.endpoints.websocket_url
        if not websocket_url or not str(websocket_url).strip():
            raise RuntimeError("未在配置文件中配置硬件 WebSocket 连接地址 (endpoints.websocket_url)")
        return str(websocket_url).strip()

    async def build_ota_config(
        self,
        *,
        device_id: str,
        client_id: str,
        device_model: str,
        device_version: str,
        board_family: Optional[str] = None,
    ) -> Dict[str, Any]:
        websocket_url = self._settings.endpoints.websocket_url
        if not websocket_url or not str(websocket_url).strip():
            raise LookupError("Server WebSocket URL not configured in endpoints.websocket_url")

        auth_cfg = self._settings.device.auth
        token = ""
        if auth_cfg.enabled:
            auth_mgr = AuthManager(
                secret_key=self._settings.server.effective_device_auth_key,
                expire_seconds=auth_cfg.expire_seconds,
            )
            token = auth_mgr.generate_token(client_id, device_id)

        result: Dict[str, Any] = {
            "server_time": {
                "timestamp": int(round(time.time() * 1000)),
                "timezone_offset": self._settings.server.timezone_offset_minutes,
            },
            "firmware": {
                "version": device_version,
                "url": "",
            },
            "websocket": {
                "url": str(websocket_url).strip(),
                "token": token,
            },
        }

        if self._settings.mqtt.enabled:
            mqtt_endpoint = self._settings.mqtt.external_endpoint
            if not mqtt_endpoint or not str(mqtt_endpoint).strip():
                raise LookupError("MQTT endpoint not configured in mqtt.external_endpoint")

            from features.device.mqtt import derive_mqtt_device_credentials

            mqtt_user, mqtt_pass = derive_mqtt_device_credentials(
                device_id, self._settings.server.effective_device_auth_key
            )
            group_id = f"GID_{device_model}".replace(":", "_").replace(" ", "_")
            result["mqtt"] = {
                "endpoint": str(mqtt_endpoint).strip(),
                "client_id": f"{group_id}@@@{mqtt_user}@@@{mqtt_user}",
                "username": mqtt_user,
                "password": mqtt_pass,
                "publish_topic": "device-server",
                "subscribe_topic": f"devices/p2p/{mqtt_user}",
            }
            logger.info(
                f"为设备 {device_id} 下发 MQTT 待机与通知通道配置: endpoint={str(mqtt_endpoint).strip()}"
            )

        lookup_models: List[str] = [device_model]
        if board_family and board_family not in lookup_models:
            lookup_models.append(board_family)

        candidates: List[Tuple[str, str]] = []
        if self._firmware_repo is not None:
            for model_key in lookup_models:
                db_firmwares = await self._firmware_repo.list_published_by_board(model_key)
                for fw in db_firmwares:
                    item = (str(fw["version"]), str(fw["file_name"]))
                    if item not in candidates:
                        candidates.append(item)

        bin_dir = get_firmware_dir(self._settings)
        files_by_model = await asyncio.to_thread(_scan_firmware_files, bin_dir)
        for model_key in lookup_models:
            for ver, fname in files_by_model.get(model_key, []):
                if (ver, fname) not in candidates:
                    candidates.append((ver, fname))

        candidates.sort(key=lambda it: _parse_version(it[0]), reverse=True)
        for ver, fname in candidates:
            if _is_higher_version(ver, device_version):
                result["firmware"]["version"] = ver
                result["firmware"]["url"] = self._build_firmware_download_url(
                    fname, str(websocket_url).strip()
                )
                break

        return result

    def _build_firmware_download_url(self, fname: str, websocket_url: str) -> str:
        """构建稳定的 OTA 固件下载 URL，消除 vision_explain 为空时退化为空串的问题 (SEC-28)"""
        vision_url = (get_vision_url(self._settings) or "").strip()
        if vision_url and vision_url != "null" and "/dev/vision" in vision_url:
            return vision_url.replace("/dev/vision", f"/dev/ota/download/{fname}")

        parsed_ws = urlparse(websocket_url)
        if parsed_ws.scheme in ("ws", "wss") and parsed_ws.netloc:
            http_scheme = "https" if parsed_ws.scheme == "wss" else "http"
            return f"{http_scheme}://{parsed_ws.netloc}/dev/ota/download/{fname}"
        if parsed_ws.scheme in ("http", "https") and parsed_ws.netloc:
            return f"{parsed_ws.scheme}://{parsed_ws.netloc}/dev/ota/download/{fname}"
        return f"/dev/ota/download/{fname}"

    def resolve_firmware_file(self, filename: str) -> Tuple[str, str]:
        fname = os.path.basename(filename)
        if not re.match(r"^[A-Za-z0-9\.\-_]+\.bin$", fname):
            raise ValueError("invalid filename")

        bin_dir = get_firmware_dir(self._settings)
        os.makedirs(bin_dir, exist_ok=True)
        file_real = os.path.realpath(os.path.join(bin_dir, fname))
        bin_dir_real = os.path.realpath(bin_dir)

        if not file_real.startswith(bin_dir_real + os.sep):
            raise PermissionError("forbidden")
        if not os.path.isfile(file_real):
            raise FileNotFoundError("file not found")

        return file_real, fname

    def resolve_notify_file(self, filename: str) -> Tuple[str, str, str]:
        """安全解析主动通知合成音频物理路径 (供硬件设备拉取，严防目录遍历)"""
        safe_name = os.path.basename(str(filename or "").strip())
        if not safe_name or not re.match(
            r"^[A-Za-z0-9\.\-_]+\.(opus|wav|mp3)$", safe_name, re.IGNORECASE
        ):
            raise ValueError(f"非法的主动通知音频文件: {filename}")

        notify_dir = os.path.realpath(get_notify_dir(self._settings))
        file_real = os.path.realpath(os.path.join(notify_dir, safe_name))

        if os.path.commonpath([notify_dir, file_real]) != notify_dir or file_real == notify_dir:
            raise PermissionError("禁止越权访问通知存储目录之外的文件")

        if not os.path.isfile(file_real):
            raise FileNotFoundError(f"主动通知音频文件不存在: {safe_name}")

        ext = os.path.splitext(safe_name)[1].lower()
        media_type = "audio/ogg; codecs=opus" if ext == ".opus" else "audio/wav"
        return file_real, safe_name, media_type

    async def submit_notification(
        self,
        *,
        device_id: str,
        message: str,
        category: str = "general",
    ) -> Dict[str, Any]:
        notification_id = await self._notif_repo.create_notification(
            device_id=device_id,
            message=message,
            category=category,
        )
        if notification_id is None:
            notification_id = uuid7_str()

        asyncio.create_task(
            dispatch_notification_async(
                settings=self._settings,
                settings_repo=self._settings_repo,
                notif_repo=self._notif_repo,
                tts_engine=self._tts_engine,
                mqtt_broker=self._mqtt_broker,
                notification_id=notification_id,
                device_id=device_id,
                message=message,
                category=category,
            )
        )
        logger.info(
            f"[DEVICE_NOTIFY] 已受理通知 #{notification_id} -> device_id={device_id}, category={category}"
        )
        return {
            "notification_id": notification_id,
            "device_id": device_id,
            "category": category,
            "status": "pending",
        }

    async def resend_notification(self, notification_id: str) -> Optional[Dict[str, Any]]:
        """重新发送失败通知：校验仅允许 failed 状态重发，单次原子重置为 pending 并触发后台投递"""
        existing = await self._notif_repo.get_notification(notification_id)
        if not existing:
            return None
        if existing.get("status") != "failed":
            raise ValueError("仅发送失败的通知支持重新发送")

        if type(self._notif_repo).__name__ == "NotificationRepository" and hasattr(
            self._notif_repo, "reset_and_get_notification"
        ):
            notif = await self._notif_repo.reset_and_get_notification(
                notification_id, status="pending", expected_status="failed"
            )
            if not notif:
                raise ValueError("仅发送失败的通知支持重新发送")
        else:
            await self._notif_repo.reset_status(notification_id, status="pending")
            notif = existing

        asyncio.create_task(
            dispatch_notification_async(
                settings=self._settings,
                settings_repo=self._settings_repo,
                notif_repo=self._notif_repo,
                tts_engine=self._tts_engine,
                mqtt_broker=self._mqtt_broker,
                notification_id=notification_id,
                device_id=notif["device_id"],
                message=notif["message"],
                category=notif.get("category") or "general",
            )
        )
        logger.info(
            f"[DEVICE_NOTIFY] 已重新受理通知 #{notification_id} -> device_id={notif['device_id']}"
        )
        return {
            "notification_id": notification_id,
            "device_id": notif["device_id"],
            "status": "pending",
        }
