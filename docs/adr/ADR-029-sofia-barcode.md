# ADR-029: SOFIA BARCODE, plataforma de códigos de barras (barcode.sofiaerp.com)

## Estado
Aceptado.

## Decisión
- Producto independiente en `products/sofia-barcode/`, con base de datos y despliegue propios.
- Backend FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL. Frontend Next.js + TypeScript + Tailwind.
- Sin Redis ni Celery: el volumen inicial no los justifica. Las exportaciones pesadas
  se sirven por rangos con un límite de concurrencia.
- Sesiones en base de datos con cookie `HttpOnly`, `SameSite=Lax`, y cabecera propia
  contra CSRF. Contraseñas con Argon2. Claves API solo en el plan que las incluya.
- `python-barcode` aporta el patrón de barras; el dibujo (PNG, SVG, PDF) es propio
  para controlar zonas de silencio, nitidez, colores y rotación.
- Pagos detrás de una interfaz de proveedor: `manual` (registro por un administrador)
  y `sandbox` (pruebas, notificación firmada). SOFIA PAY se integrará como otro proveedor.
- Precios, límites, periodo y funciones de cada plan viven en la base de datos.
- Preparado para SOFIA ID: la identidad está aislada en `auth`.
- Diseño: paleta oficial Odoo 20 (`docs/design-system-odoo20.md`).

## Reglas de consumo
Cada código único nuevo de un usuario consume una unidad. Repetirlo o volver a
descargarlo no consume. Todo se valida en el backend.
Cada código único nuevo de un usuario consume una unidad. La vista previa es una imagen
marcada que un lector no puede leer, para que no reemplace a la descarga.
