# Arquitectura

```
Navegador ──HTTPS──> NGINX ──/api──> backend (FastAPI) ──> PostgreSQL
                       └─────/─────> frontend (Next.js)
```
PostgreSQL solo está en la red interna. Ver ADR-029 para las decisiones.

```
backend/app/
  barcode_engine/  formatos, dígitos verificadores, fórmula y dibujo (sin base de datos)
  services/        consumo, generación, exportaciones, suscripciones, pagos, auditoría
  api/             rutas REST (/api/v1)
  models/ core/    tablas, configuración, seguridad, errores
frontend/src/      app (páginas), components, lib (cliente de la API)
```
