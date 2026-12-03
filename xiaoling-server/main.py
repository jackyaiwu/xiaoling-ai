from __future__ import annotations

import os
import sys

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("MODELSCOPE_OFFLINE", "1")
os.environ.setdefault("FUNASR_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")

_ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.join(_ROOT_DIR, "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from app import app, create_app, lifespan  # noqa: E402

__all__ = ["app", "create_app", "lifespan"]

if __name__ == "__main__":
    import uvicorn
    from config.settings import load_typed_config

    settings = load_typed_config()
    forwarded_allow_ips = os.getenv(
        "UVICORN_FORWARDED_ALLOW_IPS",
        settings.server.forwarded_allow_ips,
    )
    uvicorn.run(
        "main:app",
        host=settings.server.ip,
        port=settings.server.port,
        app_dir=_ROOT_DIR,
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips=forwarded_allow_ips,
        ws_max_size=65536,
        ws_ping_interval=None,
        ws_ping_timeout=None,
        log_level="info",
    )
