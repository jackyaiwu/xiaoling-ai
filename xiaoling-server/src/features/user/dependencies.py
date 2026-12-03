from __future__ import annotations

from typing import Annotated
from fastapi import Depends

from core.dependencies import (
    DbConnDep,
    EmailCodeStoreDep,
    EnforcerDep,
    HttpClientDep,
    SettingsDep,
)
from core.settings.dependencies import SettingsRepoDep
from features.user.repository import UserRepository
from features.user.service import UserService


def get_user_repo(conn: DbConnDep) -> UserRepository:
    return UserRepository(conn)


UserRepoDep = Annotated[UserRepository, Depends(get_user_repo)]


def get_user_service(
    repo: UserRepoDep,
    settings_repo: SettingsRepoDep,
    settings: SettingsDep,
    http_client: HttpClientDep,
    email_code_store: EmailCodeStoreDep,
    enforcer: EnforcerDep,
) -> UserService:
    return UserService(
        repo=repo,
        settings_repo=settings_repo,
        jwt_secret=settings.server.effective_jwt_secret,
        http_client=http_client,
        email_code_store=email_code_store,
        enforcer=enforcer,
        settings=settings,
    )


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
