from __future__ import annotations

import secrets
import uuid
from typing import Any, Dict, List, Optional

from config.logger import get_logger
from core.db.base import BaseRepository

logger = get_logger(__name__)


def _parse_operator_uuid(operator_id: Optional[str]) -> Optional[uuid.UUID]:
    return BaseRepository.parse_optional_uuid(operator_id)


async def resolve_active_agent_for_device(
    device_id: str,
    device_repo: "DeviceRepository",
    agent_repo: Any,
    *,
    auto_register_bound: bool = False,
    dev_record: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """统一查询设备绑定的活跃智能体；未指定或停用时自动回退系统默认智能体"""
    if dev_record is None:
        dev_record = await device_repo.get_device(device_id)
    if not dev_record and auto_register_bound:
        dev_record = await device_repo.bind_device_by_id(device_id, "auto_registered")

    agent_id = dev_record.get("agent_id") if dev_record else None
    agent_data = None
    if agent_id is not None:
        agent_data = await agent_repo.get_agent_with_providers(
            agent_id=agent_id, active_only=True
        )
    if not agent_data:
        default_code = await device_repo.resolve_default_agent_code()
        agent_data = await agent_repo.get_agent_with_providers(
            agent_code=default_code, active_only=True
        )
    return agent_data


class DeviceRepository(BaseRepository):
    """硬件设备资产与绑定状态仓储 (dev_devices)"""

    @staticmethod
    async def _fetch_default_agent_code(conn) -> str:
        row = await conn.fetchrow(
            "SELECT value FROM sys_settings WHERE key = 'device.default_agent_code' AND is_active = TRUE"
        )
        if row and row["value"] is not None:
            parsed = BaseRepository.decode_json_value(row["value"])
            code = str(parsed or "").strip()
            if code:
                return code
        raise RuntimeError(
            "未在 sys_settings 表中配置硬件默认智能体编码 (device.default_agent_code)"
        )

    async def resolve_default_agent_code(self) -> str:
        async with self.acquire() as conn:
            return await self._fetch_default_agent_code(conn)

    @staticmethod
    def _format_device_row(raw: Any) -> Dict[str, Any]:
        item = dict(raw)
        for k in ("agent_id", "created_by", "updated_by"):
            if item.get(k) is not None:
                item[k] = str(item[k])
        return item

    @classmethod
    async def _resolve_default_agent_id(cls, conn) -> uuid.UUID:
        row = await conn.fetchrow(
            """
            SELECT a.id
            FROM ai_agents a
            JOIN sys_settings s
              ON s.key = 'device.default_agent_code'
             AND s.is_active = TRUE
            WHERE a.agent_code = BTRIM(s.value #>> '{}')
              AND a.is_active = TRUE
            LIMIT 1
            """
        )
        if row and row["id"] is not None:
            return row["id"]
        default_code = await cls._fetch_default_agent_code(conn)
        raise RuntimeError(
            f"数据库中未找到激活的硬件默认智能体 (agent_code='{default_code}')"
        )

    async def get_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    d.*,
                    a.agent_code,
                    a.name AS agent_name
                FROM dev_devices d
                LEFT JOIN ai_agents a ON d.agent_id = a.id
                WHERE d.device_id = $1
                """,
                device_id,
            )
            return self._format_device_row(row) if row else None

    async def list_bound_devices(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        where_conds = ["d.is_bound = TRUE"]
        params: List[Any] = []
        has_search = bool(search and search.strip())
        if has_search:
            params.append(f"%{search.strip()}%")
            p = f"${len(params)}"
            where_conds.append(
                f"(d.device_id ILIKE {p} OR COALESCE(d.name, '') ILIKE {p} "
                f"OR COALESCE(d.client_id, '') ILIKE {p} OR COALESCE(d.board_type, '') ILIKE {p} "
                f"OR COALESCE(a.name, '') ILIKE {p} OR COALESCE(a.agent_code, '') ILIKE {p})"
            )

        where_sql = " WHERE " + " AND ".join(where_conds)
        from_sql = "FROM dev_devices d LEFT JOIN ai_agents a ON d.agent_id = a.id"
        count_from_sql = from_sql if has_search else "FROM dev_devices d"

        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(
                    f"SELECT COUNT(*) {count_from_sql}{where_sql}", *params
                )
                or 0
            )
            limit_idx = len(params) + 1
            rows = await conn.fetch(
                f"SELECT d.device_id, COALESCE(d.name, '') AS name, d.client_id, d.board_type, "
                f"d.last_active_at, d.last_ip, d.agent_id::text AS agent_id, d.is_active, "
                f"a.agent_code, a.name AS agent_name "
                f"{from_sql}{where_sql} "
                f"ORDER BY d.bound_at DESC NULLS LAST, d.device_id ASC "
                f"LIMIT ${limit_idx} OFFSET ${limit_idx + 1}",
                *params,
                size,
                offset,
            )
            results = []
            for r in rows:
                item = self._format_device_row(r)
                if item.get("last_active_at"):
                    item["last_active_at"] = int(item["last_active_at"].timestamp())
                results.append(item)
            return total, results

    async def is_client_id_allowed(self, client_id: str) -> bool:
        """检查 client_id 是否已在 sys_dictionaries (dict_type='device_client_id') 中登记且处于启用状态"""
        if not client_id:
            return False
        try:
            async with self.acquire(timeout=3.0) as conn:
                row = await conn.fetchrow(
                    "SELECT 1 FROM sys_dictionaries WHERE dict_type = 'device_client_id' AND item_code = $1 AND is_active = TRUE",
                    client_id,
                    timeout=3.0,
                )
                return row is not None
        except Exception as e:
            logger.error(f"检查 device_client_id 白名单异常: {e}")
            return False

    async def list_pending_devices(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        where_conds = ["is_bound = FALSE", "is_active = TRUE", "bind_code IS NOT NULL"]
        params: List[Any] = []
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            p = f"${len(params)}"
            where_conds.append(
                f"(device_id ILIKE {p} OR bind_code ILIKE {p} "
                f"OR COALESCE(client_id, '') ILIKE {p} OR COALESCE(board_type, '') ILIKE {p} "
                f"OR COALESCE(last_ip, '') ILIKE {p})"
            )

        where_sql = " WHERE " + " AND ".join(where_conds)
        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(
                    f"SELECT COUNT(*) FROM dev_devices{where_sql}", *params
                )
                or 0
            )
            limit_idx = len(params) + 1
            rows = await conn.fetch(
                f"SELECT device_id, bind_code, client_id, board_type, last_ip, updated_at "
                f"FROM dev_devices{where_sql} "
                f"ORDER BY updated_at DESC NULLS LAST, device_id ASC "
                f"LIMIT ${limit_idx} OFFSET ${limit_idx + 1}",
                *params,
                size,
                offset,
            )
            results = []
            for r in rows:
                upd = r["updated_at"]
                results.append(
                    {
                        "device_id": r["device_id"],
                        "bind_code": r["bind_code"],
                        "client_id": r["client_id"],
                        "board_type": r["board_type"],
                        "last_ip": r["last_ip"],
                        "created_at": int(upd.timestamp()) if upd else None,
                    }
                )
            return total, results

    async def register_or_update_pending(
        self,
        device_id: str,
        bind_code: str,
        client_id: str = "",
        client_ip: str = "",
        board_type: str = "Unknown",
    ) -> Dict[str, Any]:
        async with self.acquire() as conn:
            chosen_code = bind_code

            for _ in range(5):
                collision = await conn.fetchval(
                    "SELECT 1 FROM dev_devices WHERE bind_code = $1 AND device_id <> $2 AND is_bound = FALSE LIMIT 1",
                    chosen_code,
                    device_id,
                )
                if not collision:
                    break
                chosen_code = f"{secrets.randbelow(900000) + 100000}"

            sql = """
            INSERT INTO dev_devices (
                device_id, client_id, board_type, bind_code,
                is_bound, last_ip, agent_id, updated_at
            )
            VALUES ($1, $2, COALESCE(NULLIF($3, ''), 'Unknown'), $4, FALSE, $5, NULL, NOW())
            ON CONFLICT (device_id) DO UPDATE SET
                client_id = EXCLUDED.client_id,
                board_type = CASE
                    WHEN EXCLUDED.board_type IS NOT NULL AND EXCLUDED.board_type <> '' AND EXCLUDED.board_type <> 'Unknown'
                    THEN EXCLUDED.board_type
                    ELSE COALESCE(NULLIF(dev_devices.board_type, ''), 'Unknown')
                END,
                bind_code = EXCLUDED.bind_code,
                last_ip = EXCLUDED.last_ip,
                agent_id = NULL,
                updated_at = NOW()
            RETURNING *;
            """
            row = await conn.fetchrow(
                sql, device_id, client_id, board_type, chosen_code, client_ip
            )
            return self._format_device_row(row) if row else {}

    async def bind_device_by_code(
        self,
        bind_code: str,
        name: str = "",
        agent_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        client_id: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        op_uuid = _parse_operator_uuid(operator_id)
        if agent_id is None or not str(agent_id).strip():
            raise ValueError("绑定设备必须指定关联智能体 (agent_id)")
        agent_uuid = self.parse_required_uuid(agent_id, "agent_id")
        clean_name = (name or "").strip()
        async with self.acquire() as conn:
            sql = """
            UPDATE dev_devices
            SET is_bound = TRUE,
                name = $1,
                bound_at = NOW(),
                bind_code = NULL,
                agent_id = $2,
                is_active = COALESCE($3, is_active, TRUE),
                client_id = COALESCE($4, client_id),
                updated_at = NOW(),
                created_by = COALESCE(created_by, $5),
                updated_by = COALESCE($5, updated_by)
            WHERE device_id = (
                SELECT device_id
                FROM dev_devices
                WHERE bind_code = $6
                  AND is_bound = FALSE
                  AND is_active = TRUE
                  AND (updated_at IS NULL OR updated_at >= NOW() - INTERVAL '10 minutes')
                LIMIT 1
            )
              AND is_bound = FALSE
            RETURNING device_id, COALESCE(name, '') AS name, client_id, board_type,
                      last_active_at, last_ip, agent_id::text AS agent_id, is_active;
            """
            row = await conn.fetchrow(
                sql, clean_name, agent_uuid, is_active, client_id, op_uuid, bind_code
            )
            if not row:
                return None
            item = self._format_device_row(row)
            if item.get("last_active_at"):
                item["last_active_at"] = int(item["last_active_at"].timestamp())
            return item

    async def bind_device_by_id(
        self,
        device_id: str,
        name: str = "",
        agent_id: Optional[str] = None,
        is_active: Optional[bool] = None,
        client_id: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        op_uuid = _parse_operator_uuid(operator_id)
        agent_uuid = (
            self.parse_required_uuid(agent_id, "agent_id")
            if agent_id is not None and str(agent_id).strip()
            else None
        )
        clean_name = (name or "").strip()
        async with self.acquire() as conn:
            chosen_agent = agent_uuid or await self._resolve_default_agent_id(conn)

            sql = """
            INSERT INTO dev_devices (device_id, name, is_bound, bound_at, agent_id, is_active, client_id, created_by, updated_by)
            VALUES ($1, $2, TRUE, NOW(), $3, COALESCE($4, TRUE), $5, $6, $6)
            ON CONFLICT (device_id) DO UPDATE SET
                name = EXCLUDED.name,
                is_bound = TRUE,
                bound_at = NOW(),
                bind_code = NULL,
                agent_id = COALESCE($3, dev_devices.agent_id),
                is_active = COALESCE($4, dev_devices.is_active),
                client_id = COALESCE($5, dev_devices.client_id),
                updated_at = NOW(),
                created_by = COALESCE(dev_devices.created_by, $6),
                updated_by = COALESCE($6, dev_devices.updated_by)
            RETURNING device_id, COALESCE(name, '') AS name, client_id, board_type,
                      last_active_at, last_ip, agent_id::text AS agent_id, is_active;
            """
            row = await conn.fetchrow(
                sql, device_id, clean_name, chosen_agent, is_active, client_id, op_uuid
            )
            if not row:
                return None
            item = self._format_device_row(row)
            if item.get("last_active_at"):
                item["last_active_at"] = int(item["last_active_at"].timestamp())
            return item

    async def unbind_device(self, device_id: str) -> tuple[bool, List[str]]:
        """在单事务内物理删除设备及其关联的历史会话、消息、追踪与通知记录，并返回需清理的通知音频文件名"""
        async with self.acquire() as conn:
            async with conn.transaction():
                notif_rows = await conn.fetch(
                    """
                    DELETE FROM dev_notifications
                    WHERE device_id = $1
                    RETURNING audio_file
                    """,
                    device_id,
                )
                await conn.execute(
                    "DELETE FROM ai_chat_sessions WHERE device_id = $1",
                    device_id,
                )
                res = await conn.execute(
                    "DELETE FROM dev_devices WHERE device_id = $1",
                    device_id,
                )
                if "DELETE 1" not in res:
                    return False, []
                audio_files = sorted(
                    {
                        str(r["audio_file"]).strip()
                        for r in notif_rows
                        if r["audio_file"] and str(r["audio_file"]).strip()
                    }
                )
                return True, audio_files

    async def reject_pending_device(
        self, device_id: str, operator_id: Optional[str] = None
    ) -> bool:
        """拒绝未绑定待配对设备，将其在未绑定状态下设置为停用 (is_active=FALSE) 并清除验证码"""
        op_uuid = _parse_operator_uuid(operator_id)
        async with self.acquire() as conn:
            res = await conn.execute(
                "UPDATE dev_devices SET is_active = FALSE, bind_code = NULL, agent_id = NULL, updated_at = NOW(), updated_by = COALESCE($2, updated_by) WHERE device_id = $1 AND is_bound = FALSE",
                device_id,
                op_uuid,
            )
            return "UPDATE 1" in res

    async def update_active(
        self, device_id: str, client_ip: str = "", board_type: Optional[str] = None
    ) -> None:
        clean_bt = (board_type or "").strip()
        effective_bt = clean_bt if clean_bt and clean_bt != "Unknown" else None
        async with self.acquire() as conn:
            await conn.execute(
                """
                UPDATE dev_devices
                SET last_active_at = NOW(),
                    last_ip = COALESCE(NULLIF($1, ''), last_ip),
                    board_type = COALESCE($3, board_type)
                WHERE device_id = $2
                """,
                client_ip,
                device_id,
                effective_bt,
            )

    async def reassign_devices(
        self,
        device_ids: List[str],
        target_agent_id: str,
        operator_id: Optional[str] = None,
    ) -> int:
        """批量重新划拨设备所属智能体"""
        if not device_ids:
            return 0
        target_uuid = self.parse_required_uuid(target_agent_id, "target_agent_id")
        op_uuid = _parse_operator_uuid(operator_id)
        async with self.acquire() as conn:
            res = await conn.execute(
                """
                UPDATE dev_devices
                SET agent_id = $1, updated_at = NOW(), updated_by = COALESCE($3, updated_by)
                WHERE device_id = ANY($2::text[]) AND is_bound = TRUE
                """,
                target_uuid,
                device_ids,
                op_uuid,
            )
            try:
                return int(res.split()[-1])
            except Exception:
                return len(device_ids)

    async def transfer_agent_devices(
        self,
        source_agent_id: str,
        target_agent_id: str,
        operator_id: Optional[str] = None,
    ) -> int:
        """将某智能体下的所有关联设备全量迁移至目标智能体"""
        source_uuid = self.parse_required_uuid(source_agent_id, "source_agent_id")
        target_uuid = self.parse_required_uuid(target_agent_id, "target_agent_id")
        op_uuid = _parse_operator_uuid(operator_id)
        async with self.acquire() as conn:
            res = await conn.execute(
                """
                UPDATE dev_devices
                SET agent_id = $1, updated_at = NOW(), updated_by = COALESCE($3, updated_by)
                WHERE agent_id = $2 AND is_bound = TRUE
                """,
                target_uuid,
                source_uuid,
                op_uuid,
            )
            try:
                return int(res.split()[-1])
            except Exception:
                return 0


class FirmwareRepository(BaseRepository):
    """硬件固件版本发布仓储 (dev_firmwares)"""

    async def list_published_by_board(self, board_type: str) -> List[Dict[str, Any]]:
        try:
            async with self.acquire(timeout=3.0) as conn:
                rows = await conn.fetch(
                    """
                    SELECT id::text AS id, board_type, version, file_name, file_path, file_size_bytes, file_hash
                    FROM dev_firmwares
                    WHERE board_type = $1 AND is_published = TRUE
                    ORDER BY created_at DESC
                    """,
                    board_type,
                    timeout=3.0,
                )
                items = []
                for r in rows:
                    d = dict(r)
                    if d.get("id") is not None:
                        d["id"] = str(d["id"])
                    items.append(d)
                return items
        except Exception as e:
            logger.debug(f"FirmwareRepository.list_published_by_board 跳过 ({board_type}): {e}")
            return []


class NotificationRepository(BaseRepository):
    """设备通知与异步消息下发仓储 (dev_notifications)"""

    async def create_notification(
        self,
        device_id: str,
        message: str,
        category: str = "general",
    ) -> Optional[str]:
        try:
            async with self.acquire(timeout=3.0) as conn:
                row = await conn.fetchrow(
                    "INSERT INTO dev_notifications (device_id, category, message, status) "
                    "VALUES ($1, $2, $3, 'pending') RETURNING id",
                    device_id,
                    category,
                    message,
                    timeout=3.0,
                )
                return str(row["id"]) if row and row["id"] is not None else None
        except Exception as e:
            logger.error(f"NotificationRepository.create_notification 失败 ({device_id}): {e}")
            return None

    async def mark_sent(
        self,
        notification_id: str,
        audio_file: Optional[str] = None,
    ) -> bool:
        notif_uuid = self.parse_optional_uuid(notification_id)
        if notif_uuid is None:
            return False
        try:
            async with self.acquire(timeout=3.0) as conn:
                res = await conn.execute(
                    "UPDATE dev_notifications "
                    "SET status = 'sent', "
                    "    audio_file = COALESCE($2, audio_file), "
                    "    updated_at = NOW() "
                    "WHERE id = $1",
                    notif_uuid,
                    audio_file,
                    timeout=3.0,
                )
                return "UPDATE 1" in res
        except Exception as e:
            logger.error(f"NotificationRepository.mark_sent 失败 ({notification_id}): {e}")
            return False

    async def mark_failed(self, notification_id: str) -> bool:
        notif_uuid = self.parse_optional_uuid(notification_id)
        if notif_uuid is None:
            return False
        try:
            async with self.acquire(timeout=3.0) as conn:
                res = await conn.execute(
                    "UPDATE dev_notifications "
                    "SET status = 'failed', "
                    "    updated_at = NOW() "
                    "WHERE id = $1",
                    notif_uuid,
                    timeout=3.0,
                )
                return "UPDATE 1" in res
        except Exception as e:
            logger.error(f"NotificationRepository.mark_failed 失败 ({notification_id}): {e}")
            return False

    async def reset_status(self, notification_id: str, status: str = "pending") -> bool:
        notif_uuid = self.parse_optional_uuid(notification_id)
        if notif_uuid is None:
            return False
        try:
            async with self.acquire(timeout=3.0) as conn:
                res = await conn.execute(
                    "UPDATE dev_notifications "
                    "SET status = $2, "
                    "    updated_at = NOW() "
                    "WHERE id = $1",
                    notif_uuid,
                    status,
                    timeout=3.0,
                )
                return "UPDATE 1" in res
        except Exception as e:
            logger.error(f"NotificationRepository.reset_status 失败 ({notification_id}): {e}")
            return False

    async def reset_and_get_notification(
        self,
        notification_id: str,
        status: str = "pending",
        expected_status: Optional[str] = "failed",
    ) -> Optional[Dict[str, Any]]:
        """单次原子 UPDATE ... RETURNING 重置通知状态并返回通知详情（默认仅允许从 failed 重置）"""
        notif_uuid = self.parse_optional_uuid(notification_id)
        if notif_uuid is None:
            return None
        try:
            async with self.acquire(timeout=3.0) as conn:
                if expected_status:
                    row = await conn.fetchrow(
                        "UPDATE dev_notifications "
                        "SET status = $2, updated_at = NOW() "
                        "WHERE id = $1 AND status = $3 "
                        "RETURNING id::text AS id, device_id, category, message, status",
                        notif_uuid,
                        status,
                        expected_status,
                        timeout=3.0,
                    )
                else:
                    row = await conn.fetchrow(
                        "UPDATE dev_notifications "
                        "SET status = $2, updated_at = NOW() "
                        "WHERE id = $1 "
                        "RETURNING id::text AS id, device_id, category, message, status",
                        notif_uuid,
                        status,
                        timeout=3.0,
                    )
                if not row:
                    return None
                d = dict(row)
                if d.get("id") is not None:
                    d["id"] = str(d["id"])
                return d
        except Exception as e:
            logger.error(f"NotificationRepository.reset_and_get_notification 失败 ({notification_id}): {e}")
            return None

    async def get_notification(self, notification_id: str) -> Optional[Dict[str, Any]]:
        notif_uuid = self.parse_optional_uuid(notification_id)
        if notif_uuid is None:
            return None
        try:
            async with self.acquire(timeout=3.0) as conn:
                row = await conn.fetchrow(
                    "SELECT id::text AS id, device_id, category, message, audio_file, status, created_at "
                    "FROM dev_notifications WHERE id = $1",
                    notif_uuid,
                    timeout=3.0,
                )
                if not row:
                    return None
                d = dict(row)
                if d.get("id") is not None:
                    d["id"] = str(d["id"])
                return d
        except Exception as e:
            logger.error(f"NotificationRepository.get_notification 失败 ({notification_id}): {e}")
            return None

    async def list_notifications(
        self,
        page: int = 1,
        size: int = 20,
        device_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        try:
            async with self.acquire(timeout=3.0) as conn:
                conditions = []
                params: List[Any] = []
                has_device_kw = bool(device_id and device_id.strip())
                if has_device_kw:
                    params.append(f"%{device_id.strip()}%")
                    p = f"${len(params)}"
                    conditions.append(
                        f"(n.device_id ILIKE {p} OR COALESCE(d.name, '') ILIKE {p})"
                    )
                if status and status.strip():
                    params.append(status.strip())
                    conditions.append(f"n.status = ${len(params)}")

                where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
                count_from = (
                    "FROM dev_notifications n LEFT JOIN dev_devices d ON n.device_id = d.device_id"
                    if has_device_kw
                    else "FROM dev_notifications n"
                )
                count_sql = f"SELECT COUNT(*) {count_from} {where_clause}"
                total = int(await conn.fetchval(count_sql, *params, timeout=3.0) or 0)

                limit_idx = len(params) + 1
                sql = f"""
                    SELECT n.id::text AS id, n.device_id, n.category, n.message,
                           n.status, n.created_at,
                           COALESCE(d.name, '') AS device_name, d.client_id AS device_client_id
                    FROM dev_notifications n
                    LEFT JOIN dev_devices d ON n.device_id = d.device_id
                    {where_clause}
                    ORDER BY n.created_at DESC, n.id DESC
                    LIMIT ${limit_idx} OFFSET ${limit_idx + 1}
                """
                rows = await conn.fetch(sql, *params, size, offset, timeout=3.0)
                results = []
                for r in rows:
                    item = dict(r)
                    if item.get("id") is not None:
                        item["id"] = str(item["id"])
                    if item.get("created_at"):
                        item["created_at"] = int(item["created_at"].timestamp())
                    results.append(item)
                return total, results
        except Exception as e:
            logger.error(f"NotificationRepository.list_notifications 失败: {e}")
            return 0, []
