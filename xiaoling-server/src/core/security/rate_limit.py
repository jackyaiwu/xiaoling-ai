from __future__ import annotations

"""
core/security/rate_limit.py
轻量级进程内有界滑动窗口频控器 (SEC-10)
用于 /pbl/auth/* 登录注册与 /adm/devices/bind 配对码绑定等高敏端点的防爆破限流。
"""

from collections import OrderedDict, deque
import time


class SlidingWindowRateLimiter:
    """有界内存滑动窗口限流器（自动淘汰冷键，零同步阻塞）"""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: float,
        max_keys: int = 10000,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def allow(self, key: str) -> bool:
        clean_key = (key or "unknown").strip() or "unknown"
        now = time.monotonic()
        bucket = self._buckets.get(clean_key)
        if bucket is not None:
            self._buckets.move_to_end(clean_key)
        else:
            if len(self._buckets) >= self.max_keys:
                self._buckets.popitem(last=False)
            bucket = deque()
            self._buckets[clean_key] = bucket

        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            return False

        bucket.append(now)
        return True

    def reset(self) -> None:
        self._buckets.clear()
