from __future__ import annotations

from typing import Annotated
from fastapi import Depends

from core.dependencies import DbConnDep
from core.settings.repository import SettingsRepository


def get_settings_repo(conn: DbConnDep) -> SettingsRepository:
    return SettingsRepository(conn)


SettingsRepoDep = Annotated[SettingsRepository, Depends(get_settings_repo)]
