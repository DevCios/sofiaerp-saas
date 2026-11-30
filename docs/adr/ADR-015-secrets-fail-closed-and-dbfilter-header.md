# ADR-015: Secretos obligatorios (falla cerrado) y selección de base por `X-Odoo-dbfilter`

- **Estado:** Aceptado
- **Fecha:** 2026-11-30
- **Ámbito:** `infrastructure/docker`, `control-plane/backend`, `sunat-gateway`, addons Odoo

## Contexto

El análisis general del repositorio encontró dos fallas críticas:

1. **Secretos con valor por defecto público.** `docker-compose.yml` y el código usaban valores de respaldo
   (`INTERNAL_SERVICE_KEY`, `APP_SECRET_KEY`, `SUNAT_VAULT_MASTER_KEY`, `GATEWAY_JWT_SECRET`, contraseña
   `SofiaAdmin2026!`). Si una variable faltaba en `.env`, producción arrancaba con secretos conocidos:
   acceso a la API interna del hub Mercado Wanka, renovaciones de suscripción sin pago y descifrado del vault de `.pfx`.
2. **`X-Odoo-dbfilter` ignorado.** Nginx enviaba el header, pero ningún módulo lo leía. Odoo elegía la base con
   `^sofia_tenant_%d$` (primer label del Host): los slugs con guion (`a-b` → base `sofia_tenant_a_b`) y los dominios
   propios no podían funcionar, y la protección contra Host Header Injection no estaba activa.

## Decisión

### Secretos
- Compose usa `${VAR:?mensaje}` para `APP_SECRET_KEY`, `INTERNAL_SERVICE_KEY`, `SOFIA_SUPERADMIN_PASSWORD`,
  `SUNAT_VAULT_MASTER_KEY`, `GATEWAY_JWT_SECRET`, `POSTGRES_PASSWORD` y `REDIS_PASSWORD`: sin ellos no arranca.
- Control Plane: `get_insecure_secret_errors()` y aborto del arranque en `ENVIRONMENT=production`. El superadmin
  solo se crea/sincroniza si `SOFIA_SUPERADMIN_PASSWORD` está definido.
- Gateway: `STRICT_SECRET_VALIDATION=True` por defecto; sin `GATEWAY_ADMIN_PASSWORD` el login de superadmin queda
  deshabilitado (nunca `"" == ""`).
- `INTERNAL_SERVICE_KEY` sin valor por defecto en Control Plane, Gateway y todos los addons Odoo: vacío = rechazo.

### Selección de base
- Nuevo módulo server-wide `sofia_dbfilter_header` (`server_wide_modules = base,web,sofia_dbfilter_header`).
  Envuelve `odoo.http.db_filter`: la base debe coincidir **completa** (`re.fullmatch`) con el header; sin header
  ninguna base es seleccionable por HTTP (falla cerrado). Las llamadas XML-RPC/JSON-RPC con `db` explícita no cambian.
- **Odoo 20:** `db_filter`/`db_list` viven en `odoo.http.router` y `_set_session_and_dbname` los usa como
  globales del módulo; el parche se aplica ahí (y en `odoo.http` si existe, para versiones antiguas).
  El header nativo `X-Odoo-Database` de Odoo 20 se descartó: marca la sesión como *stateless*
  (`session.can_save = False`), por lo que el login de navegador no persiste.
- `dbfilter = ^sofia_tenant_[a-z0-9_]+$` como techo: nunca se exponen bases de plataforma.
- Nginx borra (`proxy_set_header X-Odoo-dbfilter "";`) el header del cliente en toda ubicación hacia Odoo que no lo fije.

## Consecuencias

- **Despliegue:** completar `.env` con todos los secretos antes de `docker compose up` (ver `.env.example`).
- **Vault:** si producción corre hoy con la `SUNAT_VAULT_MASTER_KEY` por defecto, cambiarla deja ilegibles los `.pfx`
  ya cargados. Hay que re-cifrarlos (descifrar con la clave vieja, cifrar con la nueva) en una ventana de mantenimiento.
- **Rotación:** si algún secreto por defecto estuvo en producción, se considera comprometido y debe rotarse.
- `api.sofiaerp.com/web` y similares (sin header) ya no resuelven ninguna base, como corresponde.
- Si una versión futura de Odoo elimina `odoo.http.db_filter`, el módulo lo registra como `CRITICAL` al arrancar.
