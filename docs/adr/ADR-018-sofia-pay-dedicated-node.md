# ADR-018: SOFIA PAY como servicio central en un VPS exclusivo

- **Estado:** Aceptado (en producción/migración: `erp`, `gateway` y `mercadowanka` integrados)
- **Fecha:** 2026-12-01
- **Nombre:** SOFIA PAY (antes "SOFIA PAYMENTS"), dominio `pay.sofiaerp.com`, decidido antes del primer despliegue.

## Contexto

Hay cuatro integraciones de Mercado Pago sobre la misma cuenta, todas dentro del VPS de Odoo y con distinto rigor
(`docs/architecture/current-state.md` § 5):

| Integración | Código |
|---|---|
| Pagos nativos de Odoo (portal, facturas) | addon `payment_mercadopago` |
| Venta de planes ERP en `sofiaerp.com` | `sofia_website_theme/controllers/checkout.py` |
| Marketplace Mercado Wanka | `wango_store/controllers/mercadopago_checkout.py` |
| Planes del gateway SUNAT | `sunat-gateway/app/api/billing.py` |

El Access Token y el secreto del webhook están en el entorno de los contenedores (`docker-compose.yml`) y en la base de
Odoo. El VPS de Odoo es el de mayor superficie de ataque (Odoo, addons, portal, marketplace, gateway): si cualquiera se
compromete, el token permite consultar pagos, crear cobros y **hacer reembolsos**. Además, cuatro implementaciones son
cuatro maneras de equivocarse al verificar un pago (la del checkout SaaS no verifica el importe y aprovisiona dentro del
webhook).

## Decisión

1. **`sofia-pay`**: un servicio FastAPI con base PostgreSQL propia, dominio `pay.sofiaerp.com`, que expone
   órdenes de pago a cualquier producto mediante una **clave de API por consumidor** (con alcances, p. ej. reembolsos
   solo para quien los necesite) e idempotencia.
2. **VPS exclusivo `pay-01`** (Linode 1 GB, Debian 13, sin Docker): solo el servicio de pagos, su PostgreSQL (solo
   localhost) y nginx. Sin Odoo, sin WordPress, sin otros servicios. SSH solo con clave y desde la IP de administración.
   Es el **único lugar con credenciales de Mercado Pago**.
3. Detrás de `PaymentProviderInterface`, la implementación `MercadoPagoProvider` (Checkout Pro) adapta la verificación
   estricta del billing del gateway y la validación `x-signature` existente: importe, moneda, referencia, cuenta
   receptora e idempotencia se comprueban **una sola vez**, para todos los productos.
4. El webhook solo registra y responde; la verificación contra la API y los cambios de estado ocurren en la outbox
   (ADR-019). Cada producto recibe **eventos firmados con HMAC** (mismo esquema que ADR-016) y decide qué activar.
5. Sin cobro recurrente automático ni pagos divididos en esta etapa.
6. **Migración sin cortes**, una integración por vez: cada preferencia trae su propio `notification_url`, así que las
   integraciones viejas y SOFIA PAY conviven. Orden: checkout SaaS de `sofiaerp.com` → billing del gateway → addon de Odoo
   (reemplazado por un addon delgado que crea la orden en SOFIA PAY) → Mercado Wanka (tras validar su modelo de fondos de
   terceros). Al final se **revocan las credenciales viejas** y ninguna queda en el VPS de Odoo.

## Alternativas consideradas

| Opción | Por qué no |
|---|---|
| Dejarlo en el VPS de Odoo, endurecido | El token sigue al alcance de la pieza más expuesta |
| VPS comercial compartido (pagos + otros servicios públicos) | Más barato, pero los pagos comparten servidor con servicios de cara al público |

## Consecuencias

- Un servidor más (≈ USD 5–6/mes) y un servicio más que operar, a cambio de un solo lugar para auditar, conciliar,
  rotar el token y añadir pasarelas.
- Si `pay-01` cae, no se puede cobrar (lo ya activo sigue funcionando). Se mitiga con monitoreo y con la consulta de
  respaldo a Mercado Pago, que recupera los pagos cuyo webhook se perdió.
- Los backups de `pay-01` contienen datos financieros: la copia remota viaja **solo cifrada** (age) y la clave privada
  no vive en ningún servidor.
- Hay que validar con Mercado Pago Perú que una misma cuenta admita la aplicación nueva junto a las actuales y, para
  Mercado Wanka, el modelo de fondos de terceros.
