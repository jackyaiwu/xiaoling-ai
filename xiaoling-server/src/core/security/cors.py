from __future__ import annotations

"""
core/security/cors.py
CORS 跨域显式域名白名单与浏览器端 WebSocket Origin 校验器 (SEC-12)
所有允许的 Origin 列表与正则均由配置文件 (server.cors_allowed_origins / server.cors_origin_regex) 驱动，严禁在代码中硬编码域名或按环境名隐式切换。
"""

import os
import re
from typing import List, Optional

from config.settings import load_typed_config


def resolve_allowed_origins() -> List[str]:
    cfg = load_typed_config()
    origins = [str(o).strip().rstrip("/") for o in (cfg.server.cors_allowed_origins or []) if str(o).strip()]

    extra_raw = os.getenv("VOICEAI_CORS_ORIGINS", "").strip()
    if extra_raw:
        for item in extra_raw.split(","):
            clean = item.strip().rstrip("/")
            if clean and clean != "*" and clean not in origins:
                origins.append(clean)
    return origins


def resolve_origin_regex() -> str:
    custom = os.getenv("VOICEAI_CORS_ORIGIN_REGEX", "").strip()
    if custom:
        return custom
    cfg = load_typed_config()
    return (cfg.server.cors_origin_regex or "").strip()


def is_ws_origin_allowed(origin: Optional[str]) -> bool:
    """
    校验 WebSocket 握手中的 Origin 请求头：
    - 原生硬件固件 (ESP32)、React Native App、微信小程序底层 Socket 无 Origin 头时直接放行；
    - 凡携带非空 Origin 请求头的浏览器连接，必须命中配置文件中的受控白名单或受控域名正则，阻断跨站 WebSocket 劫持 (CSWSH)。
    """
    if origin is None:
        return True
    clean = origin.strip().rstrip("/")
    if not clean or clean.lower() == "null":
        return False if clean.lower() == "null" else True

    allowed_set = {o.lower().rstrip("/") for o in resolve_allowed_origins()}
    if clean.lower() in allowed_set:
        return True

    pattern_str = resolve_origin_regex()
    if not pattern_str:
        return False
    pattern = re.compile(pattern_str, re.IGNORECASE)
    return bool(pattern.match(clean))
