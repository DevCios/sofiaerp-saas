# Flujo de pago (cualquier producto consumidor)

El **pedido** (lo que el cliente compra) es del producto consumidor; el **pago** es de SOFIA PAYMENTS. Son dos máquinas
de estado distintas, con dueños distintos, y nunca se mezclan. Consumidores previstos: el checkout de planes ERP de
`sofiaerp.com`, el billing del gateway SUNAT, el addon de pagos de Odoo y, tras validar su modelo, Mercado Wanka.

## Secuencia

```mermaid
sequenceDiagram
  autonumber
  actor C as Cliente
  participant P as Producto consumidor
  participant PAY as SOFIA PAYMENTS (pay-01)
  participant MP as Mercado Pago
  C->>P: Elige qué comprar
  P->>P: Pedido pending_payment
  P->>PAY: POST /v1/payment-orders (clave del consumidor + Idempotency-Key)
  PAY->>MP: Crear preferencia (Checkout Pro)
  PAY-->>P: checkout_url
  P-->>C: Redirige a Mercado Pago
  C->>MP: Paga
  MP-->>C: Vuelve a pagos.sofiaerp.com/retorno → producto (solo informa)
  MP->>PAY: Webhook (x-signature)
  PAY->>PAY: Registra el webhook y responde 200
  PAY->>MP: GET /v1/payments/{id} (verificación real: importe, moneda, referencia, cuenta)
  PAY->>PAY: Transacción approved · orden de pago approved
  PAY->>P: Evento firmado payment.approved (outbox, ADR-019)
  P->>P: Pedido pagado · activa lo comprado
```

- Si el cliente vuelve antes de que llegue el webhook, el producto muestra "Verificando tu pago…" y consulta
  `GET /v1/payment-orders/{id}`. **Nunca se activa nada a partir de los parámetros de la URL de retorno.**
- Si un webhook se pierde, PAYMENTS consulta a Mercado Pago por la referencia de las órdenes pendientes (consulta de
  respaldo) y emite el evento igual.

## Estados del pago (dueño: SOFIA PAYMENTS)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> pending
  pending --> approved
  pending --> rejected
  pending --> cancelled
  approved --> refunded
  approved --> disputed
  disputed --> approved
  disputed --> refunded
```

Un pago `rejected` no cancela el pedido: el cliente puede reintentar y se crea un nuevo intento sobre la misma orden,
sin duplicar el cobro.

## Registro contable

Cada producto decide cómo registra su venta en Odoo al recibir `payment.approved`. **Ni el pago ni la activación
esperan a Odoo.**
