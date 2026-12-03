from __future__ import annotations

import os

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config.settings import load_typed_config
from core.exceptions import register_exception_handlers
from core.lifespan import lifespan
from core.security.cors import (
    resolve_allowed_origins,
    resolve_origin_regex,
)
from features.admin.router import public_router as health_router
from features.admin.router import router as admin_router
from features.device.router import notify_media_router
from features.device.router import router as device_router
from features.user.router import public_router as auth_router
from features.user.router import router as user_router


def create_app(
    enable_admin: bool = True,
) -> FastAPI:
    # 默认开启管理后台路由；支持通过环境变量显式覆盖
    if os.getenv("VOICEAI_ENABLE_ADMIN", "").strip().lower() in ("0", "false", "no"):
        enable_admin = False
    elif os.getenv("VOICEAI_ENABLE_ADMIN", "").strip().lower() in ("1", "true", "yes"):
        enable_admin = True

    # 严格由配置文件 server.enable_docs 决定是否暴露交互式 OpenAPI/Swagger 文档，支持 VOICEAI_ENABLE_DOCS=1 环境变量临时覆盖 (SEC-13)
    cfg = load_typed_config()
    expose_docs = bool(cfg.server.enable_docs) or os.getenv("VOICEAI_ENABLE_DOCS", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )

    app = FastAPI(
        title="XiaoLing Server (Smart Hardware Voice Gateway)",
        description=(
            "集流式全双工智能硬件语音网关 (/dev)、嵌入式 MQTT 主动通知、"
            "多模态 AI 智能体治理与管理认证 (/pbl/auth, /usr, /adm) 于一体的纯异步硬件语音平台"
        ),
        version="1.6.3",
        lifespan=lifespan,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolve_allowed_origins(),
        allow_origin_regex=resolve_origin_regex(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Accept-Language",
            "X-Request-Id",
            "X-Client-Platform",
            "X-App-Version",
            "X-Client-Env",
            "X-Timezone",
            "X-Notify-Api-Key",
            "Device-Id",
            "Client-Id",
        ],
        expose_headers=["X-Request-Id"],
    )

    @app.middleware("http")
    async def attach_request_id_middleware(request, call_next):
        import uuid

        incoming_id = (request.headers.get("x-request-id") or "").strip()
        req_id = incoming_id[:64] if incoming_id else f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = req_id
        return response

    # 注册全局统一异常处理器 ({success: false, code, message, data: null})
    register_exception_handlers(app)

    # 1. 公开探活、管理端认证与主动通知静态音频端点 (/pbl/health, /pbl/auth/*, /pbl/notify/*)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(notify_media_router)

    # 2. 物联网硬件接入端点 (/dev/*)
    app.include_router(device_router)

    # 3. 受 Casbin RBAC 细粒度保护的用户与管理后台端点 (/usr/*, /adm/*)
    app.include_router(user_router)
    if enable_admin:
        app.include_router(admin_router)

    return app


app = create_app()
