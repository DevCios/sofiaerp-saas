# Sandbox de SOFIA PAYMENTS con Mercado Pago (en tu PC)

Prueba el servicio real contra Mercado Pago **con credenciales de prueba**, sin servidores. Todo escucha solo en
`127.0.0.1`.

**Límite del sandbox local:** Mercado Pago no puede enviar webhooks a `localhost`. Por eso el pago se confirma con la
**consulta de respaldo**: 30 s después de crear la orden, el servicio pregunta a Mercado Pago por la referencia y verifica
el pago. La firma `x-signature` de los webhooks reales se prueba en `core-01`, con dirección pública.

## 1. Credenciales de prueba

1. En Mercado Pago Developers → **Tus integraciones** → crear una aplicación ("SOFIA PAYMENTS", pagos online,
   Checkout Pro).
2. En la aplicación → **Credenciales de prueba** → copiar el **Access Token de prueba**.
3. En la aplicación → **Cuentas de prueba**: crear un usuario **comprador** de prueba (país Perú) y guardar su usuario y
   contraseña. El pago se hace con ese comprador, nunca con tu cuenta real.

> Los nombres exactos del panel pueden variar; lo importante es usar **solo** credenciales y cuentas de prueba.

## 2. Configurar (sin pegar secretos en el chat)

```powershell
Copy-Item sofia-payments\sandbox\env.sandbox.example sofia-payments\sandbox\.env.sandbox
notepad sofia-payments\sandbox\.env.sandbox
```

Completa `MP_TEST_ACCESS_TOKEN` y un `ERP_EVENTS_SECRET` aleatorio. Git ignora `.env.sandbox`.

## 3. Levantar

```powershell
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox up -d
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox logs -f payments receiver
```

## 4. Probar

```powershell
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox exec payments /state/venv/bin/python sandbox/order.py create 1.00
```

1. Abre el `checkout_url` en una ventana **de incógnito**, inicia sesión con el **comprador de prueba** y paga con una
   tarjeta de prueba de Mercado Pago (titular `APRO` para aprobado, `OTHE` para rechazado; ver "Tarjetas de prueba" en
   la documentación de Perú).
2. En 30–90 s el log debe mostrar la verificación y el receptor: `[consumidor simulado] FIRMA OK payment.approved → …`.
3. Consulta y reembolso:

```powershell
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox exec payments /state/venv/bin/python sandbox/order.py get <po_…>
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox exec payments /state/venv/bin/python sandbox/order.py refund <po_…>
```

## 5. Apagar y borrar

```powershell
docker compose -f sofia-payments\sandbox\docker-compose.yml --env-file sofia-payments\sandbox\.env.sandbox down -v
```
