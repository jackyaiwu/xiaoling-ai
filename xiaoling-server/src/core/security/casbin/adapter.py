from __future__ import annotations

import re
from typing import List
import asyncpg
import casbin
from casbin.persist import load_policy_line
from casbin.persist.adapters.asyncio import AsyncAdapter, AsyncBatchAdapter
from config.logger import get_logger

logger = get_logger(__name__)

_TABLE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


class AsyncpgAdapter(AsyncAdapter, AsyncBatchAdapter):
    """Casbin 异步持久化适配器（基于显式注入的 asyncpg 连接池，纯增量无 TRUNCATE）"""

    def __init__(self, pool: asyncpg.Pool, table_name: str = "sys_casbin_rules"):
        if pool is None:
            raise ValueError("AsyncpgAdapter requires a valid asyncpg.Pool instance")
        clean_table = (table_name or "").strip()
        if not clean_table or not _TABLE_IDENT_RE.match(clean_table):
            raise ValueError(f"Invalid Casbin SQL table identifier: {table_name!r}")
        self._pool = pool
        self._table_name = clean_table

    async def load_policy(self, model: casbin.Model) -> None:
        sql = f"SELECT ptype, v0, v1, v2, v3, v4, v5 FROM {self._table_name} ORDER BY id ASC;"
        async with self._pool.acquire(timeout=10.0) as conn:
            rows = await conn.fetch(sql)
            for row in rows:
                ptype = row["ptype"]
                v_list = [row[f"v{i}"] for i in range(6) if row[f"v{i}"] is not None]
                load_policy_line(", ".join([ptype] + v_list), model)
            logger.debug(f"[Casbin] 已从 {self._table_name} 加载 {len(rows)} 条权限策略规则")

    async def save_policy(self, model: casbin.Model) -> bool:
        raise RuntimeError(
            "多副本环境严禁调用全量 save_policy (全表清空重写)，请使用 add_policy / add_policies / remove_policy / remove_filtered_policy 增量策略接口"
        )

    async def add_policy(self, sec: str, ptype: str, rule: List[str]) -> bool:
        v = [rule[i] if i < len(rule) else None for i in range(6)]
        insert_sql = (
            f"INSERT INTO {self._table_name} (ptype, v0, v1, v2, v3, v4, v5) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING;"
        )
        try:
            async with self._pool.acquire(timeout=10.0) as conn:
                await conn.execute(insert_sql, ptype, *v)
            return True
        except Exception as e:
            logger.error(f"[Casbin] 新增策略失败 ({ptype}, {rule}): {e}")
            return False

    async def add_policies(self, sec: str, ptype: str, rules: List[List[str]]) -> bool:
        if not rules:
            return True
        rows = [(ptype, *[rule[i] if i < len(rule) else None for i in range(6)]) for rule in rules]
        insert_sql = (
            f"INSERT INTO {self._table_name} (ptype, v0, v1, v2, v3, v4, v5) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING;"
        )
        try:
            async with self._pool.acquire(timeout=10.0) as conn:
                await conn.executemany(insert_sql, rows)
            return True
        except Exception as e:
            logger.error(f"[Casbin] 批量新增策略失败 ({ptype}): {e}")
            return False

    async def remove_policy(self, sec: str, ptype: str, rule: List[str]) -> bool:
        conditions = ["ptype = $1"]
        params: list = [ptype]
        for i, val in enumerate(rule):
            if i < 6 and val is not None:
                conditions.append(f"v{i} = ${len(params) + 1}")
                params.append(val)

        sql = f"DELETE FROM {self._table_name} WHERE {' AND '.join(conditions)};"
        try:
            async with self._pool.acquire(timeout=10.0) as conn:
                await conn.execute(sql, *params)
            return True
        except Exception as e:
            logger.error(f"[Casbin] 删除策略失败 ({ptype}, {rule}): {e}")
            return False

    async def remove_policies(self, sec: str, ptype: str, rules: List[List[str]]) -> bool:
        if not rules:
            return True
        delete_sql = (
            f"DELETE FROM {self._table_name} "
            "WHERE ptype = $1 "
            "  AND COALESCE(v0, '') = COALESCE($2, '') "
            "  AND COALESCE(v1, '') = COALESCE($3, '') "
            "  AND COALESCE(v2, '') = COALESCE($4, '') "
            "  AND COALESCE(v3, '') = COALESCE($5, '') "
            "  AND COALESCE(v4, '') = COALESCE($6, '') "
            "  AND COALESCE(v5, '') = COALESCE($7, '');"
        )
        rows = [(ptype, *[rule[i] if i < len(rule) else None for i in range(6)]) for rule in rules]
        try:
            async with self._pool.acquire(timeout=10.0) as conn:
                await conn.executemany(delete_sql, rows)
            return True
        except Exception as e:
            logger.error(f"[Casbin] 批量删除策略失败 ({ptype}): {e}")
            return False

    async def remove_filtered_policy(
        self, sec: str, ptype: str, field_index: int, *field_values: str
    ) -> bool:
        conditions = ["ptype = $1"]
        params: list = [ptype]
        for i, val in enumerate(field_values):
            idx = field_index + i
            if idx < 6 and val:
                conditions.append(f"v{idx} = ${len(params) + 1}")
                params.append(val)

        sql = f"DELETE FROM {self._table_name} WHERE {' AND '.join(conditions)};"
        try:
            async with self._pool.acquire(timeout=10.0) as conn:
                await conn.execute(sql, *params)
            return True
        except Exception as e:
            logger.error(f"[Casbin] 过滤删除策略失败 ({ptype}, {field_values}): {e}")
            return False
