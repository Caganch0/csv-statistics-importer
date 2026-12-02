"""Valores actuales de las facturas, independientes de las estadísticas externas."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .const import CONF_GAS_FILE, CONF_WATER_FILE, DOMAIN, GAS, WATER
from .importer import CSVValidationError, InvoiceCSV, read_csv

_LOGGER = logging.getLogger(__name__)

# No asignamos state_class: el histórico oficial sigue siendo csv:*.
# Los identificadores nuevos no sustituyen automáticamente a los antiguos.
_FIELDS = {
    GAS: (
        ('gas_kwh_total', 'CSV Gas kWh total', 'kwh_total', 'kWh', SensorDeviceClass.ENERGY, 'mdi:lightning-bolt'),
        ('gas_m3_total', 'CSV Gas lectura m3', 'm3', 'm³', SensorDeviceClass.GAS, 'mdi:fire'),
        ('gas_cost_total', 'CSV Gas importe total', 'cost_total', 'EUR', SensorDeviceClass.MONETARY, 'mdi:cash'),
        ('gas_kwh_invoice', 'CSV Gas kWh factura', 'kwh', 'kWh', SensorDeviceClass.ENERGY, 'mdi:lightning-bolt'),
        ('gas_cost_invoice', 'CSV Gas importe factura', 'cost', 'EUR', SensorDeviceClass.MONETARY, 'mdi:cash'),
        ('gas_price', 'CSV Gas precio kWh', 'price', 'EUR/kWh', None, 'mdi:cash'),
    ),
    WATER: (
        ('water_m3_total', 'CSV Agua lectura m3', 'm3', 'm³', SensorDeviceClass.WATER, 'mdi:water'),
        ('water_m3_invoice', 'CSV Agua consumo m3', 'consumption', 'm³', SensorDeviceClass.WATER, 'mdi:water'),
        ('water_cost_invoice', 'CSV Agua importe', 'cost', 'EUR', SensorDeviceClass.MONETARY, 'mdi:cash'),
        ('water_period', 'CSV Agua periodo facturado', 'period', None, None, 'mdi:calendar-range'),
        ('water_date', 'CSV Agua fecha factura', 'date', None, SensorDeviceClass.DATE, 'mdi:calendar'),
    ),
}

class InvoiceCoordinator(DataUpdateCoordinator):
    """Lectura inicial y actualizaciones bajo demanda; sin sondeo periódico."""
    def __init__(self, hass, entry, kind, path):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name=f'CSV {kind}', update_interval=None)
        self.kind = kind
        self.path = path

    async def _async_update_data(self):
        try:
            data = await read_csv(self.hass, self.path, self.kind)
        except CSVValidationError as err:
            raise UpdateFailed(str(err)) from err
        return self._validated_invoice(data)

    def _validated_invoice(self, data: InvoiceCSV):
        if data.kind != self.kind:
            raise UpdateFailed('El archivo corresponde al otro suministro')
        invoice = data.invoices[-1]
        if invoice.m3 <= 0 or (self.kind == GAS and invoice.kwh_total <= 0):
            raise UpdateFailed('La última fila no contiene una lectura acumulada válida')
        return invoice

    @callback
    def async_import_result(self, result: InvoiceCSV | CSVValidationError):
        """Reutilizar la lectura de la importación, sin abrir otra vez el CSV."""
        if isinstance(result, CSVValidationError):
            self.async_set_update_error(UpdateFailed(str(result)))
            return
        try:
            invoice = self._validated_invoice(result)
        except UpdateFailed as err:
            self.async_set_update_error(err)
        else:
            self.async_set_updated_data(invoice)


def invoice_value(invoice, field):
    if invoice is None:
        return None
    if field == 'price':
        return round(invoice.cost / invoice.kwh, 4) if invoice.kwh > 0 else None
    if field == 'date':
        return invoice.date.date()
    return getattr(invoice, field)


class InvoiceSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, definition):
        super().__init__(coordinator)
        key, name, self.field, unit, device_class, icon = definition
        self._attr_unique_id = f'{entry.entry_id}_{key}'
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_icon = icon

    @property
    def native_value(self):
        return invoice_value(self.coordinator.data, self.field)

    @property
    def available(self):
        return super().available and self.native_value is not None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    settings = {**entry.data, **entry.options}
    entities = []
    for kind, field in ((GAS, CONF_GAS_FILE), (WATER, CONF_WATER_FILE)):
        coordinator = InvoiceCoordinator(hass, entry, kind, settings[field])
        # Un archivo temporalmente ausente no debe impedir cargar el otro.
        await coordinator.async_refresh()
        entry.async_on_unload(
            hass.data[DOMAIN].async_subscribe(settings[field], coordinator.async_import_result)
        )
        entities.extend(InvoiceSensor(coordinator, entry, definition) for definition in _FIELDS[kind])
    async_add_entities(entities)
