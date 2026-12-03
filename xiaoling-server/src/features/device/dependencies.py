from __future__ import annotations

from typing import Annotated
from fastapi import Depends

from core.dependencies import ContainerDep, DbPoolDep, get_device_registry
from core.settings.repository import SettingsRepository
from features.device.registry import DeviceRegistry
from features.device.repository import (
    FirmwareRepository,
    NotificationRepository,
)
from features.device.service import DeviceService


DeviceRegistryDep = Annotated[DeviceRegistry, Depends(get_device_registry)]


def get_notification_repo(pool: DbPoolDep) -> NotificationRepository:
    return NotificationRepository(pool)


NotificationRepoDep = Annotated[NotificationRepository, Depends(get_notification_repo)]


def get_device_service(container: ContainerDep) -> DeviceService:
    return DeviceService(
        settings=container.settings,
        settings_repo=SettingsRepository(container.db_pool),
        notif_repo=NotificationRepository(container.db_pool),
        firmware_repo=FirmwareRepository(container.db_pool),
        tts_engine=container.tts,
        mqtt_broker=container.mqtt_broker,
    )


DeviceServiceDep = Annotated[DeviceService, Depends(get_device_service)]
