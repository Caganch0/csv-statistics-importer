"""Configuración y opciones de CSV Statistics Importer desde la interfaz."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.selector import BooleanSelector, TextSelector, TimeSelector
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_IMPORT, CONF_GAS_FILE, CONF_IMPORT_TIME, CONF_WATER_FILE,
    DATA_DIRECTORY, DEFAULT_IMPORT_TIME, DOMAIN, GAS, NAME, WATER,
)
from .importer import CSVValidationError, read_csv


def _schema(values: dict) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_GAS_FILE, default=values[CONF_GAS_FILE]): TextSelector(),
            vol.Required(CONF_WATER_FILE, default=values[CONF_WATER_FILE]): TextSelector(),
            vol.Required(CONF_AUTO_IMPORT, default=values[CONF_AUTO_IMPORT]): BooleanSelector(),
            vol.Required(CONF_IMPORT_TIME, default=values[CONF_IMPORT_TIME]): TimeSelector(),
        }
    )


async def _validate(hass, values: dict) -> tuple[dict, str]:
    for kind, field in ((GAS, CONF_GAS_FILE), (WATER, CONF_WATER_FILE)):
        try:
            await read_csv(hass, values[field], kind)
        except CSVValidationError as err:
            return {field: "invalid_file"}, str(err)
    if dt_util.parse_time(values[CONF_IMPORT_TIME]) is None:
        return {CONF_IMPORT_TIME: "invalid_time"}, ""
    return {}, ""


class CSVConfigFlow(ConfigFlow, domain=DOMAIN):
    """Crear una única configuración para los dos suministros."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        settings = {
            CONF_GAS_FILE: self.hass.config.path(DATA_DIRECTORY, "gas.csv"),
            CONF_WATER_FILE: self.hass.config.path(DATA_DIRECTORY, "agua.csv"),
            CONF_AUTO_IMPORT: False,
            CONF_IMPORT_TIME: DEFAULT_IMPORT_TIME,
        }
        errors = {}
        detail = ""
        if user_input is not None:
            errors, detail = await _validate(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title=NAME, data=user_input)
            settings.update(user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(settings),
            errors=errors, description_placeholders={"detail": detail},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry):
        return CSVOptionsFlow()


class CSVOptionsFlow(OptionsFlowWithReload):
    """Modificar las rutas y volver a programar el horario tras guardar."""

    async def async_step_init(self, user_input: dict | None = None):
        settings = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        detail = ""
        if user_input is not None:
            errors, detail = await _validate(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=user_input)
            settings.update(user_input)
        return self.async_show_form(
            step_id="init", data_schema=_schema(settings),
            errors=errors, description_placeholders={"detail": detail},
        )
