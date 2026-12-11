# ADR-017: Estrategia de dominios y subdominios (tenants en `*.sofiaerp.com`)

- **Estado:** Actualizado (2026-12-01 — subdominios de clientes unificados en `*.sofiaerp.com`; `hazte.app` retirado como dominio por defecto)
- **Fecha:** 2026-11-30 (actualizado 2026-12-01)
- **Relacionado:** ADR-004 (identidad OIDC/JWT), ADR-015 (dbfilter por cabecera), ADR-016 (endurecimiento)

## Contexto

La plataforma crecerá en dos ejes: muchos clientes (un ERP por subdominio) y nuevos servicios
(`api`, `auth`, `admin`, `gateway`, `tienda`, correo...). Además, el dominio principal `sofiaerp.com`
podrá cambiar más adelante. El estado anterior tenía cuatro problemas:

1. `sofiaerp.com` estaba escrito a mano en ~200 lugares (control plane, Odoo, nginx, tests).
2. Clientes y servicios compartían `*.sofiaerp.com`: un cliente podía registrar un nombre que luego
   necesitara un servicio, y la lista de reservados estaba incompleta y solo se validaba al consultar
   disponibilidad, no al crear el tenant.
3. Las cookies y la reputación de los ERP de clientes compartían dominio con el login central y el
   panel de administración.
4. El certificado se emitía con `--standalone` y nombres sueltos: no cubre subdominios nuevos.

## Decisión

1. **Dos dominios separados:**
   - **Servicios de la plataforma:** `*.PLATFORM_DOMAIN` (hoy `sofiaerp.com`): `api.`, `auth.`,
     `admin.`, `gateway.`, `tienda.`, etc.
   - **ERPs de clientes:** `<slug>.TENANT_DOMAIN` (hoy **`hazte.app`**), por ejemplo `avantgarde.hazte.app`.
   - Los clientes existentes en `<slug>.sofiaerp.com` y `<slug>.erp.sofiaerp.com` siguen funcionando
     mediante `LEGACY_TENANT_DOMAINS` hasta que se migren.
   - Regla: en `sofiaerp.com` un subdominio es **o** un servicio (bloque `server_name` propio en nginx y
     nombre en `RESERVED_SLUGS`) **o** un tenant legacy de Odoo; nunca ambos. Los servicios nuevos se
     publican siempre en `sofiaerp.com` y los clientes nuevos siempre en `hazte.app`. Cuando el último
     tenant legacy migre, `sofiaerp.com` se quita de `LEGACY_TENANT_DOMAINS` y queda solo para servicios.
2. **Fuente única:** `control-plane/backend/app/core/domains.py` (`platform_domain()`, `tenant_domain()`,
   `tenant_url()`, `slug_from_host()`, `slug_error()`, `RESERVED_SLUGS`). Odoo recibe el dominio por la
   variable `SOFIA_TENANT_DOMAIN` y el parámetro `sofia.tenant_domain` que escribe el aprovisionamiento.
   Ningún código nuevo escribe un dominio a mano.
3. **Nombres reservados únicos** (`RESERVED_SLUGS`), validados al consultar disponibilidad **y** al crear
   el tenant. Un servicio nuevo de la plataforma se agrega a esa lista antes de publicarse.
4. **Resolución estricta del Host:** solo `<una etiqueta>.<dominio de tenants>`, sin puntos extra y nunca
   un nombre reservado; los dominios propios de clientes siguen pasando por `TenantDomain` verificado con
   TXT `_sofia-challenge`. El dbfilter lo sigue fijando el control plane (ADR-015).
5. **DNS y SSL de `hazte.app`:** un registro `A *.hazte.app` y un certificado comodín
   (`hazte.app` + `*.hazte.app`) emitido por **DNS-01** con `infrastructure/docker/issue-wildcard-cert.sh`.
   Un cliente nuevo no requiere tocar DNS, certificados ni nginx. `.app` está en la lista HSTS preload:
   solo HTTPS.
6. **Cambio de dominio = configuración:** cambiar `TENANT_DOMAIN` o `PLATFORM_DOMAIN` en `.env`, mover el
   anterior a `LEGACY_TENANT_DOMAINS`, emitir su comodín y activar su server block. Ambos dominios
   funcionan en paralelo durante la transición.

## Evolución prevista (no incluida en este cambio)

- **Proxy:** migrar el edge de nginx a **Caddy** (Apache 2.0) por su *On-Demand TLS*, que emite
  certificados para dominios propios de clientes consultando al control plane si están verificados.
- **DNS con API:** Cloudflare al inicio; **PowerDNS** (GPL) si se quiere DNS 100% propio. El control
  plane creará por API los registros de servicios, verificación y correo.
- **Correo:** Stalwart (AGPL, en VPS separado) publicará sus registros MX/SPF/DKIM/DMARC vía el DNS con API.
- **Caché de resolución:** `proxy_cache` en `/_sofia_resolve_tenant` con respuesta *stale* si el control
  plane no responde (resiliencia offline).
- Retirar `sofiaerp.com` escrito a mano en los textos de nginx, gateway y plantillas restantes.

## Consecuencias

- Despliegue: crear `A hazte.app` y `A *.hazte.app` hacia el VPS, emitir el comodín, copiar
  `nginx/conf.d/hazte.app.conf.example` a `hazte.app.conf`, definir `TENANT_DOMAIN` en `.env`,
  recrear `control-plane-api` y `odoo-runtime`, y recargar nginx.
- Los tenants nuevos reciben `web.base.url = https://<slug>.hazte.app`. Los existentes conservan su
  `web.base.url` hasta migrarlos (actualizar el parámetro y avisar al cliente).
- Un slug reservado o mal formado se rechaza también en `POST /tenants` (HTTP 400).

## Actualización 2026-12-11: `hazte.app` queda fuera de SOFIA

Desde el 2026-12-01 los clientes usan `<slug>.sofiaerp.com`. Se eliminan la configuración de Nginx de ejemplo y la
página "Ingresa a tu empresa" de `hazte.app`; el dominio queda libre para otro proyecto. Lo que este documento dice
sobre `hazte.app` es historial. El slug `hazte` sigue reservado.
