# SOFIA PAYMENTS — diseño propuesto

Motor de pagos del ecosistema, en un VPS exclusivo (`pay-01`, ADR-018). **No pertenece a Odoo:** cualquier producto lo usa por API.
Su única responsabilidad es confirmar el resultado financiero. No factura, no contabiliza, no activa servicios y no
aprovisiona.

## 1. Decisión de base: extraer y adaptar, no reconstruir

| Opción | Ventajas | Desventajas | Veredicto |
|---|---|---|---|
| Mantener los pagos dentro de Odoo (addon `payment_mercadopago`) | Ya existe; contabilidad integrada | Los pagos de cualquier producto dependen de que Odoo esté disponible (contra la regla 18); el modelo `payment.transaction` está pensado para documentos de Odoo | Solo para flujos propios de Odoo (**AISLAR**) |
| Usar el billing del gateway como servicio común | Es la implementación más correcta | Mezclado con usuarios y planes del gateway | Su lógica pasa a ser el **núcleo** del nuevo servicio |
| **Servicio nuevo `sofia-payments` (FastAPI) que reutiliza esa lógica** | Independiente; mismo stack que el equipo ya domina; contrato único para todos | Un servicio más que operar | **Recomendado** |

Stack: Python 3.11, FastAPI, SQLAlchemy 2 async, PostgreSQL (base propia `sofia_payments`). Las tareas en segundo
plano se ejecutan **sin Redis ni Celery en el MVP**: una tabla `outbox` que un bucle del mismo proceso procesa
(`SELECT … FOR UPDATE SKIP LOCKED`). Celery se añade solo si el volumen lo justifica.

## 2. Componentes

```mermaid
flowchart LR
  subgraph PAY[sofia-payments]
    API[API para productos<br/>/v1/payment-orders]
    WH[Receptor de webhooks<br/>/webhooks/mercadopago]
    CORE[Servicio de pagos<br/>máquina de estados]
    PI[[PaymentProviderInterface]]
    MPP[MercadoPagoProvider]
    OUT[Outbox de eventos<br/>notifica a productos]
    REC[Conciliación]
    AUD[(Auditoría)]
  end
  API --> CORE --> PI --> MPP
  WH --> CORE
  CORE --> OUT
  CORE --> AUD
  REC --> MPP
```

```python
class PaymentProviderInterface(Protocol):
    code: str
    async def create_checkout(self, order: PaymentOrder, attempt: PaymentAttempt) -> CheckoutSession: ...
    def verify_webhook(self, headers: Mapping[str, str], query: Mapping[str, str], body: bytes) -> WebhookCheck: ...
    async def fetch_transaction(self, provider_payment_id: str) -> ProviderTransaction: ...
    async def refund(self, transaction: Transaction, amount: Decimal | None) -> ProviderRefund: ...
    async def list_settlements(self, since: datetime, until: datetime) -> list[ProviderSettlementLine]: ...
```

`MercadoPagoProvider` (única implementación del MVP) reúne en un solo lugar:

- la verificación estricta del gateway: importe, moneda y `external_reference` deben coincidir;
- la validación `x-signature`, añadiendo una ventana de antigüedad para `ts`;
- reembolsos con `POST /v1/payments/{id}/refunds`, siguiendo el addon de Odoo.

## 3. Modalidad de checkout

- **MVP: Checkout Pro** (preferencia + redirección a Mercado Pago). Mercado Pago es quien captura los datos de
  tarjeta, así que SOFIA no almacena ni toca tarjetas. Es la modalidad que ya usan las integraciones 2, 3 y 4.
- Cada producto puede tener su propia página de retorno (`back_urls` hacia `pagos.sofiaerp.com/retorno/<id>`, que
  luego redirige al producto). Esa página **solo informa**: nunca confirma el pago.
- Checkout Bricks (embebido) y otros medios locales se evalúan después. Hay que **validar en la documentación
  oficial de Mercado Pago Perú** qué medios y modalidades están disponibles (Yape, PagoEfectivo, cuotas)
  antes de prometerlos.

## 4. Estados

Pago (`PaymentOrder.status`), mapeado desde Mercado Pago:

| Mercado Pago | SOFIA |
|---|---|
| `pending`, `in_process`, `authorized` | `pending` |
| `approved` | `approved` |
| `rejected` | `rejected` |
| `cancelled` | `cancelled` |
| `refunded` (total) | `refunded` |
| `charged_back`, `in_mediation` | `disputed` |

Transiciones válidas: `pending → approved | rejected | cancelled`, `approved → refunded | disputed`,
`disputed → approved | refunded`. Cualquier otra se registra como anomalía y no cambia el estado.

## 5. Contrato API (borrador para la Fase 1)

Autenticación de productos: cada producto consumidor (`consumer_app`) tiene una clave de API (se guarda su hash) y un
secreto para firmar notificaciones. Toda creación lleva la cabecera `Idempotency-Key`.

```http
POST /v1/payment-orders
Idempotency-Key: erp-order-7f3c…
{
  "consumer_order_ref": "ERP-ORD-000123",     // único por producto consumidor
  "organization_ref": "org_…", "customer_ref": "usr_…",
  "concept": "SOFIA ERP · Plan Negocio · Anual",
  "currency": "PEN", "amount": "290.00",
  "return_url": "https://sofiaerp.com/mi-cuenta/pedidos/ERP-ORD-000123",
  "correlation_id": "c-…"
}
→ 201 { "id": "po_…", "status": "pending", "checkout_url": "https://www.mercadopago.com.pe/checkout/…" }

GET  /v1/payment-orders/{id}                 → estado y transacciones
POST /v1/payment-orders/{id}/refunds         → { "amount": "290.00", "reason": "…" }   (solo personal autorizado)
GET  /v1/reconciliation?from=…&to=…          → líneas conciliadas y diferencias
POST /webhooks/mercadopago                   → solo Mercado Pago
```

Notificación al producto (outbox con reintentos exponenciales; mismo esquema de firma que ADR-016):

```http
POST https://sofiaerp.com/api/payments/events        // el webhook_url del consumidor
X-Sofia-Timestamp: 1764560000
X-Sofia-Signature: sha256=…                   // HMAC(secreto_del_consumidor, ts + "." + cuerpo)
{ "event_id": "pe_…", "type": "payment.approved", "payment_order_id": "po_…",
  "consumer_order_ref": "ERP-ORD-000123", "amount": "290.00", "currency": "PEN", "occurred_at": "…" }
```

El producto responde 2xx cuando lo registra. Si no lo recibe, también puede consultar `GET /v1/payment-orders/{id}`
(*pull* como respaldo).

## 6. Flujo del webhook (sin trabajo pesado dentro)

1. Validar `x-signature` y la antigüedad de `ts`. Si falla, responder 401 y registrarlo.
2. Guardar `WebhookEvent`. Si `x-request-id` ya se procesó, responder 200 y no hacer nada más (idempotencia).
3. Responder 200 de inmediato.
4. Un trabajo de la outbox consulta `GET /v1/payments/{id}` (la fuente de verdad), valida importe, moneda y
   referencia, crea o actualiza la `Transaction` (`provider_payment_id` único) y aplica la transición de estado.
5. Si el estado cambió, se emite un `PaymentEvent` y se notifica al producto. **Ningún aprovisionamiento ocurre aquí.**

Diagrama completo: `payment-flow.md`. Modelo de datos: `database-model.md`.

## 7. Seguridad

- Solo HTTPS. Credenciales de Mercado Pago **por entorno** (`test`/`prod`) en variables o un archivo de secretos
  fuera del repositorio; nunca en la base de datos en texto plano.
- Webhooks firmados con ventana de tiempo; verificación del pago siempre contra la API oficial.
- Idempotencia en tres niveles: `Idempotency-Key` del producto, `x-request-id` del webhook y `provider_payment_id` único.
- No se guardan datos de tarjeta. Los datos personales se limitan a referencias (`customer_ref`) y, si hace falta,
  el email del pagador que devuelve Mercado Pago.
- Rate limit por consumidor y por IP; auditoría append-only de cada cambio de estado y de cada reembolso
  (quién, cuándo, desde dónde).
- Los reembolsos requieren un usuario interno con rol `payments_admin` y MFA.

## 8. Cuentas y dinero

- **Ventas propias de SOFIA** (planes ERP, WEB, GATEWAY): una cuenta de Mercado Pago de SOFIA, que es la que hoy
  usan las cuatro integraciones. Una sola cuenta simplifica la conciliación. Separar por producto es posible porque
  `PaymentAccount` lo admite, pero no es necesario en el MVP.
- **Mercado Wanka (dinero de terceros):** queda **fuera del MVP de PAYMENTS**. Antes de migrarlo hay que validar con
  Mercado Pago y con un asesor legal o contable el modelo correcto: cobro en nombre del vendedor con comisión de
  aplicación (OAuth del vendedor) o cobro centralizado con liquidación. Cada uno tiene obligaciones distintas.
  **No implementar pagos divididos sin esa validación.**
- **Suscripciones automáticas:** **desactivadas en el MVP.** Se cobra cada periodo como un pago único con
  recordatorio. Las suscripciones de Mercado Pago (`preapproval`) se evalúan cuando se confirme el modelo comercial
  y su disponibilidad en Perú.

## 9. Migración de las integraciones existentes (sin cortes)

1. Desplegar PAYMENTS en `pay-01` sin consumidores todavía, y probarlo con el sandbox y con un pago real de S/ 1.00
   reembolsado. Las cuatro integraciones actuales siguen igual, porque cada preferencia trae su propio
   `notification_url` y pueden convivir.
2. Migrar el **checkout SaaS del ERP** (integración 2, la más débil y el primer consumidor): el sitio `sofiaerp.com`
   crea la orden en PAYMENTS y el aprovisionamiento pasa a dispararse por el evento `payment.approved`.
   **Implementado** (addons `sofia_payments_client` y `sofia_website_theme`): orden local `sofia.payment.order`,
   eventos firmados en `/api/payments/events` (idempotentes, con importe y moneda verificados), respaldo por consulta,
   aprovisionamiento una sola vez con reintentos por cron y contraseña temporal mostrada una vez al navegador que
   compró. Se activa con `SOFIA_PAYMENTS_URL`, `SOFIA_PAYMENTS_API_KEY` y `SOFIA_PAYMENTS_EVENTS_SECRET`; sin ellas
   el checkout sigue con el flujo anterior. Pendiente de activar en producción (`docs/operations/pay-01-runbook.md`).
3. Migrar el **billing del gateway** (integración 4) como consumidor.
4. Mercado Wanka (3) y el addon de Odoo (1) **se mantienen aislados** hasta resolver el punto 8.

Cada paso tiene su propia vuelta atrás: restaurar el `notification_url` y la ruta anteriores.

### Estado final: el token de Mercado Pago sale del VPS de Odoo

Hoy el token está en el VPS de producción de Odoo, en tres lugares:
- en el entorno de `odoo-runtime` y `sunat-gateway-api` (`MP_ACCESS_TOKEN`, `MP_WEBHOOK_SECRET`);
- en la base de Odoo (`payment.provider`);
- posiblemente en `ir.config_parameter`.

La meta es que **solo `pay-01` tenga credenciales de Mercado Pago**:

| Paso | Qué sale del VPS de Odoo |
|---|---|
| 0. Crear en Mercado Pago una **aplicación nueva** para SOFIA PAYMENTS, con sus propias credenciales y secreto de webhook (**[VERIFICAR]** en el panel de desarrolladores que la misma cuenta admita varias aplicaciones) | Nada todavía; las credenciales viejas y las nuevas conviven |
| 1–2. Migrar el checkout SaaS del ERP | El código MP de `sofia_website_theme` |
| 3. Migrar el billing del gateway | `MP_ACCESS_TOKEN` y `MP_WEBHOOK_SECRET` de `sunat-gateway-api` |
| 4. Migrar Mercado Wanka (tras resolver el punto 8) | El código MP de `wango_store` |
| 5. Reemplazar el addon `payment_mercadopago` por un addon delgado `payment_sofia_payments`: un proveedor de pago de Odoo que crea la orden en PAYMENTS y recibe su evento firmado | El token en `payment.provider` y el entorno de `odoo-runtime` |
| 6. **Revocar las credenciales viejas** en el panel de Mercado Pago | Ninguna credencial de Mercado Pago queda en el VPS de Odoo |

Hasta el paso 6, el VPS de Odoo sigue cobrando con sus integraciones actuales: **nada se apaga antes de tener el
reemplazo probado.**
