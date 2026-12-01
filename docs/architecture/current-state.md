# Estado actual del ecosistema SOFIA (auditoría Fase 0)

- **Fecha:** 2026-11-30 · **Método:** lectura del código (`DevCios/sofiaerp-saas` en el commit `2494d30`
  y carpetas vecinas) y de la salida de comandos de solo lectura que el usuario ejecutó en el VPS.
- **Límite:** no hubo acceso directo al VPS ni a sus bases de datos. Lo marcado **[VERIFICAR]** depende del
  estado de producción y debe confirmarse con los comandos de solo lectura de la sección 9.

## 1. Inventario de repositorios y carpetas

| Ubicación | Tipo | Contenido | Estado |
|---|---|---|---|
| `DevCios/sofiaerp-saas` | Repo Git (`github.com/DevCios/sofiaerp-saas`, rama `main`, 254 commits desde 2026-11-22) | Monorepo: control plane, gateway SUNAT, addons Odoo, app POS, infraestructura, docs | **Fuente de verdad**; es lo que corre en producción |
| `DevCios/payment_mercadopago` | Carpeta sin Git | Versión anterior del addon de Mercado Pago (usa `payment_acquirer`, modelo de Odoo ≤15) | Obsoleta; la versión vigente está en el monorepo |
| `DevCios/addons-mw` | Carpeta sin Git | Copia previa de los addons de Mercado Wanka (`wango_*`) y otro `payment_mercadopago` | Duplicado del monorepo; no usar |
| `DevCios/addons-ventas`, `addons-edurgente` | Carpetas sin Git | Localización Perú anterior, e-learning | Fuera del alcance SOFIA actual |
| `DevCios/v20_ce` | Carpeta sin Git | `docker-compose`, `Dockerfile.odoo`, `addons/custom`, `addons/edi`, `patches` | Entorno local/antiguo; **no contiene el código fuente del núcleo de Odoo 20** |
| `DevCios/sm-factory`, `sm-industrial`, `ARTEX`, `ECC` | Repos Git de terceros/otros proyectos | — | Fuera del alcance |

Los **repositorios de SOFIA WEB, HAZTE CORE y SOFIA PAYMENTS no existen**: son productos nuevos.

## 2. Tecnologías y versiones (monorepo)

| Componente | Ruta | Tecnología | Versiones fijadas |
|---|---|---|---|
| Control Plane API | `control-plane/backend` | FastAPI, SQLAlchemy 2 async, Pydantic v2, Celery, Argon2, PyJWT RS256 | fastapi `>=0.111,<0.116`, sqlalchemy `>=2.0.30,<2.1`, celery `>=5.4,<5.5`, Python 3.11 |
| Panel admin | `control-plane/backend/app/api/admin_ui.py` | HTML + Tailwind CDN servido por FastAPI | — |
| Frontend Next.js | `control-plane/frontend` | Next.js + Tailwind (4 componentes) | **[VERIFICAR]** no aparece en `docker-compose.yml`: no se despliega |
| SUNAT Gateway | `sunat-gateway` | FastAPI, Celery, firma XML, SOAP SUNAT, MCP/OAuth | Python 3.11 |
| ERP | `products/sofia-erp` + imagen `sofia-odoo-runtime:20.0` | Odoo 20 Community | 9 addons SOFIA, 17 de localización Perú, 5 de Mercado Wanka |
| Verticales | `products/{industrial-services,projects,quality}` | Addons Odoo | Esqueletos `*_core` |
| POS Express | `pos-express-app` | Tauri (Windows) + Capacitor (Android) | CI propio |
| Edge | `infrastructure/docker/nginx` | nginx 1.27-alpine | — |
| Datos | `docker-compose.yml` | PostgreSQL 16-alpine, PgBouncer (`edoburu/pgbouncer:latest`, **sin versión fijada**), Redis 7-alpine | — |
| Monitoreo | `infrastructure/monitoring` | Prometheus, Alertmanager, Loki | **Solo configuración: no está en `docker-compose.yml`** |
| Backups | `infrastructure/docker/backups` | `backup_platform.sh` + rclone a Google Drive (cuenta de servicio) | Cron recomendado a las 02:30; **[VERIFICAR]** instalado |
| Despliegue | `infrastructure/scripts/safe_update.sh` | Bash: prueba módulos en contenedor aislado, aplica y vuelve atrás | Probado en esta sesión |
| CI | `.github/workflows` | Tests backend + build POS | — |

## 3. Diagrama de la arquitectura actual

```mermaid
flowchart LR
  subgraph Internet
    U[Usuarios / clientes]
    MP[(Mercado Pago API)]
    SUNAT[(SUNAT SOAP)]
  end
  subgraph VPS["VPS producción 172.105.156.132 (Docker Compose)"]
    NGX[nginx edge-router<br/>:80/:443]
    subgraph app[red sofia-net-app]
      CP[control-plane-api<br/>FastAPI]
      CPW[control-plane-worker<br/>Celery]
      ODOO[odoo-runtime<br/>Odoo 20, 2 workers]
      GW[sunat-gateway-api<br/>FastAPI]
      GWW[sunat-gateway-worker<br/>Celery]
    end
    subgraph data[red sofia-net-data]
      PGB[PgBouncer]
      PG[(PostgreSQL 16<br/>sofia_central_db<br/>sofia_tenant_* · gateway)]
      RD[(Redis 7)]
    end
  end
  U --> NGX
  NGX -- "api/auth/admin.sofiaerp.com" --> CP
  NGX -- "sofiaerp.com (sitio + checkout)" --> ODOO
  NGX -- "*.sofiaerp.com / *.hazte.app<br/>auth_request → X-Odoo-dbfilter" --> ODOO
  NGX -- "gateway.sofiaerp.com" --> GW
  NGX -. "resolve/$host" .-> CP
  ODOO -- "aprovisionar tenant (HTTP + INTERNAL_SERVICE_KEY)" --> CP
  ODOO -- "preferencias / verificación" --> MP
  GW -- "preferencias / verificación" --> MP
  GW --> SUNAT
  CP & CPW & ODOO & GW & GWW --> PGB --> PG
  CP & CPW & GW & GWW --> RD
```

Dominios servidos hoy: `sofiaerp.com`/`www` (sitio Odoo de la base `sofia_tenant_sofiaerp`), `api.`/`auth.`/`admin.`
(control plane), `gateway.` (gateway), `tienda.` (301 a `mercadowanka.com`), `*.sofiaerp.com` y, desde hoy,
`*.hazte.app` (ERP de tenants vía resolvedor). Ejemplos inactivos: `apisunat.pro`, `mercadowanka.com`
(**[VERIFICAR]** activos en el VPS como `.conf`).

## 4. Cómo funciona hoy

| Tema | Implementación real | Ubicación |
|---|---|---|
| Clientes / organizaciones | `Tenant` (slug, base `sofia_tenant_<slug>`, filestore, estado, plan y pago) + `TenantDomain` | `control-plane/backend/app/models/tenant.py` |
| Usuarios | `User` (Argon2, MFA TOTP) + `UserTenantMembership` (rol por tenant) en el control plane; usuarios Odoo propios en cada base; `GatewayUser` aparte en el gateway | `models/user.py`, `sunat-gateway/app/models` |
| Autenticación | Login email+clave con `LoginGuard` (Redis), MFA, OIDC con PKCE (`/oauth/authorize`, `/oauth/token`), JWT RS256 con JWKS público. Odoo valida el JWT con la clave pública (`sofia_auth_bridge`, `/sofia/auth/callback`). El gateway acepta SSO con el JWKS del control plane | `api/v1/auth.py`, `core/security.py`, `sofia_auth_bridge` |
| Permisos | `is_superadmin`, roles por membresía, `verify_admin_or_internal` (JWT superadmin o `X-Internal-Service-Key`) | `api/deps.py` |
| Productos y planes | `Product`, `ProductPlan` (límites de usuarios, sesiones, almacenamiento), `Subscription` (TRIAL/…, periodo, extras) | `models/product.py` |
| Derechos de servicio | `/tenants/{id}/entitlements` y `/by-db/{db}/entitlements` consumidos por Odoo | `api/v1/entitlements.py` |
| Órdenes | No hay modelo de orden en el control plane. El checkout del sitio crea `sale.order` + `crm.lead` en Odoo (`sofia_tenant_sofiaerp`); el gateway tiene `BillingOrder` propio | `sofia_website_theme/controllers/checkout.py`, `sunat-gateway/app/models` |
| Pagos | 4 integraciones Mercado Pago independientes (sección 5) | — |
| Suscripciones | Doble fuente: campos `plan_code`/`payment_status`/`subscription_expires_at` en `Tenant` **y** modelo `Subscription`; tareas de "dunning" en Celery | `services/billing_service.py`, `tasks/billing_tasks.py` |
| Aprovisionamiento | Control plane crea la base desde `sofia_template_db`, parámetros (`web.base.url`, `sofia.tenant_domain`) y usuarios, sin `docker.sock` (ADR-005) | `services/provisioning_service.py` |
| Notificaciones | **No hay envío de correo** en control plane ni gateway; solo el correo de Odoo | — |
| Integraciones | Odoo → control plane (HTTP interno con `X-Internal-Service-Key`); Mercado Wanka → ERP del vendedor (webhook HMAC por host, ADR-016); gateway → SUNAT | — |
| Despliegue | `git pull` + `safe_update.sh` (módulos Odoo) + `docker compose build/up` | `infrastructure/scripts` |
| Backups | `pg_dump` por base + filestore + rclone; endpoint de backup por tenant en el control plane (`pg_dump` dentro de una petición async) | `backups/backup_platform.sh`, `api/v1/tenants.py` |
| Monitoreo | `/api/v1/health`, `/metrics` (Prometheus) en el control plane; Prometheus/Loki **no desplegados** | — |

## 5. Auditoría de Mercado Pago

Una sola cuenta: las cuatro integraciones usan el mismo `MP_ACCESS_TOKEN` (o equivalente).

| # | Integración | Dónde | Para qué | Checkout | Webhook y firma | Verificación del pago | Idempotencia | Registro |
|---|---|---|---|---|---|---|---|---|
| 1 | `payment_mercadopago` (addon Odoo, LGPL-3, "Axadoo / SOFIA") | `products/sofia-erp/addons/payment_mercadopago` | Proveedor de pago nativo de Odoo (`payment.provider`/`payment.transaction`): facturas y pedidos del portal | SDK `mercadopago` (pago directo con token de tarjeta del JS de MP; tokeniza tarjetas como `payment.token`) | `/payment/mercadopago/notify`: **sin validar `x-signature`**; mitigado porque vuelve a consultar el pago por API | Consulta `GET /v1/payments/{id}` y aplica el estado a la transacción por `external_reference` | La de Odoo (estado de `payment.transaction`) | `payment.transaction` de Odoo. **Reembolsos implementados** (`_send_refund_request`) |
| 2 | Checkout SaaS de SOFIA ERP | `sofia_website_theme/controllers/checkout.py` | Venta de planes ERP en `sofiaerp.com` → aprovisionar tenant | Preferencia `POST /checkout/preferences`, `external_reference = SOFIA-SUB-<sub>-<ruc>`, `metadata` con subdominio, plan, email | `/checkout/webhook/mercadopago`: valida `x-signature` (HMAC) en modo fail-closed | Solo comprueba `status == approved`; **no compara importe, moneda ni referencia** | Depende de que el control plane responda "ya existe" | **Ningún registro de pago**; `sale.order` se crea antes del pago y no se marca pagada |
| 3 | Checkout Mercado Wanka | `addons_mw/wango_store/controllers/mercadopago_checkout.py` | Compras en el marketplace | Preferencia, `external_reference = MW-<id>-<nombre>`, `statement_descriptor` | Valida `x-signature` (fail-closed) | Compara **importe, moneda y referencia** con el pedido | Por `client_order_ref` del pedido | Confirma `sale.order` |
| 4 | Facturación del gateway | `sunat-gateway/app/api/billing.py` | Planes del API SUNAT | Preferencia, `external_reference = GW-PLAN-<orden>`, PEN | `/api/v1/billing/mp-webhook`: valida `x-signature` (fail-closed) | Compara **importe, moneda y referencia** | `BillingOrder.mp_payment_id` **único** | `BillingOrder` (PENDING/PAID/FAILED) |

Hallazgos:

1. **Variables de entorno inconsistentes en la integración 2.** Lee `MERCADOPAGO_ACCESS_TOKEN` y
   `MERCADOPAGO_WEBHOOK_SECRET`, pero `docker-compose.yml` solo define `MP_ACCESS_TOKEN` y `MP_WEBHOOK_SECRET`.
   El token puede salir del registro `payment.provider`, pero el secreto solo de `ir.config_parameter`
   `mercadopago.webhook_secret`. Si ese parámetro no existe, **todos los webhooks del checkout SaaS se rechazan**
   y el tenant solo se crea si el cliente vuelve a `/checkout/success`. **[VERIFICAR]** en producción.
2. **El aprovisionamiento se ejecuta dentro del webhook y de la página de éxito** (llamada HTTP síncrona al
   control plane), contra la regla "el webhook solo registra".
3. **Cuatro implementaciones** de lo mismo (crear preferencia, validar firma, consultar pago), con distinto rigor.
   La del gateway (4) es la más completa y la del checkout SaaS (2) la más débil.
4. **Sin conciliación ni libro de transacciones común**; reembolsos solo en el addon de Odoo.
5. Ninguna integración comprueba la antigüedad de `ts` en `x-signature` (protección contra repetición);
   la idempotencia lo mitiga en 3 y 4.
6. Credenciales: entorno (`MP_*`) o base de datos de Odoo (`payment.provider`, `ir.config_parameter`); no hay
   separación explícita de credenciales de prueba y producción.
7. **Dinero de terceros:** Mercado Wanka cobra todo en la cuenta de SOFIA y liquida a vendedores (comisión
   `5% + S/ 0.50`, custodia). No se usa el modelo marketplace de Mercado Pago (cobro en nombre del vendedor con
   comisión de aplicación). Su disponibilidad en Perú y las implicancias contractuales y regulatorias de custodiar
   fondos de terceros **no están validadas** (decisión pendiente).

¿Se puede extraer a SOFIA PAYMENTS? **Sí, adaptando, no reconstruyendo:** el patrón `BillingOrder` + verificación
estricta del gateway y la validación de firma ya existente son la base; ver `reuse-matrix.md` y `sofia-payments.md`.

## 6. Auditoría de Odoo 20 (código)

| Addon | Función | Observaciones |
|---|---|---|
| `sofia_dbfilter_header` | Selecciona la base por `X-Odoo-dbfilter` del edge | Pieza clave del aislamiento (ADR-015) |
| `sofia_auth_bridge` | Login con JWT del control plane, `/sofia/runtime/status`, `/my/subscription` | Su vista de portal falló al **instalarse** en la base principal (causa no identificada; log sobrescrito) |
| `sofia_website_theme` | Sitio comercial `sofiaerp.com`, precios, checkout SaaS, portal | Contiene la integración MP nº 2 y la creación de `sale.order`/`crm.lead` |
| `payment_mercadopago` | Proveedor de pago Odoo | Usa un campo `provider` propio (patrón de Odoo ≤15) junto al `code` nativo: **[VERIFICAR]** que funcione en Odoo 20 |
| `sofia_pos_express` | POS ligero + API | Diarios Boleta/Factura/Ticket interno |
| `sofia_pe_taxes`, `l10n_pe_edi_sofia`, `addons_pe/*` | Localización Perú, EDI SUNAT, SIRE, PLE | — |
| `sofia_marketplace_connector` | Recibe pedidos de Mercado Wanka en el ERP del vendedor | Webhook HMAC por host (ADR-016) |
| `addons_mw/wango_*` | Marketplace Mercado Wanka | Integración MP nº 3 |
| `responsive_web` | Ajustes de interfaz | — |

Módulos **instalados** por base, usuarios y empresas: **[VERIFICAR]** (requiere consulta de solo lectura).
No se encontró uso de funciones Enterprise. API externa usable para integraciones: JSON-RPC/XML-RPC estándar de
Odoo (la disponibilidad de la API "JSON-2" con claves de API en Odoo 20 debe confirmarse contra el código fuente,
que no está en el entorno local).

## 7. APIs y autenticación entre servicios

| Llamada | Autenticación | Riesgo |
|---|---|---|
| Odoo → control plane (aprovisionar, disponibilidad, entitlements) | `X-Internal-Service-Key` compartida | Una sola clave maestra para todos los servicios internos (pendiente desde ADR-016) |
| nginx → control plane (`/resolve/$host`) | Red interna | Cada petición a un ERP consulta el control plane: **sin caché**; si el control plane cae, caen los ERP |
| Gateway → control plane (SSO) | JWKS público RS256 | Correcto |
| Mercado Wanka → ERP vendedor | HMAC por host y tiempo (ADR-016) | Correcto |
| Mercado Pago → integraciones 2-4 | `x-signature` HMAC | Correcto salvo antigüedad de `ts` |
| Mercado Pago → addon Odoo | Ninguna (re-consulta API) | Aceptable; recomendable firmar |

## 8. Fortalezas que hay que conservar

- Base por tenant + `X-Odoo-dbfilter` decidido por el edge, nunca por el cliente.
- JWT RS256 con JWKS; clave privada solo en el control plane (ADR-016).
- Secretos fail-closed en producción (ADR-015) y `LoginGuard` contra fuerza bruta.
- Aprovisionamiento sin `docker.sock` (ADR-005).
- Verificación de pagos del gateway (importe + moneda + referencia + `payment_id` único).
- `safe_update.sh`: actualizaciones probadas antes de tocar producción, con vuelta atrás.
- Dominios centralizados en `app/core/domains.py` (ADR-017) y nombres reservados únicos.

## 9. Comandos de solo lectura pendientes en el VPS

```bash
free -m; nproc; df -h /; docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}'
crontab -l | grep -i backup; ls -lt /var/backups/sofia* 2>/dev/null | head
cd /opt/sofiaerp/infrastructure/docker && set -a && . ./.env && set +a
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d sofia_tenant_sofiaerp -Atc \
 "SELECT name FROM ir_module_module WHERE state='installed' AND (name LIKE 'sofia%' OR name LIKE 'payment%' OR name LIKE 'wango%') ORDER BY 1"
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d sofia_tenant_sofiaerp -Atc \
 "SELECT key FROM ir_config_parameter WHERE key LIKE 'mercadopago.%'"   # solo nombres, no valores
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT slug, status FROM tenants ORDER BY 1"
```
