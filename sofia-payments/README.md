# SOFIA PAYMENTS

Servicio central de pagos del ecosistema SOFIA (ADR-018). Confirma el resultado financiero; el producto consumidor
decide qué activar. Contrato: [`docs/api/sofia-payments.openapi.yaml`](../docs/api/sofia-payments.openapi.yaml).

## Cómo funciona

1. El producto crea una orden (`POST /v1/payment-orders`, con `Idempotency-Key`) y recibe el `checkout_url` de
   Mercado Pago (Checkout Pro).
2. Mercado Pago notifica a `/webhooks/mercadopago`. El servicio valida `x-signature` con una ventana de tiempo, guarda
   el evento (único por `x-request-id`) y responde 200. **No cambia estados ahí.**
3. La outbox (ADR-019) consulta `GET /v1/payments/{id}`, comprueba importe, moneda, referencia y cuenta receptora,
   registra la transacción y aplica la transición de estado.
4. El producto recibe un evento firmado (`payment.approved`, …) con reintentos. También puede consultar
   `GET /v1/payment-orders/{id}`.
5. Respaldo ante webhooks perdidos: cada orden pendiente se consulta a Mercado Pago por `external_reference`, y vence
   al llegar a `expires_at`.

## Desarrollo y pruebas

```bash
python -m venv .venv && . .venv/bin/activate
pip install ../shared/python -r requirements-dev.txt
pytest -v
```

Las pruebas usan SQLite en memoria y un Mercado Pago simulado. El CI además aplica la migración contra PostgreSQL 17.

## Despliegue en el VPS exclusivo pay-01 (Debian 13, sin Docker)

Todo en `infrastructure/pay-node/` (pasos completos en `docs/operations/pay-01-runbook.md`):

```bash
ADMIN_IP=<tu IP> bash infrastructure/pay-node/bootstrap.sh       # base, PostgreSQL, firewall, unidades
# pegar las credenciales de Mercado Pago en /etc/sofia/payments.env (en el servidor)
bash infrastructure/pay-node/deploy.sh                           # release por commit, migraciones, /health
bash infrastructure/pay-node/pay-cli.sh bootstrap-provider --environment prod --credentials-ref MP_PROD --label "Cuenta SOFIA"
bash infrastructure/pay-node/add-consumer.sh --code erp --webhook-url https://sofiaerp.com/api/payments/events \
     --return-host sofiaerp.com --ip <IP del servidor del consumidor>
```

En producción el servicio **no arranca** si faltan las credenciales o los secretos de los consumidores, o si son
demasiado cortos. La API `/v1/` solo acepta las IP de los consumidores dados de alta; el webhook de Mercado Pago queda
abierto y lo protege su firma.

## Sandbox con Mercado Pago (credenciales de prueba)

`sandbox/README.md`: el servicio real contra Mercado Pago en tu PC, sin servidores.
