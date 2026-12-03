from __future__ import annotations

import json
import re
import asyncpg
from config.schema import DatabaseConfig
from config.logger import get_logger

logger = get_logger(__name__)

_SQL_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def validate_sql_identifier(name: str, label: str = "identifier") -> str:
    clean = (name or "").strip()
    if not clean or not _SQL_IDENT_RE.match(clean):
        raise ValueError(f"非法 SQL 标识符 ({label}): {name!r}")
    return clean


async def create_db_pool(db_cfg: DatabaseConfig) -> asyncpg.Pool:
    """创建并初始化异步 PostgreSQL 连接池（Fail-Fast，失败直接抛出异常）"""
    safe_schema = validate_sql_identifier(db_cfg.schema_name, "schema_name")
    logger.info(
        f"正在连接 PostgreSQL 数据库 [{db_cfg.user}@{db_cfg.host}:{db_cfg.port}/{db_cfg.database}] "
        f"(schema: {safe_schema})..."
    )

    async def init_connection(conn: asyncpg.Connection) -> None:
        await conn.set_type_codec(
            "jsonb",
            encoder=json.dumps,
            decoder=json.loads,
            schema="pg_catalog",
        )

    pool = await asyncpg.create_pool(
        host=db_cfg.host,
        port=db_cfg.port,
        user=db_cfg.user,
        password=db_cfg.password,
        database=db_cfg.database,
        min_size=db_cfg.min_pool_size,
        max_size=db_cfg.max_pool_size,
        server_settings={"search_path": safe_schema},
        init=init_connection,
        timeout=10.0,
        command_timeout=30.0,
        max_inactive_connection_lifetime=300.0,
    )
    logger.info("PostgreSQL 数据库连接池初始化成功！")
    return pool


async def close_db_pool(pool: asyncpg.Pool | None) -> None:
    """优雅关闭数据库连接池"""
    if pool is None:
        return
    try:
        if not getattr(pool, "_closed", False):
            await pool.close()
            logger.info("PostgreSQL 数据库连接池已安全关闭")
    except Exception as e:
        logger.warning(f"关闭数据库连接池时发生异常: {e}")
