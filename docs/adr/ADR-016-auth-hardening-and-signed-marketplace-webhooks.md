# ADR-016: Endurecimiento de autenticación, runtime Odoo y webhooks firmados

- **Estado:** Aceptado
- **Fecha:** 2026-11-30
- **Relacionado:** ADR-004 (identidad OIDC/JWT), ADR-009 (Mercado Wanka), ADR-015 (secretos fail-closed)

## Contexto

La revisión completa de `sofiaerp-saas` del 2026-11-30 encontró seis riesgos de prioridad alta:

1. El CI usaba `uses: setup-python@v5` (sin `actions/`): cada ejecución fallaba antes de las pruebas.
2. El control plane degradaba en silencio a HS256 (`APP_SECRET_KEY`) si faltaban las claves RSA.
3. La clave **privada** del JWT estaba montada en el contenedor Odoo, que solo valida tokens.
4. Los inicios de sesión (control plane, panel del gateway y OAuth MCP) no limitaban intentos fallidos.
5. Odoo no tenía `admin_passwd` (valor por defecto) y nginx no bloqueaba `/web/database/*`.
6. El webhook de pedidos de Mercado Wanka enviaba la clave maestra `INTERNAL_SERVICE_KEY` en la cabecera a
   `seller.sofia_tenant_url`, un valor configurable: quien controlara esa URL recibía la clave de toda la
   plataforma. Además, en nginx `/api/*` de los subdominios de tenant iba al control plane, por lo que el
   webhook nunca llegaba al Odoo del vendedor.

## Decisión

1. **CI:** `actions/setup-python@v5`.
2. **JWT:** en `ENVIRONMENT=production` no hay fallback HS256 (`JWTKeysMissingError`); el arranque registra
   un error crítico si faltan las claves. El fallback solo existe en desarrollo y pruebas.
3. **Claves en Odoo:** solo se monta `control-plane/keys/public/` (clave pública) en `/etc/sofia/keys`.
   `generate_keys.sh` copia la clave pública a esa carpeta.
4. **Fuerza bruta:** `LoginGuard` (Redis compartido, respaldo en memoria si Redis no responde): 5 fallos por
   cuenta o 30 por IP en 15 minutos → HTTP 429. Un login correcto limpia el contador de la cuenta.
5. **Gestor de bases:** `sofia-entrypoint.sh` genera una copia privada de `odoo.conf` con
   `admin_passwd = $ODOO_MASTER_PASSWORD` (aleatoria de un solo uso si está vacía). nginx responde 404 a
   `/web/database` en todos los server blocks que sirven Odoo.
6. **Webhook firmado:** el emisor firma `timestamp.cuerpo` con una clave derivada del host destino
   (`HMAC(INTERNAL_SERVICE_KEY, "mw-order:" + host)`); el receptor verifica host, cuerpo y antigüedad
   (≤ 5 minutos). La clave maestra ya no viaja por la red. nginx enruta `/api/sofia_marketplace/` de los
   subdominios de tenant al Odoo del tenant.

## Consecuencias

- Despliegue: reconstruir la imagen Odoo y recrear contenedores (`docker compose build odoo-runtime` y
  `docker compose up -d`), crear `control-plane/keys/public/jwt_public.pem` y recargar nginx.
- Un webhook firmado con un host distinto, cuerpo alterado o más de 5 minutos de antigüedad se rechaza (403)
  y el Outbox lo reintenta con la firma nueva.
- Pendiente: otras integraciones internas aún usan `X-Internal-Service-Key` por red interna; migrarlas a
  firmas por servicio queda como mejora futura.
