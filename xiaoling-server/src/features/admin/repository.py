from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple
from core.db.base import BaseRepository

_COLON_PARAM_RE = re.compile(r":[a-zA-Z0-9_]+")


class AdminRepository(BaseRepository):
    """受控 API 端点与系统角色元数据仓储"""

    async def upsert_endpoints(self, endpoints: List[Dict[str, Any]]) -> Tuple[int, bool]:
        if not endpoints:
            return 0, False
        upsert_sql = """
            INSERT INTO sys_api_endpoints (id, endpoint, action, summary, description)
            VALUES ($1::uuid, $2, $3, $4, $5)
            ON CONFLICT (endpoint, action) DO UPDATE
            SET summary = EXCLUDED.summary,
                description = EXCLUDED.description;
        """
        records = [
            (
                uuid.UUID(item["id"]),
                item["endpoint"],
                item["action"],
                item["summary"],
                item["description"],
            )
            for item in endpoints
        ]
        legacy_migrations: List[Tuple[str, str, str]] = []
        seen_legacy: set[Tuple[str, str]] = set()
        for item in endpoints:
            new_ep = item["endpoint"]
            act = item["action"]
            if ":" in new_ep and act != "*":
                old_ep = _COLON_PARAM_RE.sub("*", new_ep)
                if old_ep != new_ep and (old_ep, act) not in seen_legacy:
                    seen_legacy.add((old_ep, act))
                    legacy_migrations.append((old_ep, new_ep, act))

        active_keys = [f"{item['endpoint']}::{item['action']}" for item in endpoints]
        rules_mutated = False
        async with self.acquire() as conn:
            if legacy_migrations:
                old_eps = [m[0] for m in legacy_migrations]
                new_eps = [m[1] for m in legacy_migrations]
                mig_acts = [m[2] for m in legacy_migrations]
                await conn.execute(
                    """
                    WITH mig(old_ep, new_ep, act) AS (
                        SELECT * FROM UNNEST($1::text[], $2::text[], $3::text[])
                    )
                    UPDATE sys_api_endpoints ep
                    SET endpoint = mig.new_ep
                    FROM mig
                    WHERE ep.endpoint = mig.old_ep
                      AND ep.action = mig.act
                      AND NOT EXISTS (
                          SELECT 1 FROM sys_api_endpoints ex
                          WHERE ex.endpoint = mig.new_ep AND ex.action = mig.act
                      );
                    """,
                    old_eps,
                    new_eps,
                    mig_acts,
                )
                migrated_rules = await conn.fetch(
                    """
                    WITH mig(old_ep, new_ep, act) AS (
                        SELECT * FROM UNNEST($1::text[], $2::text[], $3::text[])
                    )
                    UPDATE sys_casbin_rules r
                    SET v1 = mig.new_ep
                    FROM mig
                    WHERE r.ptype = 'p'
                      AND r.v1 = mig.old_ep
                      AND r.v2 = mig.act
                      AND NOT EXISTS (
                          SELECT 1 FROM sys_casbin_rules ex
                          WHERE ex.ptype = 'p'
                            AND ex.v0 IS NOT DISTINCT FROM r.v0
                            AND ex.v1 = mig.new_ep
                            AND ex.v2 = mig.act
                      )
                    RETURNING r.id;
                    """,
                    old_eps,
                    new_eps,
                    mig_acts,
                )
                if isinstance(migrated_rules, list) and migrated_rules:
                    rules_mutated = True

            await conn.executemany(upsert_sql, records)
            stale_rows = await conn.fetch(
                """
                DELETE FROM sys_api_endpoints
                WHERE (endpoint || '::' || action) <> ALL($1::text[])
                RETURNING endpoint, action;
                """,
                active_keys,
            )
            if isinstance(stale_rows, list) and stale_rows:
                stale_pairs = [
                    f"{r['endpoint']}::{r['action']}"
                    for r in stale_rows
                    if isinstance(r, dict) or hasattr(r, "__getitem__")
                ]
                if stale_pairs:
                    deleted_rules = await conn.fetch(
                        """
                        DELETE FROM sys_casbin_rules
                        WHERE ptype = 'p'
                          AND v1 <> '/*'
                          AND (v1 || '::' || v2) = ANY($1::text[])
                        RETURNING id;
                        """,
                        stale_pairs,
                    )
                    if isinstance(deleted_rules, list) and deleted_rules:
                        rules_mutated = True
        return len(records), rules_mutated

    async def list_endpoints(self) -> List[Dict[str, Any]]:
        query = """
            SELECT id::text AS id, endpoint, action, summary
            FROM sys_api_endpoints;
        """
        async with self.acquire() as conn:
            rows = await conn.fetch(query)
            return [dict(r) for r in rows]

    async def list_endpoints_paged(
        self,
        page: int = 1,
        size: int = 200,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        async with self.acquire() as conn:
            total = int(await conn.fetchval("SELECT COUNT(*) FROM sys_api_endpoints;") or 0)
            rows = await conn.fetch(
                """
                SELECT id::text AS id, endpoint, action, summary, description
                FROM sys_api_endpoints
                ORDER BY endpoint ASC, action ASC
                LIMIT $1 OFFSET $2;
                """,
                size,
                offset,
            )
            return total, [dict(r) for r in rows]

    async def get_endpoints_by_ids(self, endpoint_ids: List[str]) -> List[Dict[str, Any]]:
        valid_uuids = []
        for eid in endpoint_ids:
            try:
                valid_uuids.append(uuid.UUID(eid))
            except ValueError:
                continue
        if not valid_uuids:
            return []

        query = """
            SELECT endpoint, action
            FROM sys_api_endpoints
            WHERE id = ANY($1::uuid[]);
        """
        async with self.acquire() as conn:
            rows = await conn.fetch(query, valid_uuids)
            return [dict(r) for r in rows]

    async def ensure_builtin_roles(self) -> None:
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO sys_roles (role_code, role_name, description, is_system)
                VALUES
                    ('admin', '超级管理员', '系统内置最高管理角色，拥有全系统所有接口的完全控制权限', TRUE),
                    ('user', '普通用户', '系统内置标准成员角色，拥有访问个人中心的基础权限', TRUE)
                ON CONFLICT (role_code) DO NOTHING;
                """
            )

    async def list_roles_paged(
        self, page: int, size: int, search: Optional[str] = None
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        kw = (search or "").strip()
        async with self.acquire() as conn:
            if kw:
                pattern = f"%{kw}%"
                total = int(
                    await conn.fetchval(
                        """
                        SELECT COUNT(*) FROM sys_roles
                        WHERE role_code ILIKE $1
                           OR role_name ILIKE $1
                           OR COALESCE(description, '') ILIKE $1;
                        """,
                        pattern,
                    )
                    or 0
                )
                rows = await conn.fetch(
                    """
                    SELECT role_code, role_name, description, is_system, updated_at
                    FROM sys_roles
                    WHERE role_code ILIKE $1
                       OR role_name ILIKE $1
                       OR COALESCE(description, '') ILIKE $1
                    ORDER BY is_system DESC, role_code ASC
                    LIMIT $2 OFFSET $3;
                    """,
                    pattern,
                    size,
                    offset,
                )
            else:
                total = int(await conn.fetchval("SELECT COUNT(*) FROM sys_roles;") or 0)
                rows = await conn.fetch(
                    """
                    SELECT role_code, role_name, description, is_system, updated_at
                    FROM sys_roles
                    ORDER BY is_system DESC, role_code ASC
                    LIMIT $1 OFFSET $2;
                    """,
                    size,
                    offset,
                )
            return total, [dict(r) for r in rows]

    async def list_role_names(self) -> List[Dict[str, Any]]:
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT role_code, role_name, is_system
                FROM sys_roles
                ORDER BY is_system DESC, role_code ASC;
                """
            )
            return [
                {
                    "role_code": r["role_code"],
                    "role_name": r["role_name"],
                    "is_system": bool(r["is_system"]),
                }
                for r in rows
            ]

    async def get_role(self, role_code: str) -> Optional[Dict[str, Any]]:
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT role_code, role_name, description, is_system FROM sys_roles WHERE role_code = $1;",
                role_code,
            )
            return dict(row) if row else None

    async def insert_role(
        self,
        role_code: str,
        role_name: str,
        description: str = "",
        operator_id: Optional[str] = None,
    ) -> None:
        op_uuid = self.parse_optional_uuid(operator_id)
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO sys_roles (role_code, role_name, description, is_system, created_by, updated_by)
                VALUES ($1, $2, $3, FALSE, $4, $4);
                """,
                role_code,
                role_name,
                description,
                op_uuid,
            )

    async def update_role_metadata(
        self,
        role_code: str,
        role_name: Optional[str] = None,
        description: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> None:
        updates = []
        params: List[Any] = []
        if role_name is not None:
            params.append(role_name.strip())
            updates.append(f"role_name = ${len(params)}")
        if description is not None:
            params.append(description)
            updates.append(f"description = ${len(params)}")
        if not updates:
            return

        op_uuid = self.parse_optional_uuid(operator_id)
        params.append(op_uuid)
        updates.append(f"updated_by = COALESCE(${len(params)}, updated_by)")
        updates.append("updated_at = NOW()")
        params.append(role_code)

        async with self.acquire() as conn:
            await conn.execute(
                f"UPDATE sys_roles SET {', '.join(updates)} WHERE role_code = ${len(params)};",
                *params,
            )

    async def delete_role(self, role_code: str) -> None:
        async with self.acquire() as conn:
            await conn.execute("DELETE FROM sys_roles WHERE role_code = $1;", role_code)
