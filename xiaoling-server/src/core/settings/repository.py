from __future__ import annotations

from typing import Any, Dict, List, Optional

from config.logger import get_logger
from core.db.base import BaseRepository

logger = get_logger(__name__)


class SettingsRepository(BaseRepository):
    """系统全局动态配置字典仓储 (sys_settings & sys_dictionaries)"""

    @staticmethod
    def _format_setting_row(row: Any) -> Dict[str, Any]:
        return {
            "key": row["key"],
            "value": BaseRepository.decode_json_value(row["value"]),
            "description": row["description"] or "",
            "is_active": bool(row["is_active"]) if row["is_active"] is not None else True,
            "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
            "created_by": str(row["created_by"]) if row.get("created_by") else None,
            "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
            "updated_by": str(row["updated_by"]) if row.get("updated_by") else None,
        }

    async def get_all_settings(self, active_only: bool = True) -> Dict[str, Any]:
        """查询全部系统动态配置，默认仅返回启用中 (is_active = TRUE) 的配置项"""
        async with self.acquire() as conn:
            if active_only:
                rows = await conn.fetch(
                    "SELECT key, value FROM sys_settings WHERE is_active = TRUE ORDER BY key ASC"
                )
            else:
                rows = await conn.fetch(
                    "SELECT key, value FROM sys_settings ORDER BY key ASC"
                )
            return {r["key"]: self.decode_json_value(r["value"]) for r in rows}

    async def get_setting(self, key: str, default: Any = None, active_only: bool = True) -> Any:
        """根据 key 获取配置值；若配置不存在或已被停用 (is_active = FALSE)，自动回退 default 默认值"""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT value, is_active FROM sys_settings WHERE key = $1", key
            )
            if not row or row["value"] is None:
                return default
            if active_only and not bool(row["is_active"]):
                return default
            return self.decode_json_value(row["value"])

    async def get_setting_with_meta(self, key: str) -> Optional[Dict[str, Any]]:
        """根据 key 获取配置项的完整元数据（含原始 updated_at datetime 对象，用于时效性安全校验如 48h 审核窗口过期）"""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT key, value, is_active, updated_at FROM sys_settings WHERE key = $1",
                key,
            )
            if not row:
                return None
            return {
                "key": row["key"],
                "value": self.decode_json_value(row["value"]),
                "is_active": bool(row["is_active"]) if row["is_active"] is not None else True,
                "updated_at": row["updated_at"],
            }

    async def list_settings(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
    ) -> tuple[int, List[Dict[str, Any]]]:
        """管理员分页列表查询：返回系统配置（支持按 key / description 搜索）"""
        offset = (page - 1) * size
        where_conds = []
        params: List[Any] = []
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            sp = f"${len(params)}"
            where_conds.append(f"(key ILIKE {sp} OR COALESCE(description, '') ILIKE {sp})")

        where_sql = f" WHERE {' AND '.join(where_conds)}" if where_conds else ""
        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(f"SELECT COUNT(*) FROM sys_settings{where_sql}", *params) or 0
            )
            limit_idx = len(params) + 1
            rows = await conn.fetch(
                f"SELECT key, value, description, is_active, created_at, created_by, updated_at, updated_by "
                f"FROM sys_settings{where_sql} ORDER BY key ASC LIMIT ${limit_idx} OFFSET ${limit_idx + 1}",
                *params,
                size,
                offset,
            )
            return total, [self._format_setting_row(r) for r in rows]

    async def upsert_setting(
        self,
        key: str,
        value: Any,
        description: Optional[str] = None,
        is_active: bool = True,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        op_uuid = self.parse_optional_uuid(operator_id)
        sql = """
        INSERT INTO sys_settings (key, value, description, is_active, created_at, created_by, updated_at, updated_by)
        VALUES ($1, $2, COALESCE($3, ''), $4, NOW(), $5, NOW(), $5)
        ON CONFLICT (key) DO UPDATE SET
            value = EXCLUDED.value,
            description = COALESCE($3, sys_settings.description),
            is_active = EXCLUDED.is_active,
            updated_at = NOW(),
            updated_by = COALESCE($5, sys_settings.updated_by)
        RETURNING key, value, description, is_active, created_at, created_by, updated_at, updated_by;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, key, value, description, is_active, op_uuid)
            return self._format_setting_row(row)

    async def update_setting_with_key(
        self,
        old_key: str,
        new_key: str,
        value: Any = None,
        description: Optional[str] = None,
        is_active: Optional[bool] = None,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """更新配置项，支持局部修改 is_active 启停状态、描述与重命名 key（包含防重冲突检测）"""
        clean_old = old_key.strip()
        clean_new = new_key.strip()
        if not clean_new:
            raise ValueError("配置键 (key) 不能为空")
        op_uuid = self.parse_optional_uuid(operator_id)

        async with self.acquire() as conn:
            if clean_old != clean_new:
                async with conn.transaction():
                    conflict = await conn.fetchrow(
                        "SELECT key FROM sys_settings WHERE key = $1", clean_new
                    )
                    if conflict:
                        raise ValueError(f"配置键 [{clean_new}] 已存在，无法重命名覆盖")
                    sql = """
                    UPDATE sys_settings
                    SET key = $1, value = COALESCE($2, value), description = COALESCE($3, description),
                        is_active = COALESCE($4, is_active), updated_at = NOW(), updated_by = COALESCE($6, updated_by)
                    WHERE key = $5
                    RETURNING key, value, description, is_active, updated_at;
                    """
                    row = await conn.fetchrow(sql, clean_new, value, description, is_active, clean_old, op_uuid)
            else:
                sql = """
                UPDATE sys_settings
                SET value = COALESCE($1, value), description = COALESCE($2, description),
                    is_active = COALESCE($3, is_active), updated_at = NOW(), updated_by = COALESCE($5, updated_by)
                WHERE key = $4
                RETURNING key, value, description, is_active, updated_at;
                """
                row = await conn.fetchrow(sql, value, description, is_active, clean_old, op_uuid)

            if not row:
                raise ValueError(f"目标配置项 [{clean_old}] 不存在")
            return self._format_setting_row(row)

    async def delete_setting(self, key: str) -> bool:
        """从 sys_settings 表中彻底删除指定配置项"""
        clean_key = key.strip()
        async with self.acquire() as conn:
            res = await conn.execute("DELETE FROM sys_settings WHERE key = $1;", clean_key)
            return res != "DELETE 0"

    # =========================================================================
    # 通用极简数据字典 (sys_dictionaries)
    # =========================================================================
    async def list_dict_types(self) -> List[str]:
        """获取全系统所有字典分类编码列表 (按 dict_type 升序排列)"""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                "SELECT DISTINCT dict_type FROM sys_dictionaries ORDER BY dict_type ASC"
            )
            return [r["dict_type"] for r in rows]

    async def list_dict_items(
        self,
        dict_type: Optional[str] = None,
        active_only: bool = True,
        search: Optional[str] = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[int, List[Dict[str, Any]]]:
        """分页查询字典项，按 dict_type, item_code 字典序升序排列"""
        offset = (page - 1) * size
        where_conds = []
        params: List[Any] = []
        if dict_type:
            params.append(dict_type.strip())
            where_conds.append(f"dict_type = ${len(params)}")
        if active_only:
            where_conds.append("is_active = TRUE")
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            sp = f"${len(params)}"
            where_conds.append(f"(dict_type ILIKE {sp} OR item_code ILIKE {sp})")

        where_sql = f" WHERE {' AND '.join(where_conds)}" if where_conds else ""
        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(f"SELECT COUNT(*) FROM sys_dictionaries{where_sql}", *params) or 0
            )
            limit_idx = len(params) + 1
            sql = (
                f"SELECT id::text AS id, dict_type, item_code, is_active, created_at, updated_at "
                f"FROM sys_dictionaries{where_sql} ORDER BY dict_type ASC, item_code ASC "
                f"LIMIT ${limit_idx} OFFSET ${limit_idx + 1}"
            )
            rows = await conn.fetch(sql, *params, size, offset)
            items = []
            for r in rows:
                d = dict(r)
                if d.get("id") is not None:
                    d["id"] = str(d["id"])
                items.append(d)
            return total, items

    async def create_dict_item(
        self,
        dict_type: str,
        item_code: str,
        is_active: bool = True,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """新建字典项"""
        op_uuid = self.parse_optional_uuid(operator_id)
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO sys_dictionaries (dict_type, item_code, is_active, created_at, created_by, updated_at, updated_by) "
                "VALUES ($1, $2, $3, NOW(), $4, NOW(), $4) "
                "RETURNING id::text AS id, dict_type, item_code, is_active, created_at, updated_at",
                dict_type.strip(),
                item_code.strip(),
                bool(is_active),
                op_uuid,
            )
            d = dict(row)
            if d.get("id") is not None:
                d["id"] = str(d["id"])
            return d

    async def update_dict_item(
        self,
        item_id: str,
        item_code: Optional[str] = None,
        is_active: Optional[bool] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """更新字典项标识或启停状态"""
        item_uuid = self.parse_optional_uuid(item_id)
        if item_uuid is None:
            return None
        updates = []
        params = []
        if item_code is not None:
            params.append(item_code.strip())
            updates.append(f"item_code = ${len(params)}")
        if is_active is not None:
            params.append(bool(is_active))
            updates.append(f"is_active = ${len(params)}")
        if not updates:
            return None
        op_uuid = self.parse_optional_uuid(operator_id)
        params.append(op_uuid)
        updates.append(f"updated_by = COALESCE(${len(params)}, updated_by)")
        updates.append("updated_at = NOW()")
        params.append(item_uuid)
        sql = (
            f"UPDATE sys_dictionaries SET {', '.join(updates)} "
            f"WHERE id = ${len(params)} "
            f"RETURNING id::text AS id, dict_type, item_code, is_active, created_at, updated_at"
        )
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, *params)
            if not row:
                return None
            d = dict(row)
            if d.get("id") is not None:
                d["id"] = str(d["id"])
            return d

    async def delete_dict_item(self, item_id: str) -> bool:
        """删除字典项（若被模型服务商外键引用则抛出 ValueError 友好拦截）"""
        import asyncpg

        item_uuid = self.parse_optional_uuid(item_id)
        if item_uuid is None:
            return False
        try:
            async with self.acquire() as conn:
                res = await conn.execute("DELETE FROM sys_dictionaries WHERE id = $1", item_uuid)
                return "DELETE 1" in res
        except asyncpg.ForeignKeyViolationError as exc:
            raise ValueError("该字典项正在被模型服务商配置引用使用中，无法删除") from exc
