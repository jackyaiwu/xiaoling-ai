from __future__ import annotations

import os
import asyncpg
import casbin
from config.logger import get_logger
from core.security.casbin.adapter import AsyncpgAdapter

logger = get_logger(__name__)


async def create_enforcer(pool: asyncpg.Pool) -> casbin.AsyncEnforcer:
    """创建并预热 Casbin 异步权限策略执行器"""
    model_path = os.path.join(os.path.dirname(__file__), "model.conf")
    adapter = AsyncpgAdapter(pool)
    enforcer = casbin.AsyncEnforcer(model_path, adapter)
    await enforcer.load_policy()
    logger.info("[Casbin] 权限策略执行器初始化完成，已载入最新策略规则。")
    return enforcer
