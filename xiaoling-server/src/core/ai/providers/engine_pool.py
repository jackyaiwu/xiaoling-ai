from __future__ import annotations

import threading
from typing import Any, Callable, Dict, TypeVar

from config.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


class LocalEnginePool:
    """
    本地重型 AI 引擎享元单例缓存池 (Flyweight Engine Pool)。
    确保 SileroVAD (ONNX)、SenseVoiceSmall (~900MB PyTorch/FunASR)、MeloTTS (PyTorch + BERT)
    等重型模型权重在单进程内按配置键只加载一次，且并发冷连接按 key 独立加锁，彻底杜绝重复加载导致的 OOM。
    """

    def __init__(self) -> None:
        self._engines: Dict[str, Any] = {}
        self._key_locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _get_key_lock(self, cache_key: str) -> threading.Lock:
        with self._guard:
            lock = self._key_locks.get(cache_key)
            if lock is None:
                lock = threading.Lock()
                self._key_locks[cache_key] = lock
            return lock

    def get_or_load(self, cache_key: str, loader: Callable[[], T]) -> T:
        """线程安全地获取已缓存引擎或按需执行单次加载"""
        with self._guard:
            existing = self._engines.get(cache_key)
        if existing is not None:
            return existing

        key_lock = self._get_key_lock(cache_key)
        with key_lock:
            with self._guard:
                existing = self._engines.get(cache_key)
            if existing is not None:
                return existing

            logger.info(f"[LocalEnginePool] 首次按需加载本地模型引擎: key={cache_key}")
            engine = loader()
            with self._guard:
                self._engines[cache_key] = engine
            return engine

    def has(self, cache_key: str) -> bool:
        with self._guard:
            return cache_key in self._engines

    def clear(self) -> None:
        with self._guard:
            self._engines.clear()
            self._key_locks.clear()


local_engine_pool = LocalEnginePool()
