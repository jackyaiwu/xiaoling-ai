# -*- coding: utf-8 -*-
"""
tests/security/test_topic9_p3_defense_in_depth.py
Topic #9 (TASK-1605 P3 低危与纵深加固) 小智硬件平台单元测试：
- SEC-18: PostgreSQL search_path 与 Casbin AsyncpgAdapter 表名 SQL 标识符白名单正则校验
- SEC-19: PromptManager Jinja2 SandboxedEnvironment 拦截 SSTI 服务端模板注入
- SEC-28: DeviceService OTA firmware.url 兜底构建
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from core.db.pool import validate_sql_identifier
from core.security.casbin.adapter import AsyncpgAdapter
from core.utils.prompt_manager import PromptManager
from features.device.service import DeviceService


def test_sql_identifier_validation_blocks_injection():
    assert validate_sql_identifier("xiaozhi", "schema_name") == "xiaozhi"
    assert validate_sql_identifier("sys_casbin_rules", "table_name") == "sys_casbin_rules"

    for bad in ("", "voiceai; DROP TABLE usr_users;--", "123_bad", "voiceai.public", 'a"b'):
        with pytest.raises(ValueError):
            validate_sql_identifier(bad, "schema_name")
        with pytest.raises(ValueError):
            AsyncpgAdapter(pool=MagicMock(), table_name=bad)


def test_prompt_manager_jinja2_sandbox_blocks_ssti():
    pm = PromptManager({})
    pm.base_prompt_template = "你好 {{ base_prompt }}，恶意探测: {{ ''.__class__.__mro__ }}"
    rendered = pm.build_enhanced_prompt("小智用户", device_id="aa:bb:cc:dd:ee:01")
    assert rendered == "小智用户"
    assert "object" not in rendered

    pm.base_prompt_template = "系统人设：{{ base_prompt }} | 设备：{{ device_id }}"
    normal = pm.build_enhanced_prompt("温柔助手", device_id="aa:bb:cc:dd:ee:02")
    assert normal == "系统人设：温柔助手 | 设备：aa:bb:cc:dd:ee:02"


def test_ota_firmware_download_url_fallback_when_vision_url_empty():
    from config.settings import load_typed_config
    cfg = load_typed_config()
    cfg.endpoints.vision_url = ""
    cfg.endpoints.websocket_url = ""
    svc = DeviceService(
        settings=cfg,
        settings_repo=MagicMock(),
        notif_repo=MagicMock(),
    )
    url = svc._build_firmware_download_url(
        "esp32-s3-box-3_1.6.0.bin",
        "wss://xiaoling.example.com/dev/ws",
    )
    assert url == "https://xiaoling.example.com/dev/ota/download/esp32-s3-box-3_1.6.0.bin"
