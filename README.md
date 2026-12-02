# CSV Statistics Importer

Integración personalizada para Home Assistant: importación de facturas de agua y gas desde CSV locales a estadísticas de largo plazo.

## Instalación

En Marketplace, añade `https://github.com/Caganch0/csv-statistics-importer` como integración personalizada. Instala la versión 0.8.1 y reinicia Home Assistant si actualizas una instalación existente. Configura CSV Statistics Importer en Ajustes → Dispositivos y servicios. Si ya existe una entrada, consérvala.

## Archivos de datos

Guarda tus archivos en `datos_consumo` dentro de la carpeta de configuración de Home Assistant, **fuera de www**. Utiliza UTF-8 y separador coma, fechas DD/MM/YYYY y punto decimal. No publiques facturas en GitHub.

Cabecera gas:
```csv
fecha,lectura_m3,consumo_m3,kwh_factura,importe_factura,kwh_total,importe_total
```
Cabecera agua:
```csv
Fecha,Periodo Facturado,Lectura m3,Consumo m3,Importe,Importe_Acumulado
```
Los acumulados deben ser coherentes con las diferencias de las facturas. Para agua, el periodo puede expresarse como `2026-Q1`, por ejemplo. Las estadísticas conservan la fecha original de la factura, no la fecha de importación ni el inicio del trimestre.

## Uso

La importación automática es opcional y está desactivada por defecto. Los once sensores leen los archivos al cargar la integración y se actualizan cuando se importa el archivo correspondiente; no hay sondeo periódico. Para importar manualmente:
```yaml
action: csv.import_statistics
data:
  file: /config/datos_consumo/gas.csv
```
Para agua, cambia `gas.csv` por `agua.csv`. Los botones de panel pueden invocar esa misma acción. Los registros antiguos no se sobrescriben automáticamente. Comprueba el estado `csv.estado` después de importar.

## Estadísticas externas

- `csv:gas_energy` (kWh)
- `csv:gas_volume` (m³)
- `csv:gas_cost` (EUR)
- `csv:water_volume` (m³)
- `csv:water_cost` (EUR)

El panel Energía utiliza los acumulados; las gráficas por factura pueden consultar el campo `state`. Los sensores de valores actuales no generan nuevas estadísticas de largo plazo. Haz una copia de seguridad de configuración y base de datos antes de actualizar.

## Compatibilidad

Versión de distribución orientada a Home Assistant 2026.11 o posterior. Integración personalizada, sin afiliación oficial con Home Assistant. La compatibilidad real con Marketplace y la carga de esta versión deben verificarse en una instalación de prueba. No se incluyen datos de usuario.
