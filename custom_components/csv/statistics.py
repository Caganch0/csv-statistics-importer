"""Importación incremental de estadísticas externas en Recorder."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import math

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    get_metadata,
)
from homeassistant.components.recorder.util import get_instance
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter, VolumeConverter

from .const import (
    GAS, SOURCE, STAT_GAS_COST, STAT_GAS_ENERGY, STAT_GAS_VOLUME,
    STAT_WATER_COST, STAT_WATER_VOLUME, WATER,
)
from .importer import Invoice, InvoiceCSV


@dataclass(frozen=True)
class Series:
    """Metadatos y campos de factura de una estadística."""

    statistic_id: str
    name: str
    unit: str
    unit_class: str | None
    state_field: str
    sum_field: str

    def metadata(self) -> StatisticMetaData:
        return StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=self.name,
            source=SOURCE,
            statistic_id=self.statistic_id,
            unit_of_measurement=self.unit,
            unit_class=self.unit_class,
        )

    def point(self, invoice: Invoice) -> StatisticData:
        return StatisticData(
            start=invoice.date,
            state=getattr(invoice, self.state_field),
            sum=getattr(invoice, self.sum_field),
        )


_SERIES = {
    GAS: (
        Series(STAT_GAS_ENERGY, "Gas natural (kWh)", "kWh", EnergyConverter.UNIT_CLASS,
               "kwh", "kwh_total"),
        Series(STAT_GAS_VOLUME, "Gas natural (m³)", "m³", VolumeConverter.UNIT_CLASS,
               "consumption", "m3"),
        Series(STAT_GAS_COST, "Coste gas", "EUR", None, "cost", "cost_total"),
    ),
    WATER: (
        Series(STAT_WATER_VOLUME, "Consumo agua (m³)", "m³", VolumeConverter.UNIT_CLASS,
               "consumption", "m3"),
        Series(STAT_WATER_COST, "Coste agua", "EUR", None, "cost", "cost_total"),
    ),
}


def _last_row(hass: HomeAssistant, statistic_id: str):
    rows = get_last_statistics(hass, 1, statistic_id, False, {"state", "sum"})
    return next(iter(rows.get(statistic_id, ())), None)


def _plan_import(hass: HomeAssistant, data: InvoiceCSV):
    series = _SERIES[data.kind]
    existing = get_metadata(hass, statistic_ids={item.statistic_id for item in series})
    plan = []
    for item in series:
        metadata = item.metadata()
        if item.statistic_id in existing:
            _, metadata = existing[item.statistic_id]
            if (
                metadata["source"] != SOURCE
                or metadata["unit_of_measurement"] != item.unit
                or not metadata["has_sum"]
            ):
                raise HomeAssistantError(f"Metadatos incompatibles para {item.statistic_id}")

        last = _last_row(hass, item.statistic_id)
        if last is None:
            points = [item.point(invoice) for invoice in data.invoices]
        else:
            last_day = dt_util.as_local(dt_util.utc_from_timestamp(last["start"])).date()
            points = [
                item.point(invoice) for invoice in data.invoices
                if invoice.date.date() > last_day
            ]
            previous_sum = last.get("sum")
            for point in points:
                if previous_sum is None or not math.isclose(
                    previous_sum + point["state"], point["sum"], rel_tol=0, abs_tol=0.0100001,
                ):
                    date = point["start"].strftime("%d/%m/%Y")
                    raise HomeAssistantError(
                        f"{item.statistic_id}, {date}: el acumulado no cuadra con "
                        "el histórico y el consumo o importe de la factura"
                    )
                previous_sum = point["sum"]
        if points:
            plan.append((metadata, points))
    return plan


def _confirmed(hass: HomeAssistant, expected: dict[str, StatisticData]) -> bool:
    for statistic_id, point in expected.items():
        last = _last_row(hass, statistic_id)
        if (
            last is None
            or last["start"] != point["start"].timestamp()
            or last.get("sum") != point["sum"]
            or last.get("state") != point["state"]
        ):
            return False
    return True


async def _async_confirm_import(
    hass: HomeAssistant, expected: dict[str, StatisticData],
) -> None:
    recorder = get_instance(hass)
    async with asyncio.timeout(30):
        while not await recorder.async_add_executor_job(_confirmed, hass, expected):
            await asyncio.sleep(0.5)


async def async_import_invoices(hass: HomeAssistant, data: InvoiceCSV) -> set[datetime]:
    """Añadir facturas posteriores a la última fecha de cada serie."""
    recorder = get_instance(hass)
    try:
        if not await asyncio.wait_for(asyncio.shield(recorder.async_db_ready), timeout=30):
            raise HomeAssistantError("La base de datos de Recorder no está disponible")
        plan = await recorder.async_add_executor_job(_plan_import, hass, data)
        expected = {}
        dates = set()
        for metadata, points in plan:
            async_add_external_statistics(hass, metadata, points)
            expected[metadata["statistic_id"]] = points[-1]
            dates.update(point["start"] for point in points)
        if expected:
            # La API de escritura encola el trabajo. Confirmar con una lectura
            # antes de liberar el bloqueo que comparten los botones y el horario.
            confirmation = asyncio.create_task(_async_confirm_import(hass, expected))
            try:
                await asyncio.shield(confirmation)
            except asyncio.CancelledError:
                await confirmation
                raise
    except TimeoutError as err:
        raise HomeAssistantError("Recorder no confirmó la importación a tiempo") from err
    return dates
