from __future__ import annotations

"""
设备注册中心与连接状态管理器 (Feature: Device - Registry)
100% 直连 PostgreSQL dev_devices 物理表单一事实源，彻底移除 _bound_devices 内存缓存字典。
内存中仅保留无法持久化的活跃 WebSocket 连接句柄 (_active_connections)。
"""

import asyncio
from datetime import datetime, timedelta, timezone
import os
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from config.logger import get_logger
from config.schema import VoiceAIConfig
from config.settings import get_notify_dir
from features.device.repository import DeviceRepository

logger = get_logger(__name__)

BIND_CODE_TTL_SECONDS = 600  # 设备 6 位配对码有效期 10 分钟 (SEC-10)


def _generate_bind_code() -> str:
    """生成密码学安全的 6 位随机数字配对验证码 (100000 - 999999)"""
    return f"{secrets.randbelow(900000) + 100000}"


def _cleanup_notify_audio_files_sync(
    settings: VoiceAIConfig, audio_files: List[str]
) -> int:
    """在后台线程中安全清理已物理删除设备遗留的通知合成音频文件，严防目录遍历"""
    if not audio_files:
        return 0
    try:
        notify_dir = get_notify_dir(settings)
    except Exception as e:
        logger.debug(f"未定位通知存储目录，跳过音频文件清理: {e}")
        return 0
    if not notify_dir or not os.path.isdir(notify_dir):
        return 0

    base_real = os.path.realpath(notify_dir)
    removed_count = 0
    for raw_name in audio_files:
        safe_name = os.path.basename(str(raw_name or "").strip())
        if not safe_name:
            continue
        target_real = os.path.realpath(os.path.join(base_real, safe_name))
        if (
            os.path.commonpath([base_real, target_real]) != base_real
            or target_real == base_real
        ):
            continue
        if os.path.isfile(target_real):
            try:
                os.remove(target_real)
                removed_count += 1
            except OSError as e:
                logger.warning(f"清理设备通知音频文件失败 ({safe_name}): {e}")
    return removed_count


class DeviceRegistry:
    """
    设备注册中心与连接状态管理器。
    彻底移除内存中重复缓存的 _bound_devices 字典，设备持久化状态 100% 直连 PostgreSQL (dev_devices)。
    内存中仅维护当前存活的活跃 WebSocket 连接句柄 (_active_connections)。
    """

    def __init__(
        self,
        settings: VoiceAIConfig,
        repo: Optional[DeviceRepository] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._settings = settings
        self._repo = repo
        self.require_bind: bool = bool(settings.device.bind.enabled)

        # 内存中仅保留当前在线活跃连接句柄（不可持久化的系统 Socket 对象）
        self._active_connections: Dict[str, Any] = {}

        # 仅在未注入 repo（如无数据库的简易单元测试）时作为兜底回退
        self._fallback_pending: Dict[str, Dict[str, Any]] = {}
        self._fallback_bound: Dict[str, Dict[str, Any]] = {}

    def register_active_connection(self, device_id: str, conn: Any) -> None:
        """注册当前活跃在线的 WebSocket 连接对象（若同设备存在旧连接句柄，主动关闭旧连接防泄漏）"""
        if not device_id or device_id == "unknown_device":
            return
        old_conn = None
        with self._lock:
            existing = self._active_connections.get(device_id)
            if existing is not None and existing is not conn:
                old_conn = existing
            self._active_connections[device_id] = conn

        if old_conn is not None and hasattr(old_conn, "websocket") and old_conn.websocket:
            try:
                asyncio.create_task(
                    old_conn.websocket.close(code=1000, reason="Replaced by new connection")
                )
            except Exception as e:
                logger.debug(f"关闭被替换的旧设备连接句柄异常 ({device_id}): {e}")

    def unregister_active_connection(self, device_id: str, conn: Any = None) -> None:
        """注销已断开的 WebSocket 连接对象"""
        if not device_id:
            return
        with self._lock:
            current = self._active_connections.get(device_id)
            if conn is None or current is conn:
                self._active_connections.pop(device_id, None)

    async def check_or_prepare_device(
        self,
        device_id: str,
        client_id: Optional[str] = None,
        client_ip: Optional[str] = None,
        board_type: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        检查设备是否已绑定：
        - 100% 直接从 PostgreSQL dev_devices 校验 is_bound 状态，彻底杜绝内存脏数据
        - 若已绑定（或免密模式），更新活跃状态并返回 (True, None)
        - 若未绑定，生成 6 位绑定码并持久化至 dev_devices，返回 (False, bind_code)
        """
        if not device_id:
            return False, None

        now = int(time.time())
        clean_bt = (board_type or "").strip()
        valid_board = clean_bt if clean_bt and clean_bt != "Unknown" else None

        # 0. 若设备已被管理员明确停用/拒绝 (is_active = False)，无条件优先阻断
        dev_record = None
        if self._repo is not None:
            dev_record = await self._repo.get_device(device_id)
            if dev_record and not dev_record.get("is_active", True):
                logger.warning(f"设备 [{device_id}] 已停用/被拒绝 (is_active=False)，无条件拒绝建立连接与配对")
                return False, "DEVICE_DISABLED"

        # 1. 免密公网模式自动授权放行
        if not self.require_bind:
            if self._repo is not None:
                await self._repo.bind_device_by_id(device_id, "open_mode_auto_bind")
                if valid_board:
                    await self._repo.update_active(device_id, client_ip or "", board_type=valid_board)
                else:
                    await self._repo.update_active(device_id, client_ip or "")
            else:
                with self._lock:
                    prev = self._fallback_bound.get(device_id, {})
                    self._fallback_bound[device_id] = {
                        "device_id": device_id,
                        "client_id": client_id or device_id,
                        "board_type": valid_board or prev.get("board_type") or "Unknown",
                        "name": "open_mode_auto_bind",
                        "bound_at": now,
                        "last_ip": client_ip or "",
                    }
            return True, None

        # 3. 正常模式：100% 直连查询 PostgreSQL 物理表单一事实源
        if self._repo is not None:
            if dev_record and dev_record.get("is_bound"):
                if client_id:
                    if not await self._repo.is_client_id_allowed(client_id):
                        logger.warning(
                            f"已绑定设备 [{device_id}] 接入被拒：client_id [{client_id}] 未在白名单字典中"
                        )
                        return False, "INVALID_CLIENT_ID"
                    bound_cid = str(dev_record.get("client_id") or "").strip()
                    if bound_cid and bound_cid != client_id:
                        logger.warning(
                            f"已绑定设备 [{device_id}] 接入被拒：上报 client_id [{client_id}] 与登记值 [{bound_cid}] 不符"
                        )
                        return False, "INVALID_CLIENT_ID"
                if valid_board:
                    await self._repo.update_active(device_id, client_ip or "", board_type=valid_board)
                else:
                    await self._repo.update_active(device_id, client_ip or "")
                return True, None

            # 若未绑定，在下发 binding code 前严格校验 client_id 是否在白名单中
            if not await self._repo.is_client_id_allowed(client_id):
                logger.warning(
                    f"设备 [{device_id}] 接入被拒：client_id [{client_id}] 未在 sys_dictionaries (device_client_id) 白名单中，拒绝下发配对码"
                )
                return False, "INVALID_CLIENT_ID"

            # 校验通过：复用已有未过期的 bind_code (10分钟内有效) 或轮换生成新的 6 位数字验证码 (SEC-10)
            bind_code = dev_record.get("bind_code") if dev_record else None
            if bind_code and dev_record and dev_record.get("updated_at"):
                upd = dev_record["updated_at"]
                if isinstance(upd, datetime):
                    upd_utc = (
                        upd.replace(tzinfo=timezone.utc)
                        if upd.tzinfo is None
                        else upd.astimezone(timezone.utc)
                    )
                    if datetime.now(timezone.utc) - upd_utc > timedelta(
                        seconds=BIND_CODE_TTL_SECONDS
                    ):
                        bind_code = None

            if not bind_code:
                bind_code = _generate_bind_code()
                logger.info(f"为未绑定设备 [{device_id}] 生成激活配对码 (10分钟有效)")

            saved_pending = await self._repo.register_or_update_pending(
                device_id=device_id,
                bind_code=bind_code,
                client_id=client_id or device_id,
                client_ip=client_ip or "",
                board_type=valid_board or "Unknown",
            )
            if isinstance(saved_pending, dict) and saved_pending.get("bind_code"):
                bind_code = str(saved_pending["bind_code"])
            return False, bind_code

        # 4. 兜底回退（仅当未注入 repo 的独立单元测试场景）
        with self._lock:
            if device_id in self._fallback_bound:
                if valid_board:
                    self._fallback_bound[device_id]["board_type"] = valid_board
                return True, None
            if device_id in self._fallback_pending:
                p_entry = self._fallback_pending[device_id]
                if valid_board:
                    p_entry["board_type"] = valid_board
                if now - int(p_entry.get("created_at", 0)) <= BIND_CODE_TTL_SECONDS:
                    return False, p_entry["bind_code"]
            existing_codes = {
                p["bind_code"] for p in self._fallback_pending.values() if "bind_code" in p
            }
            bind_code = _generate_bind_code()
            while bind_code in existing_codes:
                bind_code = _generate_bind_code()
            prev_bt = self._fallback_pending.get(device_id, {}).get("board_type")
            self._fallback_pending[device_id] = {
                "device_id": device_id,
                "bind_code": bind_code,
                "client_id": client_id or device_id,
                "board_type": valid_board or prev_bt or "Unknown",
                "last_ip": client_ip or "",
                "created_at": now,
            }
            return False, bind_code

    async def bind_by_code(
        self,
        bind_code: str,
        name: str = "",
        agent_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        client_id: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """通过 6 位数字验证码绑定设备（100% 直连数据库执行）"""
        clean_name = (name or "").strip()
        if self._repo is not None:
            record = await self._repo.bind_device_by_code(
                bind_code,
                name=clean_name,
                agent_id=agent_id,
                is_active=is_active,
                client_id=client_id,
                operator_id=operator_id,
            )
            if not record:
                return None
            device_id = record["device_id"]
            if is_active is False:
                self._disconnect_active_connection(device_id)
            else:
                self._unlock_active_connection(device_id)
            logger.info(
                f"设备通过 6 位码绑定成功: {device_id} (name={clean_name}, agent_id={agent_id}, is_active={is_active})"
            )
            return record

        # 兜底回退（无 repo 场景，同步校验 10 分钟有效期）
        now_ts = int(time.time())
        with self._lock:
            target_id = None
            for dev_id, p in list(self._fallback_pending.items()):
                if now_ts - int(p.get("created_at", 0)) > BIND_CODE_TTL_SECONDS:
                    self._fallback_pending.pop(dev_id, None)
                    continue
                if p.get("bind_code") == bind_code:
                    target_id = dev_id
                    break
            if not target_id:
                return None
            p_info = self._fallback_pending.pop(target_id)
            rec = {
                "device_id": target_id,
                "name": clean_name,
                "client_id": client_id or p_info.get("client_id"),
                "board_type": p_info.get("board_type") or "Unknown",
                "agent_id": agent_id,
                "bound_at": int(time.time()),
                "is_active": True if is_active is None else is_active,
            }
            self._fallback_bound[target_id] = rec
            if is_active is False:
                self._disconnect_active_connection(target_id)
            else:
                self._unlock_active_connection(target_id)
            return rec

    async def bind_by_device_id(
        self,
        device_id: str,
        name: str = "",
        agent_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        client_id: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """通过 MAC / device_id 绑定或修改设备（100% 直连数据库执行）"""
        clean_name = (name or "").strip()
        if self._repo is not None:
            record = await self._repo.bind_device_by_id(
                device_id,
                name=clean_name,
                agent_id=agent_id,
                is_active=is_active,
                client_id=client_id,
                operator_id=operator_id,
            )
            if is_active is False:
                self._disconnect_active_connection(device_id)
            else:
                self._unlock_active_connection(device_id)
            logger.info(
                f"设备通过 ID 绑定/修改成功: {device_id} (client_id={client_id}, name={clean_name}, agent_id={agent_id}, is_active={is_active})"
            )
            return record

        with self._lock:
            p_info = self._fallback_pending.pop(device_id, {})
            rec = {
                "device_id": device_id,
                "name": clean_name,
                "client_id": client_id or p_info.get("client_id") or device_id,
                "agent_id": agent_id,
                "bound_at": int(time.time()),
                "is_active": True if is_active is None else is_active,
            }
            self._fallback_bound[device_id] = rec
            if is_active is False:
                self._disconnect_active_connection(device_id)
            else:
                self._unlock_active_connection(device_id)
            return rec

    def _disconnect_active_connection(
        self,
        device_id: str,
        *,
        reason: str = "Device deactivated",
        skip_session_finish: bool = False,
    ) -> None:
        """主动断开被停用或已解绑删除设备的活跃 WebSocket 连接并立即移出在线连接表"""
        with self._lock:
            conn = self._active_connections.pop(device_id, None)
        if conn is not None and skip_session_finish:
            if hasattr(conn, "_registered_device_id"):
                conn._registered_device_id = None
            if hasattr(conn, "chat_repo"):
                conn.chat_repo = None
            if hasattr(conn, "trace_repo"):
                conn.trace_repo = None
        if conn and hasattr(conn, "websocket") and conn.websocket:
            try:
                asyncio.create_task(conn.websocket.close(code=1008, reason=reason))
                logger.info(f"已主动断开设备的活跃连接 ({reason}): device_id={device_id}")
            except Exception as e:
                logger.warning(f"断开设备连接异常 ({device_id}): {e}")

    def _reload_active_connection_agent(self, device_id: str) -> None:
        """通知在线已绑定连接热切换最新智能体配置（Prompt / LLM / TTS / MCP 工具）"""
        with self._lock:
            conn = self._active_connections.get(device_id)
        if not conn:
            return
        if hasattr(conn, "reload_agent_runtime"):
            conn.reload_agent_runtime()
        elif hasattr(conn, "handle_device_bound"):
            conn.handle_device_bound()
        logger.info(f"已通知在线会话热更新智能体配置: device_id={device_id}")

    async def unbind(self, device_id: str, operator_id: Optional[str] = None) -> bool:
        """物理删除设备及其关联历史会话、追踪明细与通知记录，异步清理通知音频文件并断开活跃连接"""
        if self._repo is not None:
            self._disconnect_active_connection(
                device_id, reason="Device unbound", skip_session_finish=True
            )
            deleted, audio_files = await self._repo.unbind_device(device_id)
            if not deleted:
                return False
            cleaned_files = 0
            if audio_files:
                cleaned_files = await asyncio.to_thread(
                    _cleanup_notify_audio_files_sync, self._settings, audio_files
                )
            logger.info(
                f"设备已物理删除并清理关联会话与通知: device_id={device_id}, "
                f"operator_id={operator_id}, cleaned_audio_files={cleaned_files}"
            )
            return True

        with self._lock:
            removed_bound = self._fallback_bound.pop(device_id, None) is not None
            removed_pending = self._fallback_pending.pop(device_id, None) is not None
            removed_fb = removed_bound or removed_pending
        if removed_fb:
            self._disconnect_active_connection(
                device_id, reason="Device unbound", skip_session_finish=True
            )
        return removed_fb

    async def reject_device(self, device_id: str, operator_id: Optional[str] = None) -> bool:
        """拒绝未绑定待配对设备：在未绑定状态下设置其为 inactive，并清除配对码"""
        if self._repo is not None:
            removed = await self._repo.reject_pending_device(device_id, operator_id=operator_id)
            self._disconnect_active_connection(device_id, reason="Device rejected")
            if removed:
                logger.info(f"未绑定设备已拒绝并设为 inactive: {device_id}")
            return bool(removed)

        with self._lock:
            self._fallback_pending.pop(device_id, None)
        self._disconnect_active_connection(device_id, reason="Device rejected")
        return True

    async def reassign_devices(
        self,
        device_ids: List[str],
        target_agent_id: str,
        operator_id: Optional[str] = None,
    ) -> int:
        """批量重新划拨设备所属智能体，并实时同步刷新在线连接"""
        if self._repo is not None:
            count = await self._repo.reassign_devices(device_ids, target_agent_id, operator_id=operator_id)
            for d_id in device_ids:
                self._reload_active_connection_agent(d_id)
            logger.info(f"批量划拨设备至智能体 {target_agent_id}: {device_ids} (生效 {count} 台)")
            return count

        with self._lock:
            count = 0
            for d_id in device_ids:
                if d_id in self._fallback_bound:
                    self._fallback_bound[d_id]["agent_id"] = target_agent_id
                    count += 1
        for d_id in device_ids:
            self._reload_active_connection_agent(d_id)
        return count

    async def transfer_agent_devices(
        self,
        source_agent_id: str,
        target_agent_id: str,
        operator_id: Optional[str] = None,
    ) -> int:
        """智能体设备全量迁移，并实时刷新受影响的在线连接会话"""
        if self._repo is not None:
            count = await self._repo.transfer_agent_devices(
                source_agent_id, target_agent_id, operator_id=operator_id
            )
            with self._lock:
                online_snapshot = list(self._active_connections.items())
            for dev_id, conn in online_snapshot:
                cur_aid = getattr(getattr(getattr(conn, "session", None), "agent", None), "agent_id", None)
                if cur_aid is None or str(cur_aid) == str(source_agent_id):
                    self._reload_active_connection_agent(dev_id)
            logger.info(f"智能体设备全量迁移: {source_agent_id} -> {target_agent_id} (迁移 {count} 台)")
            return count

        affected_ids: List[str] = []
        with self._lock:
            count = 0
            for d_id, d in self._fallback_bound.items():
                if d.get("agent_id") is not None and str(d.get("agent_id")) == str(source_agent_id):
                    d["agent_id"] = target_agent_id
                    affected_ids.append(d_id)
                    count += 1
        for d_id in affected_ids:
            self._reload_active_connection_agent(d_id)
        return count

    def _unlock_active_connection(self, device_id: str) -> None:
        """若该设备当前正处于 WebSocket 连接中，秒级解锁对话会话"""
        with self._lock:
            conn = self._active_connections.get(device_id)
        if conn:
            if hasattr(conn, "handle_device_bound"):
                conn.handle_device_bound()
            else:
                conn.need_bind = False
                conn.bind_code = None
                if hasattr(conn, "bind_completed_event"):
                    conn.bind_completed_event.set()
            logger.info(f"已实时通知在线会话解锁: device_id={device_id}")

    async def list_bound_devices(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        """100% 直连 PostgreSQL dev_devices 分页查询已绑定设备并叠加实时在线状态"""
        if self._repo is not None:
            total, devices = await self._repo.list_bound_devices(
                page=page, size=size, search=search
            )
        else:
            with self._lock:
                all_devs = list(self._fallback_bound.values())
            if search and search.strip():
                q = search.strip().lower()
                all_devs = [
                    d
                    for d in all_devs
                    if q in str(d.get("device_id", "")).lower()
                    or q in str(d.get("name", "")).lower()
                    or q in str(d.get("client_id", "")).lower()
                ]
            total = len(all_devs)
            start = (page - 1) * size
            devices = all_devs[start : start + size]

        with self._lock:
            active_ids = set(self._active_connections.keys())

        return total, [{**d, "is_online": d.get("device_id") in active_ids} for d in devices]

    async def list_pending_devices(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        """100% 直连 PostgreSQL dev_devices 分页查询待绑定设备并叠加实时在线状态"""
        if self._repo is not None:
            total, devices = await self._repo.list_pending_devices(
                page=page, size=size, search=search
            )
        else:
            with self._lock:
                all_devs = list(self._fallback_pending.values())
            if search and search.strip():
                q = search.strip().lower()
                all_devs = [
                    d
                    for d in all_devs
                    if q in str(d.get("device_id", "")).lower()
                    or q in str(d.get("bind_code", "")).lower()
                    or q in str(d.get("client_id", "")).lower()
                    or q in str(d.get("last_ip", "")).lower()
                ]
            total = len(all_devs)
            start = (page - 1) * size
            devices = all_devs[start : start + size]

        with self._lock:
            active_ids = set(self._active_connections.keys())

        return total, [{**d, "is_online": d.get("device_id") in active_ids} for d in devices]
