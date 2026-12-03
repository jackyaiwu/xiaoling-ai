from __future__ import annotations

"""
features/user/strategies/password.py
邮箱 + Bcrypt 密码策略实现 (SEC-27：UTF-8 <= 72 字节边界守卫 + asyncio.to_thread 异步非阻塞)
"""

import asyncio
import bcrypt
from fastapi import HTTPException, status

from config.logger import get_logger
from features.user.schemas import PasswordLoginRequest
from features.user.strategies.base import AuthResult, BaseAuthStrategy

logger = get_logger(__name__)

MAX_BCRYPT_PASSWORD_BYTES = 72


def _encode_password_bounded(plain_password: str) -> bytes:
    if not isinstance(plain_password, str) or not plain_password:
        raise ValueError("密码不能为空")
    pw_bytes = plain_password.encode("utf-8")
    if len(pw_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError("密码长度超出安全上限（UTF-8 编码最多 72 字节）")
    return pw_bytes


def hash_password(plain_password: str) -> str:
    """使用 Bcrypt 对密码进行加盐哈希 (12轮成本，含 72 字节上限校验)"""
    pw_bytes = _encode_password_bounded(plain_password)
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pw_bytes, salt)
    return hashed.decode("utf-8")


async def hash_password_async(plain_password: str) -> str:
    """在工作线程异步执行 Bcrypt 哈希，避免阻塞单进程事件循环 (SEC-27)"""
    _encode_password_bounded(plain_password)
    return await asyncio.to_thread(hash_password, plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """校验密码明文与哈希密文（超长 >72 字节输入直接返回 False，防 bcrypt 4.x 抛 ValueError 500）"""
    if not plain_password or not hashed_password:
        return False
    try:
        pw_bytes = plain_password.encode("utf-8")
        if len(pw_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
            return False
        return bcrypt.checkpw(pw_bytes, hashed_password.encode("utf-8"))
    except Exception as e:
        logger.warning(f"Password verification failed with exception: {e}")
        return False


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """在工作线程异步执行 Bcrypt 密码比对，阻断 CPU 密集型哈希阻塞事件循环 (SEC-27)"""
    if not plain_password or not hashed_password:
        return False
    pw_bytes = plain_password.encode("utf-8")
    if len(pw_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
        return False
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)


class PasswordAuthStrategy(BaseAuthStrategy):
    """邮箱 + 密码认证策略"""

    async def authenticate(self, request: PasswordLoginRequest) -> AuthResult:
        if not request.email or not request.password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="邮箱与密码均为必填项",
            )
        if len(request.password.encode("utf-8")) > MAX_BCRYPT_PASSWORD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="密码长度超出上限（最多 72 字节）",
            )

        clean_email = str(request.email).strip().lower()
        return AuthResult(
            identifier=clean_email,
            email=clean_email,
            extra_data={"plain_password": request.password},
        )
