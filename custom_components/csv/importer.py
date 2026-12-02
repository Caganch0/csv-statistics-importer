"""Lectura y validación de los CSV de facturas."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DATA_DIRECTORY, GAS, WATER

_HEADERS = {
    GAS: (
        "fecha", "lectura_m3", "consumo_m3", "kwh_factura",
        "importe_factura", "kwh_total", "importe_total",
    ),
    WATER: (
        "fecha", "periodo facturado", "lectura m3", "consumo m3",
        "importe", "importe_acumulado",
    ),
}


class CSVValidationError(ValueError):
    """El fichero no se puede importar."""


@dataclass(frozen=True)
class Invoice:
    """Una factura con su fecha original y sus importes acumulados."""

    date: datetime
    period: str | None
    m3: float
    consumption: float
    cost: float
    cost_total: float
    kwh: float = 0.0
    kwh_total: float = 0.0


@dataclass(frozen=True)
class InvoiceCSV:
    """Contenido validado, ordenado por fecha y sin filas repetidas."""

    kind: str
    invoices: tuple[Invoice, ...]
    row_count: int
    duplicates: int
    last_date: str


def _number(value: str, column: str, *, allow_negative: bool = False) -> float:
    try:
        number = float(value)
    except ValueError as err:
        raise CSVValidationError(f"{column}: se esperaba un número") from err
    if not math.isfinite(number) or (number < 0 and not allow_negative):
        raise CSVValidationError(f"{column}: valor fuera de rango")
    return number


def _parse_invoice(row: list[str], kind: str) -> Invoice:
    try:
        day = datetime.strptime(row[0], "%d/%m/%Y")
    except ValueError as err:
        raise CSVValidationError("Fecha inválida. Usa día/mes/año") from err

    # Conservar la marca horaria local que utiliza el histórico existente.
    date = day.replace(hour=12, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    if kind == WATER:
        if not row[1]:
            raise CSVValidationError("Falta el periodo facturado")
        return Invoice(
            date, row[1], _number(row[2], "Lectura m3"), _number(row[3], "Consumo m3"),
            _number(row[4], "Importe", allow_negative=True),
            _number(row[5], "Importe_Acumulado", allow_negative=True),
        )
    return Invoice(
        date, None, _number(row[1], "lectura_m3"), _number(row[2], "consumo_m3"),
        _number(row[4], "Importe_factura", allow_negative=True),
        _number(row[6], "Importe_total", allow_negative=True),
        _number(row[3], "kwh_factura"), _number(row[5], "kwh_total"),
    )


def _read_csv_sync(config_dir: str, file_name: str, expected_kind: str | None) -> InvoiceCSV:
    try:
        private_dir = Path(config_dir).resolve() / DATA_DIRECTORY
        candidate = Path(file_name)
        path = candidate.resolve()
        if (
            not candidate.is_absolute()
            or private_dir.is_symlink()
            or not path.is_relative_to(private_dir)
            or path.suffix.casefold() != ".csv"
        ):
            raise CSVValidationError(
                f"Usa un archivo .csv dentro de {private_dir}"
            )
        if not path.is_file():
            raise CSVValidationError("El archivo CSV no existe o no se puede leer")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return _read_invoices(csv.reader(stream, strict=True), expected_kind)
    except (OSError, RuntimeError) as err:
        raise CSVValidationError("El archivo CSV no existe o no se puede leer") from err
    except UnicodeError as err:
        raise CSVValidationError("El archivo CSV debe estar codificado en UTF-8") from err
    except csv.Error as err:
        raise CSVValidationError(f"CSV mal formado: {err}") from err


def _read_invoices(reader, expected_kind: str | None) -> InvoiceCSV:
    header = tuple(field.strip().casefold() for field in next(reader, []))
    kind = next((name for name, columns in _HEADERS.items() if columns == header), None)
    if kind is None:
        raise CSVValidationError("La cabecera no coincide con el formato de gas o agua")
    if expected_kind is not None and kind != expected_kind:
        raise CSVValidationError("El archivo corresponde al otro suministro")

    invoices: dict[datetime, tuple[Invoice, str]] = {}
    count = 0
    for raw_row in reader:
        if not raw_row or (len(raw_row) == 1 and not raw_row[0].strip()):
            continue
        row = [value.strip() for value in raw_row]
        try:
            if len(row) != len(header):
                raise CSVValidationError(f"Se esperaban {len(header)} columnas")
            invoice = _parse_invoice(row, kind)
            previous = invoices.get(invoice.date)
            if previous is not None and previous[0] != invoice:
                raise CSVValidationError(f"Hay dos facturas distintas con fecha {row[0]}")
        except CSVValidationError as err:
            raise CSVValidationError(f"Línea {reader.line_num}: {err}") from err
        invoices[invoice.date] = (invoice, row[0])
        count += 1

    if not invoices:
        raise CSVValidationError("El archivo no contiene facturas")
    ordered = [invoices[day] for day in sorted(invoices)]
    return InvoiceCSV(
        kind, tuple(invoice for invoice, _ in ordered), count + 1,
        count - len(ordered), ordered[-1][1],
    )


async def read_csv(
    hass: HomeAssistant, file_name: str, expected_kind: str | None = None,
) -> InvoiceCSV:
    """Leer el fichero completo fuera del bucle de Home Assistant."""
    return await hass.async_add_executor_job(
        _read_csv_sync, hass.config.config_dir, file_name, expected_kind,
    )
