from __future__ import annotations

"""
XiaoLing 全局统一 API 响应信封与分页模型 (Core Schemas)

所有标准业务 HTTP JSON 接口统一返回:
{
    "success": true,
    "code": "OK",
    "message": "ok",
    "data": ...
}
"""

from typing import Generic, List, Literal, Optional, Tuple, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")

ClientPlatform = Literal["web"]
SUPPORTED_CLIENT_PLATFORMS: Tuple[str, ...] = ("web",)


class ApiResponse(BaseModel, Generic[T]):
    """全局统一业务 API 响应信封"""

    success: bool = Field(default=True, description="请求是否成功")
    code: str = Field(
        default="OK",
        description="语义化业务状态码 (如 OK, BAD_REQUEST, UNAUTHORIZED, FORBIDDEN, NOT_FOUND, VALIDATION_ERROR, INTERNAL_ERROR)",
    )
    message: str = Field(default="ok", description="人类可读提示信息")
    data: Optional[T] = Field(default=None, description="业务数据载荷")

    @classmethod
    def ok(
        cls,
        data: Optional[T] = None,
        message: str = "ok",
        code: str = "OK",
    ) -> "ApiResponse[T]":
        return cls(success=True, code=code, message=message, data=data)


class PageData(BaseModel, Generic[T]):
    """通用标准分页数据载荷"""

    items: List[T] = Field(default_factory=list, description="当前页数据列表")
    total: int = Field(default=0, description="总记录数")
    page: int = Field(default=1, description="当前页码")
    size: int = Field(default=20, description="每页条数")
