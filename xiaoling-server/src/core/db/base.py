from __future__ import annotations

from contextlib import asynccontextmanager
import copy
import inspect
import json
from typing import Any, AsyncIterator, Dict, Optional, Union
import uuid
import asyncpg

from core.utils.uuid_util import uuid7, uuid7_str

DBExecutor = Union[asyncpg.Pool, asyncpg.Connection]


class BaseRepository:
    """
    纯粹、无全局状态的异步数据仓储基类：
    - 当注入 asyncpg.Connection 时（如 HTTP 请求级连接或事务），直接在当前连接上执行 SQL；
    - 当注入 asyncpg.Pool 时（如 WebSocket 长连接或后台异步任务），自动按需短借与归还连接。
    """

    def __init__(self, db: DBExecutor):
        if db is None:
            raise ValueError(f"{self.__class__.__name__} requires a valid asyncpg Pool or Connection")
        self._db = db

    @property
    def db(self) -> DBExecutor:
        return self._db

    @staticmethod
    def generate_uuid7() -> uuid.UUID:
        """生成符合 RFC 9562 标准的时间有序 UUIDv7"""
        return uuid7()

    @staticmethod
    def generate_uuid7_str() -> str:
        """生成小写标准连字符格式的 UUIDv7 字符串"""
        return uuid7_str()

    @staticmethod
    def parse_optional_uuid(val: Any) -> Optional[uuid.UUID]:
        """将可选字符串安全解析为 UUID，非法或空值返回 None"""
        if not val:
            return None
        if isinstance(val, uuid.UUID):
            return val
        try:
            return uuid.UUID(str(val).strip())
        except (ValueError, TypeError, AttributeError):
            return None

    @staticmethod
    def parse_required_uuid(val: Any, field_name: str = "id") -> uuid.UUID:
        """解析必填 UUID 参数，非法或空值立即抛出 ValueError"""
        parsed = BaseRepository.parse_optional_uuid(val)
        if parsed is None:
            raise ValueError(f"非法的 UUID 格式 ({field_name}): {val}")
        return parsed

    @staticmethod
    def to_deterministic_uuid(val: Any) -> uuid.UUID:
        """解析标准 UUID；若为自定义字符串标识则派生确定性 UUIDv5"""
        if isinstance(val, uuid.UUID):
            return val
        try:
            return uuid.UUID(str(val))
        except (ValueError, TypeError, AttributeError):
            return uuid.uuid5(uuid.NAMESPACE_DNS, str(val))

    @staticmethod
    def decode_json_value(val: Any) -> Any:
        """反序列化 asyncpg JSONB 字符串值，非 JSON 字符串原样返回"""
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return val
        return val

    @staticmethod
    def ensure_json_dict(val: Any) -> Dict[str, Any]:
        """确保 JSONB 字段解析为深拷贝后的标准 dict"""
        if isinstance(val, dict):
            return copy.deepcopy(val)
        if isinstance(val, str) and val.strip():
            try:
                parsed = json.loads(val)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
        return {}

    @asynccontextmanager
    async def acquire(self, timeout: float | None = 10.0) -> AsyncIterator[asyncpg.Connection]:
        acquire_fn = getattr(self._db, "acquire", None)
        if isinstance(self._db, asyncpg.Pool) or (
            callable(acquire_fn) and not inspect.iscoroutinefunction(acquire_fn)
        ):
            if timeout is not None:
                async with acquire_fn(timeout=timeout) as conn:
                    yield conn
            else:
                async with acquire_fn() as conn:
                    yield conn
        else:
            yield self._db
