from __future__ import annotations

"""
features/user/strategies/base.py
多提供商认证策略抽象基类与认证产物数据模型
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

from features.user.schemas import LoginRequest


class AuthResult(BaseModel):
    """认证策略校验返回结果"""

    identifier: str = Field(..., description="企业 SSO 或本地唯一识别标识 (如 oid, sub, email)")
    email: Optional[str] = Field(default=None, description="从第三方或请求中获取的用户邮箱")
    email_verified: bool = Field(
        default=False, description="邮箱是否已由第三方权威平台直接签发验证"
    )
    extra_data: Dict[str, Any] = Field(default_factory=dict, description="认证过程附加数据")


class BaseAuthStrategy(ABC):
    """认证提供商抽象基类"""

    @abstractmethod
    async def authenticate(self, request: Any) -> AuthResult:
        """验证凭据并返回统一的 AuthResult"""
