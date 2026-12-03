from __future__ import annotations

from features.user.strategies.base import AuthResult, BaseAuthStrategy
from features.user.strategies.microsoft import MicrosoftAuthStrategy
from features.user.strategies.password import (
    PasswordAuthStrategy,
    hash_password,
    hash_password_async,
    verify_password,
    verify_password_async,
)

__all__ = [
    "BaseAuthStrategy",
    "AuthResult",
    "PasswordAuthStrategy",
    "MicrosoftAuthStrategy",
    "hash_password",
    "hash_password_async",
    "verify_password",
    "verify_password_async",
]
