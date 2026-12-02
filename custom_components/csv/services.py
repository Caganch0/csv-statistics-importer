"""Acción de importación manual y flujo compartido con el horario."""

from __future__ import annotations

from asyncio import Lock
from collections.abc import Callable
import logging
from os.path import normpath

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN, VERSION
from .importer import CSVValidationError, InvoiceCSV, read_csv
from .statistics import async_import_invoices

_LOGGER = logging.getLogger(__name__)
SERVICE_IMPORT = "import_statistics"
STATUS_ENTITY = "csv.estado"


class ImportService:
    """Serializa las importaciones manuales y programadas."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.lock = Lock()
        self._listeners: dict[str, list[Callable[[InvoiceCSV | CSVValidationError], None]]] = {}

    @callback
    def async_subscribe(self, file_name: str, listener):
        """Suscribir los sensores a las importaciones de su archivo configurado."""
        key = normpath(file_name)
        self._listeners.setdefault(key, []).append(listener)

        @callback
        def unsubscribe():
            listeners = self._listeners.get(key, [])
            if listener in listeners:
                listeners.remove(listener)
            if not listeners:
                self._listeners.pop(key, None)

        return unsubscribe

    @callback
    def _async_notify(self, file_name: str, result: InvoiceCSV | CSVValidationError):
        for listener in tuple(self._listeners.get(normpath(file_name), ())):
            try:
                listener(result)
            except Exception:
                _LOGGER.exception("Error actualizando sensores de %s", file_name)

    async def async_handle_service(self, call: ServiceCall) -> None:
        """Conservar el contrato csv.import_statistics con el campo file."""
        await self.async_import_file(call.data["file"])

    async def async_import_file(self, file_name: str, kind: str | None = None) -> None:
        """Validar el archivo y enviar únicamente las facturas nuevas."""
        async with self.lock:
            attrs = {"version": VERSION, "archivo": file_name}
            self.hass.states.async_set(STATUS_ENTITY, "Leyendo CSV...", attrs)
            try:
                data = await read_csv(self.hass, file_name, kind)
                imported = await async_import_invoices(self.hass, data)
            except (CSVValidationError, HomeAssistantError) as err:
                if isinstance(err, CSVValidationError):
                    self._async_notify(file_name, err)
                self.hass.states.async_set(STATUS_ENTITY, "Error", {**attrs, "error": str(err)})
                raise HomeAssistantError(str(err)) from err
            except Exception as err:
                _LOGGER.exception("Error del Recorder al importar %s", file_name)
                message = "Error del Recorder al importar el archivo"
                self.hass.states.async_set(STATUS_ENTITY, "Error", {**attrs, "error": message})
                raise HomeAssistantError(message) from err

            self._async_notify(file_name, data)
            self.hass.states.async_set(
                STATUS_ENTITY, "CSV leído correctamente",
                {
                    **attrs,
                    "filas": data.row_count,
                    "facturas_enviadas": len(imported),
                    "duplicados_csv": data.duplicates,
                    "ultima_fecha": data.last_date,
                    "ultima_importacion": dt_util.now().isoformat(timespec="seconds"),
                    "resultado": "Importación completada" if imported else "Sin facturas nuevas",
                },
            )
            _LOGGER.info("%s: %s facturas nuevas", file_name, len(imported))


def register_services(hass: HomeAssistant) -> ImportService:
    """Registrar la acción incluso cuando la integración se carga por YAML."""
    importer = ImportService(hass)
    hass.services.async_register(
        DOMAIN, SERVICE_IMPORT, importer.async_handle_service,
        schema=vol.Schema({vol.Required("file"): vol.All(cv.string, vol.Length(min=1))}),
    )
    return importer
