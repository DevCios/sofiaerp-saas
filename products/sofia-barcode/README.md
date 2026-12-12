# SOFIA BARCODE

Generador de códigos de barras en línea para `barcode.sofiaerp.com`: EAN-13, EAN-8, UPC-A, Code 128,
Code 39, ITF-14 y Codabar, uno a uno o por lotes (rango, lista, Excel o la fórmula F1 × F2), con
descarga PNG, SVG, PDF de etiquetas y Excel, planes con límite de consumo y panel de administración.

## Probarlo en local
```bash
cp .env.example .env        # completar POSTGRES_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD y PAYMENTS_SANDBOX_SECRET
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```
Abrir http://localhost:8090. Para detenerlo: `docker compose down` (con `-v` se borran los datos).

## Pruebas
```bash
docker build -t bc-test -f backend/Dockerfile.test backend
docker run --rm -v "$PWD/backend:/src:ro" bc-test sh -c "cp -r /src/. /w && pytest -q -p no:cacheprovider"
```
Con `-e EXCEL_REFERENCIA=/ruta/al/excel.xlsx` se comparan además los códigos con el archivo original.

## Documentación
- [Instalación y despliegue](docs/INSTALACION.md)
- [API REST](docs/API.md)
- [Arquitectura](docs/ARQUITECTURA.md) y ADR-029
- [Análisis del Excel](docs/ANALISIS-EXCEL.md)

## Lo que debe saberse
- Los números EAN, UPC e ITF para venta en comercios deben ser asignados por GS1; la plataforma no asigna identificadores.
- SOFIA PAY aún no está integrado. Los pagos quedan pendientes y un administrador los confirma.
- SOFIA ID aún no está integrado; la autenticación es propia.
