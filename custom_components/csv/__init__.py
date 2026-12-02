"""CSV Statistics Importer."""

from __future__ import annotations

from datetime import datetime
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_IMPORT, CONF_GAS_FILE, CONF_IMPORT_TIME, CONF_WATER_FILE,
    DOMAIN, GAS, VERSION, WATER,
)
from .services import SERVICE_IMPORT, STATUS_ENTITY, ImportService, register_services

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Registrar la acción para instalaciones por YAML y por interfaz."""
    hass.data[DOMAIN] = register_services(hass)
    hass.states.async_set(
        STATUS_ENTITY, "Integración iniciada",
        {"version": VERSION, "servicio": f"{DOMAIN}.{SERVICE_IMPORT}",
         "estado": "Esperando importación"},
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Activar el horario únicamente si el usuario lo ha habilitado."""
    settings = {**entry.data, **entry.options}
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR])
    if not settings[CONF_AUTO_IMPORT]:
        return True

    import_time = dt_util.parse_time(settings[CONF_IMPORT_TIME])
    importer: ImportService = hass.data[DOMAIN]
    active = True

    async def import_scheduled(now: datetime) -> None:
        for kind, field in ((GAS, CONF_GAS_FILE), (WATER, CONF_WATER_FILE)):
            if not active:
                return
            try:
                await importer.async_import_file(settings[field], kind)
            except HomeAssistantError as err:
                _LOGGER.error("Importación programada de %s: %s", settings[field], err)

    unsubscribe = async_track_time_change(
        hass, import_scheduled,
        hour=import_time.hour, minute=import_time.minute, second=import_time.second,
    )

    def stop_schedule() -> None:
        nonlocal active
        active = False
        unsubscribe()

    entry.async_on_unload(stop_schedule)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Retirar sensores y horario sin desregistrar la acción manual."""
    return await hass.config_entries.async_unload_platforms(entry, [Platform.SENSOR])
