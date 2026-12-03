from __future__ import annotations

from typing import Annotated
from fastapi import Depends

from core.dependencies import DbConnDep, EnforcerDep
from core.security.dependencies import (
    AuthorizedUserDep,
    check_permissions,
)
from features.admin.repository import AdminRepository
from features.admin.service import AdminService
from features.user.dependencies import UserRepoDep

__all__ = [
    "AdminRepoDep",
    "AdminServiceDep",
    "AuthorizedUserDep",
    "check_permissions",
]


def get_admin_repo(conn: DbConnDep) -> AdminRepository:
    return AdminRepository(conn)


AdminRepoDep = Annotated[AdminRepository, Depends(get_admin_repo)]


def get_admin_service(
    repo: AdminRepoDep,
    user_repo: UserRepoDep,
    enforcer: EnforcerDep,
) -> AdminService:
    return AdminService(repo=repo, user_repo=user_repo, enforcer=enforcer)


AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]

