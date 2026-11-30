# ADR-014: Endurecimiento de la API de POS Express (acceso, CORS, MFA e idempotencia)

- **Estado:** Aceptado
- **Fecha:** 2026-11-30
- **Módulo:** `products/sofia-erp/addons/sofia_pos_express` (20.0.1.1.0) + `pos-express-app/www`

## Contexto

La revisión del Sprint UI-1 encontró que la API `/pos_express/api/*`:

1. Aceptaba a **cualquier usuario activo** (incluidos usuarios portal) y operaba con `sudo()` sobre turnos y comprobantes sin validar empresa ni cajero.
2. Reflejaba cualquier `Origin` con `Access-Control-Allow-Credentials: true` y aceptaba la cookie de sesión Odoo con `csrf=False`.
3. Emitía tokens de app **sin segundo factor** (TOTP) y sin límite de intentos.
4. No era idempotente: un reintento de la cola offline podía emitir dos comprobantes SUNAT.
5. Tomaba precio y descuento del cliente.

## Decisión

- **Autorización:** solo usuarios internos (`share = False`) con el grupo `POS Express: Cajero`. Cada turno/comprobante se valida por empresa activa y por cajero asignado a la caja (`config.user_id`); el grupo Administrador puede operar cualquier caja de su empresa. La migración `20.0.1.1.0` asigna el grupo a quienes ya usaban el POS y al admin.
- **CORS:** lista blanca sin credenciales (orígenes Tauri/Capacitor + `ir.config_parameter` `sofia_pos_express.allowed_origins`). La sesión por cookie solo se acepta desde el mismo host (`Origin`/`Referer`).
- **Login de app:** exige TOTP cuando el usuario lo tiene activo (`totp_required` en la respuesta) y bloquea 15 min tras 5 intentos fallidos (por worker). El token se firma con `database.secret` y falla cerrado si no existe.
- **Idempotencia:** cada venta lleva `client_uuid`; `account.move.pos_express_client_uuid` con índice único parcial `(company_id, pos_express_client_uuid)`. Un reintento devuelve el comprobante existente (`duplicate: true`).
- **Precios:** el servidor usa `list_price` del catálogo; el descuento solo se aplica si `enable_discount` y se acota a 0–100 %.
- **QR SUNAT:** generado en el servidor (`RUC|TIPO|SERIE|NUMERO|IGV|TOTAL|FECHA|TIPO DOC|NRO DOC|`) como data URI; se elimina el servicio externo `api.qrserver.com`.

## Consecuencias

- Los tokens emitidos antes del despliegue quedan inválidos (cambia la derivación del secreto): los cajeros deben iniciar sesión otra vez. La cola offline se conserva y se reenvía.
- Usuarios internos sin el grupo Cajero pierden acceso al POS hasta que un administrador se lo asigne.
- El límite de intentos es en memoria por worker; con varios workers el límite efectivo es N × 5. Un limitador compartido (Redis) queda como mejora futura.
