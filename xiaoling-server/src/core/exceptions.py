from __future__ import annotations

"""
VoiceAI 全局业务异常体系与统一异常处理器 (Core Exceptions)

将所有 AppException、FastAPI/Starlette HTTPException、RequestValidationError (422)
及未捕获的 Exception (500) 统一收敛为标准信封格式:
{
    "success": false,
    "code": "<SEMANTIC_CODE>",
    "message": "<human_readable_message>",
    "data": null
}
"""

import re
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from config.logger import get_logger

logger = get_logger(__name__)

HTTP_STATUS_TO_CODE: Dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    422: "VALIDATION_ERROR",
    429: "TOO_MANY_REQUESTS",
    500: "INTERNAL_ERROR",
    501: "NOT_IMPLEMENTED",
    502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE",
}

_SEMANTIC_PREFIX_RE = re.compile(r"^([A-Z][A-Z0-9_]{2,}):\s*(.+)$")


def resolve_semantic_code(status_code: int, detail: Any = None) -> tuple[str, str, Any]:
    """从 HTTP 状态码与 detail 载荷中解析 (code, message, data)"""
    default_code = HTTP_STATUS_TO_CODE.get(status_code, f"HTTP_{status_code}")

    if isinstance(detail, dict):
        code = str(detail.get("code") or default_code)
        message = str(detail.get("message") or default_code)
        data = detail.get("data")
        return code, message, data

    if isinstance(detail, str) and detail.strip():
        text = detail.strip()
        m = _SEMANTIC_PREFIX_RE.match(text)
        if m:
            return m.group(1), text, None
        return default_code, text, None

    return default_code, default_code, None


class AppException(Exception):
    """显式携带语义化业务状态码的应用级异常"""

    def __init__(
        self,
        status_code: int = 400,
        code: Optional[str] = None,
        message: str = "请求处理失败",
        data: Any = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code or HTTP_STATUS_TO_CODE.get(status_code, "BAD_REQUEST")
        self.message = message
        self.data = data
        self.headers = headers


def register_exception_handlers(app: FastAPI) -> None:
    """在 FastAPI 实例上注册全局统一异常处理器"""

    @app.exception_handler(AppException)
    async def handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "code": exc.code,
                "message": exc.message,
                "data": exc.data,
            },
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code, message, data = resolve_semantic_code(exc.status_code, exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "code": code,
                "message": message,
                "data": data,
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        messages = []
        for err in errors:
            loc = [str(p) for p in err.get("loc", []) if p != "body"]
            field_path = ".".join(loc)
            msg = err.get("msg", "参数校验不通过")
            messages.append(f"{field_path}: {msg}" if field_path else msg)

        readable_msg = "; ".join(messages) if messages else "请求参数格式或类型校验不通过"
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "code": "VALIDATION_ERROR",
                "message": readable_msg,
                "data": None,
            },
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.error(
            f"[UnhandledException] {request.method} {request.url.path} 发生未捕获异常: {exc}",
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "code": "INTERNAL_ERROR",
                "message": "服务器内部错误，请稍后重试",
                "data": None,
            },
        )
