from __future__ import annotations

from collections import OrderedDict
import datetime
import hmac
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional
import asyncpg
import httpx

from config.schema import VoiceAIConfig
from config.logger import get_logger

logger = get_logger(__name__)

if TYPE_CHECKING:
    import casbin
    from features.device.registry import DeviceRegistry
    from features.device.voice.connection import ConnectionHandler


class EmailCodeStore:
    """
    分布式与内存双模邮箱一次性验证码存储 (SEC-10)：
    - 优先基于 PostgreSQL sys_verify_codes 表实现多副本 Pod 共享与分布式互斥；
    - 当未注入 db_pool（如离线单元测试场景）时平滑回退至应用级内存字典；
    - 使用 secrets.randbelow 密码学安全随机源生成 6 位数字验证码；
    - 使用 hmac.compare_digest 常量时间比对；
    - 单验证码连续输错达 max_failures (默认 5 次) 立即作废销毁，阻断枚举爆破；
    - 内置 60 秒频控防刷与 5 分钟 TTL 过期策略。
    """

    def __init__(
        self,
        pool: Optional[asyncpg.Pool] = None,
        ttl_seconds: int = 300,
        cooldown_seconds: int = 60,
        max_failures: int = 5,
        max_entries: int = 10000,
    ):
        self._pool = pool
        self._ttl = ttl_seconds
        self._cooldown = cooldown_seconds
        self._max_failures = max_failures
        self._max_entries = max_entries
        # 本地内存回退存储: email -> (code, expires_at, fail_count)
        self._codes: OrderedDict[str, tuple[str, float, int]] = OrderedDict()

    def set_pool(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    def _evict_if_needed(self, now: float) -> None:
        if len(self._codes) < self._max_entries:
            return
        expired = [k for k, (_, exp, _) in self._codes.items() if now > exp]
        for k in expired:
            self._codes.pop(k, None)
        while len(self._codes) >= self._max_entries:
            self._codes.popitem(last=False)

    # --------------------------------------------------------------------------
    # 异步分布式持久化接口 (生产环境多 Pod 协同使用)
    # --------------------------------------------------------------------------
    async def can_send_code(self, email: str) -> bool:
        clean = email.strip().lower()
        if self._pool is None:
            return self.can_send(clean)

        sql = "SELECT expires_at FROM sys_verify_codes WHERE email = $1;"
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(sql, clean)
                if not row:
                    return True
                exp_dt = row["expires_at"]
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=datetime.timezone.utc)
                now_dt = datetime.datetime.now(datetime.timezone.utc)
                remaining = (exp_dt - now_dt).total_seconds()
                return remaining <= (self._ttl - self._cooldown)
        except Exception as e:
            logger.warning(f"[EmailCodeStore] 检查频控异常，回退本地内存: {e}")
            return self.can_send(clean)

    async def generate_code(self, email: str) -> str:
        clean = email.strip().lower()
        code = f"{secrets.randbelow(900000) + 100000}"
        if self._pool is None:
            # 同步更新本地内存字典
            now = time.time()
            self._evict_if_needed(now)
            self._codes[clean] = (code, now + self._ttl, 0)
            self._codes.move_to_end(clean)
            return code

        now_dt = datetime.datetime.now(datetime.timezone.utc)
        exp_dt = now_dt + datetime.timedelta(seconds=self._ttl)
        sql = """
            INSERT INTO sys_verify_codes (email, code, expires_at, fail_count, created_at, updated_at)
            VALUES ($1, $2, $3, 0, $4, $4)
            ON CONFLICT (email) DO UPDATE SET
                code = EXCLUDED.code,
                expires_at = EXCLUDED.expires_at,
                fail_count = 0,
                updated_at = EXCLUDED.updated_at;
        """
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(sql, clean, code, exp_dt, now_dt)
            # 同步更新一份到本地内存备用
            now = time.time()
            self._codes[clean] = (code, now + self._ttl, 0)
            return code
        except Exception as e:
            logger.warning(f"[EmailCodeStore] 保存验证码至 DB 异常，回退本地内存: {e}")
            now = time.time()
            self._evict_if_needed(now)
            self._codes[clean] = (code, now + self._ttl, 0)
            self._codes.move_to_end(clean)
            return code

    async def verify_code(self, email: str, code: Optional[str]) -> bool:
        if not code or not str(code).strip():
            return False
        clean_email = email.strip().lower()
        target_code = str(code).strip()

        if self._pool is None:
            return self.verify_and_consume(clean_email, target_code)

        sql = "SELECT code, expires_at, fail_count FROM sys_verify_codes WHERE email = $1;"
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(sql, clean_email)
                if not row:
                    # DB 未查到，检查本地内存是否有一份（防止极端网络抖动）
                    return self.verify_and_consume(clean_email, target_code)

                now_dt = datetime.datetime.now(datetime.timezone.utc)
                exp_dt = row["expires_at"]
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=datetime.timezone.utc)

                if now_dt > exp_dt:
                    await conn.execute("DELETE FROM sys_verify_codes WHERE email = $1;", clean_email)
                    self._codes.pop(clean_email, None)
                    return False

                stored_code = str(row["code"]).strip()
                fail_count = row["fail_count"]

                if hmac.compare_digest(stored_code.encode("utf-8"), target_code.encode("utf-8")):
                    # 验证成功，立即单次消费作废
                    await conn.execute("DELETE FROM sys_verify_codes WHERE email = $1;", clean_email)
                    self._codes.pop(clean_email, None)
                    return True

                fail_count += 1
                if fail_count >= self._max_failures:
                    await conn.execute("DELETE FROM sys_verify_codes WHERE email = $1;", clean_email)
                    self._codes.pop(clean_email, None)
                else:
                    await conn.execute(
                        "UPDATE sys_verify_codes SET fail_count = $1, updated_at = $2 WHERE email = $3;",
                        fail_count,
                        now_dt,
                        clean_email,
                    )
                    self._codes[clean_email] = (stored_code, exp_dt.timestamp(), fail_count)
                return False
        except Exception as e:
            logger.warning(f"[EmailCodeStore] DB 校验验证码异常，回退本地内存: {e}")
            return self.verify_and_consume(clean_email, target_code)

    async def clear_code(self, email: str) -> None:
        clean = email.strip().lower()
        self._codes.pop(clean, None)
        if self._pool is not None:
            try:
                async with self._pool.acquire() as conn:
                    await conn.execute("DELETE FROM sys_verify_codes WHERE email = $1;", clean)
            except Exception as e:
                logger.warning(f"[EmailCodeStore] DB 删除验证码异常: {e}")

    async def save_code(self, email: str, code: str, ttl_seconds: Optional[int] = None) -> None:
        clean = email.strip().lower()
        ttl = ttl_seconds if ttl_seconds is not None else self._ttl
        self.save(clean, code, ttl)
        if self._pool is not None:
            now_dt = datetime.datetime.now(datetime.timezone.utc)
            exp_dt = now_dt + datetime.timedelta(seconds=ttl)
            sql = """
                INSERT INTO sys_verify_codes (email, code, expires_at, fail_count, created_at, updated_at)
                VALUES ($1, $2, $3, 0, $4, $4)
                ON CONFLICT (email) DO UPDATE SET
                    code = EXCLUDED.code,
                    expires_at = EXCLUDED.expires_at,
                    fail_count = 0,
                    updated_at = EXCLUDED.updated_at;
            """
            try:
                async with self._pool.acquire() as conn:
                    await conn.execute(sql, clean, str(code).strip(), exp_dt, now_dt)
            except Exception as e:
                logger.warning(f"[EmailCodeStore] DB 保存验证码异常: {e}")

    async def peek_code(self, email: str) -> Optional[dict[str, Any]]:
        clean = email.strip().lower()
        if self._pool is None:
            return self.peek(clean)
        sql = "SELECT code, expires_at, fail_count FROM sys_verify_codes WHERE email = $1;"
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(sql, clean)
                if not row:
                    return self.peek(clean)
                now_dt = datetime.datetime.now(datetime.timezone.utc)
                exp_dt = row["expires_at"]
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=datetime.timezone.utc)
                if now_dt > exp_dt:
                    await conn.execute("DELETE FROM sys_verify_codes WHERE email = $1;", clean)
                    return None
                return {
                    "code": row["code"],
                    "expires_at": exp_dt.timestamp(),
                    "fail_count": row["fail_count"],
                }
        except Exception:
            return self.peek(clean)

    # --------------------------------------------------------------------------
    # 同步纯内存接口 (兼容单机离线测试与内存回退)
    # --------------------------------------------------------------------------
    def can_send(self, email: str) -> bool:
        clean = email.strip().lower()
        entry = self._codes.get(clean)
        if not entry:
            return True
        _, expires_at, _ = entry
        return (expires_at - time.time()) <= (self._ttl - self._cooldown)

    def generate(self, email: str) -> str:
        clean = email.strip().lower()
        now = time.time()
        self._evict_if_needed(now)
        code = f"{secrets.randbelow(900000) + 100000}"
        self._codes[clean] = (code, now + self._ttl, 0)
        self._codes.move_to_end(clean)
        return code

    def save(self, email: str, code: str, ttl_seconds: Optional[int] = None) -> None:
        clean = email.strip().lower()
        now = time.time()
        self._evict_if_needed(now)
        ttl = ttl_seconds if ttl_seconds is not None else self._ttl
        self._codes[clean] = (str(code).strip(), now + ttl, 0)
        self._codes.move_to_end(clean)

    def peek(self, email: str) -> Optional[dict[str, Any]]:
        clean = email.strip().lower()
        entry = self._codes.get(clean)
        if not entry:
            return None
        stored_code, expires_at, fail_count = entry
        if time.time() > expires_at:
            self._codes.pop(clean, None)
            return None
        return {
            "code": stored_code,
            "expires_at": expires_at,
            "fail_count": fail_count,
        }

    def verify_and_consume(self, email: str, code: Optional[str]) -> bool:
        if not code or not str(code).strip():
            return False
        clean_email = email.strip().lower()
        entry = self._codes.get(clean_email)
        if not entry:
            return False
        stored_code, expires_at, fail_count = entry
        if time.time() > expires_at:
            self._codes.pop(clean_email, None)
            return False

        candidate = str(code).strip()
        if hmac.compare_digest(
            stored_code.encode("utf-8"), candidate.encode("utf-8")
        ):
            self._codes.pop(clean_email, None)
            return True

        fail_count += 1
        if fail_count >= self._max_failures:
            self._codes.pop(clean_email, None)
        else:
            self._codes[clean_email] = (stored_code, expires_at, fail_count)
        return False

    def clear(self, email: str) -> None:
        self._codes.pop(email.strip().lower(), None)


@dataclass
class AppContainer:
    """
    应用级依赖注入容器（挂载于 app.state.container）
    显式持有生命周期单例资源，彻底消除全局变量与松散的 app.state 魔法属性。
    """

    settings: VoiceAIConfig
    runtime_config: dict[str, Any]
    db_pool: asyncpg.Pool
    http_client: httpx.AsyncClient
    device_registry: "DeviceRegistry"
    enforcer: "casbin.AsyncEnforcer"
    email_code_store: EmailCodeStore = field(default_factory=EmailCodeStore)
    vad: Any = None
    asr: Any = None
    llm: Any = None
    tts: Any = None
    mqtt_broker: Any = None
    active_connections: set["ConnectionHandler"] = field(default_factory=set)
