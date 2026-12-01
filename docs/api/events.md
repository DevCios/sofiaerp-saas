# Catálogo de eventos entre servicios

Todos los eventos viajan como `POST` HTTPS desde la outbox del emisor hasta el endpoint del receptor, con el esquema
de firma de ADR-016:

```
X-Sofia-Event-Id:  evt_…                      (idempotencia en el receptor)
X-Sofia-Timestamp: <unix>                     (ventana de 5 minutos)
X-Sofia-Signature: sha256=<HMAC-SHA256(secreto_del_receptor, timestamp + "." + cuerpo)>
```

- **Al menos una vez:** el emisor reintenta con espera exponencial (1 min, 5 min, 30 min, 2 h, 6 h y luego cada 12 h
  durante 3 días) hasta recibir un 2xx. El receptor **debe** ser idempotente por `event_id`.
- **El orden no está garantizado:** el receptor compara `occurred_at` o vuelve a consultar el recurso
  (`GET /v1/payment-orders/{id}`) antes de aplicar un cambio de estado.
- El cuerpo lleva solo identificadores y los datos mínimos necesarios, nunca secretos.

Sobre común:

```json
{ "event_id": "evt_…", "type": "payment.approved", "occurred_at": "2026-12-01T15:04:05Z",
  "source": "sofia-payments", "correlation_id": "c-…", "data": { … } }
```

## SOFIA PAYMENTS → producto consumidor

Endpoint del receptor: lo define cada `consumer_app` al crearla (`create-consumer --webhook-url`).

| Tipo | Cuándo | `data` |
|---|---|---|
| `payment.approved` | La transacción quedó aprobada tras verificarla contra la API | `payment_order_id`, `consumer_order_ref`, `amount`, `currency`, `provider_payment_id`, `approved_at` |
| `payment.rejected` | Intento rechazado (la orden sigue pendiente y se puede reintentar) | `payment_order_id`, `consumer_order_ref`, `status_detail` |
| `payment.cancelled` | Orden cancelada o vencida | `payment_order_id`, `consumer_order_ref` |
| `payment.refunded` | Reembolso total aprobado | `payment_order_id`, `consumer_order_ref`, `amount_refunded` |
| `payment.partially_refunded` | Reembolso parcial aprobado | ídem |
| `payment.disputed` | Contracargo o mediación | `payment_order_id`, `consumer_order_ref` |

