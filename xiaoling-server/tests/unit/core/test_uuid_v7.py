from __future__ import annotations

"""
RFC 9562 UUIDv7 工具与 BaseRepository UUID 解析单元测试 (TASK-1624)
"""

import time
import uuid
from unittest.mock import MagicMock
import pytest

from core.db.base import BaseRepository
from core.utils.uuid_util import uuid7, uuid7_str


def test_uuid7_rfc9562_layout_and_monotonic_timestamp():
    fixed_ms = 1732420000123  # 48-bit Unix ms timestamp
    u = uuid7(timestamp_ms=fixed_ms)

    assert isinstance(u, uuid.UUID)
    assert u.version == 7
    assert u.variant == uuid.RFC_4122

    # 高 48 位必须精确还原输入毫秒时间戳
    extracted_ms = u.int >> 80
    assert extracted_ms == fixed_ms

    # 不同时间点生成的 UUIDv7 字符串必须严格按字典序单调递增
    u_early = uuid7_str(timestamp_ms=1700000000000)
    u_late = uuid7_str(timestamp_ms=1800000000000)
    assert u_early < u_late
    assert len(u_early) == 36


def test_uuid7_uniqueness_within_same_millisecond():
    ts = time.time_ns() // 1_000_000
    generated = {uuid7_str(timestamp_ms=ts) for _ in range(500)}
    assert len(generated) == 500


def test_base_repository_parse_uuid_helpers():
    u_str = uuid7_str()
    parsed = BaseRepository.parse_optional_uuid(u_str)
    assert isinstance(parsed, uuid.UUID)
    assert str(parsed) == u_str

    assert BaseRepository.parse_optional_uuid(None) is None
    assert BaseRepository.parse_optional_uuid("") is None
    assert BaseRepository.parse_optional_uuid("not-a-uuid") is None

    req = BaseRepository.parse_required_uuid(u_str, "agent_id")
    assert str(req) == u_str

    with pytest.raises(ValueError, match="agent_id"):
        BaseRepository.parse_required_uuid("invalid-id", "agent_id")
