from __future__ import annotations

"""
RFC 9562 标准时间有序 UUIDv7 零依赖生成工具 (Core Utility: UUIDv7)

在不升级 Python 3.10 运行时、不引入任何第三方 C/Rust 扩展的前提下，
基于纯标准库 (time.time_ns + os.urandom + uuid.UUID) 生成与 PostgreSQL uuid_generate_v7()
及 Python 3.14 uuid.uuid7() 二进制布局 100% 一致的时间有序 UUID。
"""

import os
import time
import uuid
from typing import Optional


def uuid7(timestamp_ms: Optional[int] = None) -> uuid.UUID:
    """生成符合 RFC 9562 标准的 UUIDv7 对象。

    128-bit 二进制位布局:
      - bits 127..80 (48 bits): Unix 毫秒时间戳 (unsigned big-endian)
      - bits  79..76 ( 4 bits): 版本号 0b0111 (7)
      - bits  75..64 (12 bits): 密码学随机数 rand_a
      - bits  63..62 ( 2 bits): 变体标识 0b10 (RFC 9562 / RFC 4122)
      - bits  61..0  (62 bits): 密码学随机数 rand_b
    """
    ts_ms = (time.time_ns() // 1_000_000) if timestamp_ms is None else int(timestamp_ms)
    if ts_ms < 0 or ts_ms > 0xFFFFFFFFFFFF:
        raise ValueError(f"timestamp_ms out of 48-bit unsigned range: {ts_ms}")

    rand = int.from_bytes(os.urandom(10), "big")
    rand_a = (rand >> 62) & 0x0FFF
    rand_b = rand & ((1 << 62) - 1)
    value = (ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return uuid.UUID(int=value)


def uuid7_str(timestamp_ms: Optional[int] = None) -> str:
    """生成小写连字符标准格式的 UUIDv7 字符串 (36 字符)。"""
    return str(uuid7(timestamp_ms=timestamp_ms))
