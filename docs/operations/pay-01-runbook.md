# pay-01: runbook del VPS exclusivo de pagos (SOFIA PAY)

- **Estado:** preparado y validado en Debian 13 (`infrastructure/pay-node/tests/validate.sh`, también en el CI).
  **Nada se ha ejecutado en servidores reales.**
- **Decisión:** ADR-018 (servicio central en VPS exclusivo) y ADR-019 (outbox). Diseño: `docs/architecture/sofia-pay.md`.
- 🔒 = cambia producción o cuesta dinero: necesita **aprobación expresa** y tiene su vuelta atrás al lado.
- **Secretos:** nunca por chat ni correo. Se pegan en el servidor (`/etc/sofia/*.env`, `chmod 600`) o en el gestor de
  contraseñas. Los que genera la plataforma (contraseña de la base, claves y secretos de consumidores) los crean los
  scripts sin mostrarlos.

## 0. Antes de empezar

1. **Sandbox de Mercado Pago** con credenciales de prueba (`sofia-pay/sandbox/README.md`): un pago, una
   consulta y un reembolso. Es el último paso antes de cobrar de verdad.
2. 🔒 En el panel de Mercado Pago, crear una **aplicación nueva** exclusiva para SOFIA PAY, con sus credenciales
   y su secreto de webhook. Confirmar que la cuenta admite varias aplicaciones (las integraciones actuales siguen
   funcionando con las suyas hasta migrarlas).
3. **Clave de backups** en tu PC (nunca en un servidor): `age-keygen -o sofia-pagos-backups.key`. Guardar la privada
   en el gestor de contraseñas y en una copia fuera de línea; la pública (`age1…`) va en `AGE_RECIPIENT`.
4. Destino de alertas (ntfy, Slack, Discord…) para `ALERT_WEBHOOK_URL`.

## 1. 🔒 Crear el servidor

Linode 1 GB (Nanode), **Debian 13 o Ubuntu 24.04** (ambos validados), solo tu clave SSH. Anotar IPv4/IPv6.
**Vuelta atrás:** borrar el Linode.

> **Cómo ejecutar este runbook:** un comando a la vez, revisando su salida antes del siguiente. Todo lo que va entre
> `<` y `>` es un ejemplo que hay que reemplazar por el valor real (sin los signos). No pegar bloques enteros.

## 2. Instalar la base

```bash
apt-get update && apt-get install -y git
git clone https://github.com/DevCios/sofiaerp-saas.git /opt/sofia/repo
ADMIN_IP=<tu IP pública> bash /opt/sofia/repo/infrastructure/pay-node/bootstrap.sh
```

Deja PostgreSQL 17 solo en localhost, firewall (SSH solo desde tu IP; 80/443 abiertos), fail2ban, SSH solo con clave,
actualizaciones de seguridad, usuario/base/`pay.env` (contraseña generada) y las unidades del servicio, los
backups y el monitoreo. **Comprobar:** `ss -tlnp` no muestra PostgreSQL ni el puerto 8101 fuera de `127.0.0.1`.

## 3. 🔒 DNS y certificado

`pay.sofiaerp.com` A/AAAA → pay-01 (nombre nuevo: sin impacto en lo actual). Luego:

```bash
# El bootstrap dejó 00-acme.conf: el puerto 80 solo responde el desafío de Let's Encrypt
certbot certonly --webroot -w /var/www/certbot -d pay.sofiaerp.com -m <correo> --agree-tos -n
install -m 0644 /opt/sofia/repo/infrastructure/pay-node/nginx-pay.sofiaerp.com.conf /etc/nginx/sites-enabled/
rm /etc/nginx/sites-enabled/00-acme.conf             # el sitio de pagos ya atiende el desafío para renovar
nginx -t && systemctl reload nginx
```

**Vuelta atrás:** borrar el registro DNS.

## 4. Credenciales y despliegue

En el servidor, editar `/etc/sofia/pay.env`: `MP_PROD_ACCESS_TOKEN`, `MP_PROD_WEBHOOK_SECRET`, `MP_COLLECTOR_ID`
de la aplicación nueva. Luego:

```bash
cd /opt/sofia/repo/infrastructure/pay-node
bash deploy.sh                                       # release por commit; /health; vuelta atrás automática
bash pay-cli.sh bootstrap-provider --environment prod --credentials-ref MP_PROD --label "Cuenta SOFIA"
```

- `/etc/sofia/backup.env`: `RCLONE_REMOTE=gdrive:sofia-pagos` y `AGE_RECIPIENT=age1…`. Probar:
  `systemctl start sofia-pay-backup && bash restore-test-pay.sh` y ver el `.tar.age` en el remoto.
- `/etc/sofia/check.env`: `ALERT_WEBHOOK_URL`.
- En el panel de Mercado Pago (aplicación nueva): webhook `https://pay.sofiaerp.com/webhooks/mercadopago`.

**Vuelta atrás de una versión:** `bash deploy.sh --rollback` (las migraciones no se revierten: solo hacia adelante).

## 5. 🔒 Prueba con dinero real

Con un consumidor de prueba (`add-consumer.sh --code prueba … --ip <tu IP>`), crear una orden de S/ 1.00, pagarla con
tu tarjeta y comprobar: webhook real con `x-signature` aceptado, orden `approved`, evento firmado recibido. Después
**reembolsarla** (`POST /v1/payment-orders/{id}/refunds`, el consumidor de prueba con `--scope refunds:write`) y dar
de baja ese consumidor.

## 6. Conectar cada producto (uno por vez, sin cortes)

Orden (ADR-018): checkout de planes ERP de `sofiaerp.com` → billing del gateway SUNAT → addon de pagos de Odoo →
Mercado Wanka (tras validar su modelo de fondos de terceros).

```bash
bash add-consumer.sh --code erp --webhook-url https://sofiaerp.com/api/payments/events \
     --return-host sofiaerp.com --ip <IPv4 del VPS de Odoo> [--ip <IPv6>]
# copiar al servidor del consumidor y luego borrar con shred -u:
#   /root/consumers/erp.api-key        → su clave para llamar a la API
#   /root/consumers/erp.events-secret  → su secreto para verificar los eventos firmados
```

Cada migración: el producto crea sus órdenes en SOFIA PAY y activa por el evento `payment.approved`; la integración
vieja convive hasta probar la nueva. **Vuelta atrás:** volver a la integración anterior (su `notification_url` sigue
siendo válido). Al terminar las cuatro, 🔒 **revocar las credenciales viejas** en Mercado Pago: ninguna queda en el
VPS de Odoo.

### Primer consumidor: checkout de sofiaerp.com (ya implementado)

Addons `sofia_pay_client` (cliente, eventos firmados, reintentos) y `sofia_website_theme` (checkout). Probado de
punta a punta con Odoo 20 real (`tests/pay-consumer-e2e/run.sh`, también en el CI).

1. 🔒 Actualizar los dos addons en el Odoo de producción con `safe_update.sh` (`sofia_pay_client` se instala
   como dependencia). Sin las variables del paso 2 no cambia nada: el checkout sigue con su flujo anterior.
2. En `pay-01`: `add-consumer.sh --code erp --webhook-url https://sofiaerp.com/api/payments/events
   --return-host sofiaerp.com --ip <IP del VPS de Odoo>`.
3. 🔒 En el `.env` del stack de Odoo (en el servidor): `SOFIA_PAY_URL=https://pay.sofiaerp.com`,
   `SOFIA_PAY_API_KEY` (de `/root/consumers/erp.api-key`) y `SOFIA_PAY_EVENTS_SECRET`
   (de `/root/consumers/erp.events-secret`); recrear `odoo-runtime` y borrar los archivos de `pay-01` con `shred -u`.
4. Comprar el plan más barato con tu tarjeta, ver el ERP creado una vez y reembolsar desde SOFIA PAY.

**Vuelta atrás:** vaciar las tres variables y recrear `odoo-runtime`: vuelve el flujo anterior. Las órdenes ya
cobradas por SOFIA PAY siguen registradas en Odoo (`sofia.payment.order`).

## Operación

| Cuándo | Qué |
|---|---|
| Siempre | Alertas del monitoreo (servicio, base, backups, prueba de restauración, disco, memoria, certificado) |
| Cada semana | Actualizaciones de seguridad aplicadas; revisar `journalctl -u sofia-pay` por anomalías de importe |
| Cada mes | Confirmar la prueba de restauración automática; conciliar con el reporte de Mercado Pago |
| Si se filtra una clave | Rotar en el panel de Mercado Pago o volver a dar de alta al consumidor; pegar en el servidor; `systemctl restart sofia-pay` |

### Restaurar pay-01 (desastre)

1. Servidor nuevo con los pasos 1–2.
2. En tu PC: `rclone copy gdrive:sofia-pagos/sofia-pay/<último>.tar.age .` y
   `age -d -i sofia-pagos-backups.key <archivo> | tar -x` → `sofia_pay.dump`, `etc-sofia.tar.gz`, `SHA256SUMS`.
3. Copiarlos a `/var/lib/sofia/backups/sofia-pay/<sello>/` en el servidor y `sha256sum -c SHA256SUMS`.
4. `tar -C /etc/sofia -xzf etc-sofia.tar.gz` (recupera `pay.env` con credenciales y secretos).
5. `bash setup-pay.sh` (vuelve a poner la contraseña del rol) y
   `runuser -u postgres -- pg_restore --clean --if-exists --no-owner -d sofia_pay < sofia_pay.dump`.
6. `bash deploy.sh` y apuntar el DNS de `pay.sofiaerp.com` a la IP nueva.
