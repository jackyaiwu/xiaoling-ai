from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from config.logger import get_logger
from core.db.base import BaseRepository

logger = get_logger(__name__)


class UserRepository(BaseRepository):
    """小灵管理平台用户账户、会话令牌与认证审计仓储 (usr_users / usr_tokens / usr_auth_logs)"""

    @staticmethod
    def _format_user(row: Any) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        data = dict(row)
        if "id" in data and data["id"] is not None:
            data["id"] = str(data["id"])
        if "user_id" in data and data["user_id"] is not None:
            data["user_id"] = str(data["user_id"])
        if "created_by" in data and data["created_by"] is not None:
            data["created_by"] = str(data["created_by"])
        if "updated_by" in data and data["updated_by"] is not None:
            data["updated_by"] = str(data["updated_by"])
        return data

    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return None

        sql = """
            SELECT id, email, status, created_at, updated_at, last_login_at
            FROM usr_users
            WHERE id = $1;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, val_uuid)
            return self._format_user(row)

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        clean_email = email.strip().lower()
        sql = """
            SELECT id, email, password_hash, status, created_at, updated_at, last_login_at
            FROM usr_users
            WHERE email = $1;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, clean_email)
            return self._format_user(row)

    async def create_user(
        self,
        email: str,
        password_hash: Optional[str] = None,
        status: str = "active",
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_email = email.strip().lower()
        clean_status = status if status in ("active", "disabled") else "active"
        op_uuid = self.parse_optional_uuid(operator_id)
        sql = """
            INSERT INTO usr_users (
                email, password_hash, status, last_login_at, created_by, updated_by
            )
            VALUES ($1, $2, $3, NOW(), $4, $4)
            RETURNING id, email, status, created_at, created_by, updated_at, updated_by, last_login_at;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                sql,
                clean_email,
                password_hash,
                clean_status,
                op_uuid,
            )
            formatted = self._format_user(row)
            if not formatted:
                raise RuntimeError("Failed to create user record")
            return formatted

    async def update_last_login(self, user_id: str) -> None:
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return

        async with self.acquire() as conn:
            await conn.execute(
                "UPDATE usr_users SET last_login_at = NOW(), updated_at = NOW() WHERE id = $1;",
                val_uuid,
            )

    async def create_token_record(
        self,
        user_id: str,
        refresh_token_hash: str,
        expires_at: datetime,
        client_platform: Optional[str] = None,
        device_info: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return None

        sql = """
            INSERT INTO usr_tokens (
                user_id, refresh_token_hash, expires_at,
                client_platform, device_info, ip_address
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, user_id, refresh_token_hash, client_platform,
                      device_info, ip_address, is_revoked, revoked_at,
                      expires_at, created_at, last_used_at;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                sql,
                val_uuid,
                refresh_token_hash,
                expires_at,
                client_platform,
                device_info,
                ip_address,
            )
            return self._format_user(row)

    async def get_token_by_hash(self, refresh_token_hash: str) -> Optional[Dict[str, Any]]:
        if not refresh_token_hash:
            return None
        sql = """
            SELECT id, user_id, refresh_token_hash, client_platform,
                   device_info, ip_address, is_revoked, revoked_at,
                   expires_at, created_at, last_used_at
            FROM usr_tokens
            WHERE refresh_token_hash = $1
            LIMIT 1;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, refresh_token_hash)
            return self._format_user(row)

    async def touch_token(self, token_id: str) -> None:
        val_uuid = self.parse_optional_uuid(token_id)
        if not val_uuid:
            return
        async with self.acquire() as conn:
            await conn.execute(
                "UPDATE usr_tokens SET last_used_at = NOW() WHERE id = $1;",
                val_uuid,
            )

    async def revoke_token_by_hash(self, refresh_token_hash: str) -> bool:
        if not refresh_token_hash:
            return False
        sql = """
            UPDATE usr_tokens
            SET is_revoked = TRUE, revoked_at = NOW()
            WHERE refresh_token_hash = $1 AND is_revoked = FALSE;
        """
        async with self.acquire() as conn:
            res = await conn.execute(sql, refresh_token_hash)
            return "UPDATE 1" in res

    async def revoke_all_user_tokens(self, user_id: str) -> int:
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return 0
        sql = """
            UPDATE usr_tokens
            SET is_revoked = TRUE, revoked_at = NOW()
            WHERE user_id = $1 AND is_revoked = FALSE;
        """
        async with self.acquire() as conn:
            res = await conn.execute(sql, val_uuid)
            try:
                return int(res.split(" ")[-1])
            except Exception:
                return 0

    async def cleanup_user_expired_tokens(self, user_id: str) -> int:
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return 0
        sql = """
            DELETE FROM usr_tokens
            WHERE user_id = $1 AND (expires_at < NOW() OR is_revoked = TRUE);
        """
        async with self.acquire() as conn:
            res = await conn.execute(sql, val_uuid)
            try:
                return int(res.split(" ")[-1])
            except Exception:
                return 0

    async def record_auth_log(
        self,
        action: str,
        status: str,
        user_id: Optional[str] = None,
        email: Optional[str] = None,
        provider: Optional[str] = None,
        client_platform: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> None:
        """记录结构化认证事件（异常与原因明细归属日志文件/Graylog，不在数据库存储 error_message）"""
        val_uuid = self.parse_optional_uuid(user_id)

        sql = """
            INSERT INTO usr_auth_logs (
                user_id, email, action, provider, client_platform,
                ip_address, user_agent, status
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8);
        """
        try:
            async with self.acquire() as conn:
                await conn.execute(
                    sql,
                    val_uuid,
                    email,
                    action,
                    provider,
                    client_platform,
                    ip_address,
                    user_agent[:512] if user_agent else None,
                    status,
                )
        except Exception as e:
            logger.warning("Failed to record auth audit log: %s", e)

    async def list_users_paged(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
        status: Optional[str] = None,
    ) -> tuple[int, list[Dict[str, Any]]]:
        """Admin 分页查询系统用户列表（支持按关键词与账号状态筛选）"""
        offset = (page - 1) * size
        where_clauses = []
        params: list[Any] = []

        if search and search.strip():
            params.append(f"%{search.strip().lower()}%")
            where_clauses.append(
                f"(LOWER(email) LIKE ${len(params)} OR id::text LIKE ${len(params)})"
            )

        if status and status.strip():
            params.append(status.strip().lower())
            where_clauses.append(f"status = ${len(params)}")

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        count_sql = f"SELECT COUNT(*) FROM usr_users {where_sql};"
        data_sql = f"""
            SELECT id, email, status, created_at, created_by, updated_at, updated_by, last_login_at
            FROM usr_users
            {where_sql}
            ORDER BY created_at DESC
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2};
        """

        async with self.acquire() as conn:
            total = int(await conn.fetchval(count_sql, *params) or 0)
            rows = await conn.fetch(data_sql, *params, size, offset)
            return total, [self._format_user(r) for r in rows if r]

    async def list_assignable_users_for_role(
        self,
        include_ids: Optional[list[str]] = None,
        limit: int = 500,
    ) -> list[Dict[str, Any]]:
        """获取可供角色穿梭框选择的用户列表（默认全部启用账号 + 当前已关联账号）"""
        extra_uuids = []
        for raw_id in include_ids or []:
            parsed = self.parse_optional_uuid(raw_id)
            if parsed is not None:
                extra_uuids.append(parsed)

        async with self.acquire() as conn:
            if extra_uuids:
                rows = await conn.fetch(
                    """
                    SELECT id, email, status
                    FROM usr_users
                    WHERE status = 'active' OR id = ANY($1::uuid[])
                    ORDER BY email ASC, created_at DESC
                    LIMIT $2;
                    """,
                    extra_uuids,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT id, email, status
                    FROM usr_users
                    WHERE status = 'active'
                    ORDER BY email ASC, created_at DESC
                    LIMIT $1;
                    """,
                    limit,
                )
            return [
                {
                    "id": str(r["id"]),
                    "email": r["email"] or "",
                    "status": r["status"] or "active",
                }
                for r in rows
                if r
            ]

    async def update_user_status_or_password(
        self,
        user_id: str,
        status: Optional[str] = None,
        password_hash: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """修改用户状态或重设密码哈希"""
        val_uuid = self.parse_optional_uuid(user_id)
        if not val_uuid:
            return None

        updates = ["updated_at = NOW()"]
        params: list[Any] = [val_uuid]

        if status:
            params.append(status.strip())
            updates.append(f"status = ${len(params)}")
        if password_hash:
            params.append(password_hash)
            updates.append(f"password_hash = ${len(params)}")
        op_uuid = self.parse_optional_uuid(operator_id)
        if op_uuid is not None:
            params.append(op_uuid)
            updates.append(f"updated_by = ${len(params)}")

        sql = f"""
            UPDATE usr_users
            SET {', '.join(updates)}
            WHERE id = $1
            RETURNING id, email, status, created_at, created_by, updated_at, updated_by, last_login_at;
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, *params)
            return self._format_user(row)
