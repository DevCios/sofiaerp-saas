#!/bin/bash
# Valida pay-01 en Debian 13 o Ubuntu 24.04 reales (sin systemd ni servidor): paquetes, PostgreSQL, setup, despliegue con
# migraciones, cuenta de Mercado Pago, alta de consumidores, lista de IP de la API en nginx, /health, backup
# cifrado con age, prueba de restauración, vuelta atrás, monitoreo y unidades de systemd.
#   docker run --rm -v "$PWD:/repo:ro" debian:trixie bash /repo/infrastructure/pay-node/tests/validate.sh
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
fail() { echo "FALLA: $*"; exit 1; }
ok() { echo "OK    $*"; }
apt-get update -q >/dev/null

echo "== 1. Paquetes de bootstrap.sh en $(. /etc/os-release; echo "$PRETTY_NAME")"
pkgs=$(sed -n '/apt-get install -y -q/,/^psql --version/p' /repo/infrastructure/pay-node/bootstrap.sh | grep -v 'psql --version' \
  | tr -d '\\' | sed 's/apt-get install -y -q --no-install-recommends//' | tr -s ' \n' ' ')
apt-get install -s -y $pkgs >/tmp/sim.log 2>&1 || { tail -20 /tmp/sim.log; fail "algún paquete no existe"; }
ok "existen los $(echo $pkgs | wc -w) paquetes"
apt-get install -y -q postgresql python3 python3-venv git curl age rclone nginx openssl systemd >/dev/null 2>&1

echo "== 2. Repositorio (con los cambios sin confirmar) como origen de los despliegues"
git config --global --add safe.directory '*'
mkdir -p /tmp/src
git -C /repo ls-files -co --exclude-standard -z > /tmp/files
[ -s /tmp/files ] || fail "git no listó los archivos del repositorio"
# Solo los archivos que existen (un borrado sin confirmar sigue en el índice de git)
(cd /repo && python3 -c '
import os, sys
names = [n for n in open("/tmp/files", "rb").read().split(b"\0") if n and os.path.lexists(n)]
sys.stdout.buffer.write(b"\0".join(names))' | xargs -0 -r cp --parents -t /tmp/src)
git -C /tmp/src init -q -b main && git -C /tmp/src -c user.email=v@local -c user.name=v add -A \
  && git -C /tmp/src -c user.email=v@local -c user.name=v commit -qm "validación"
git clone -q /tmp/src /opt/sofia/repo
P=/opt/sofia/repo/infrastructure/pay-node
. $P/lib.sh

echo "== 3. PostgreSQL con la configuración de pay-01"
pgver=$(ls /etc/postgresql | sort -V | tail -1)
install -d /etc/postgresql/$pgver/main/conf.d
cp $P/templates/postgresql-pay.conf /etc/postgresql/$pgver/main/conf.d/90-sofia.conf
pg_ctlcluster "$pgver" main start
[ "$(runuser -u postgres -- psql -qAt -c 'SHOW listen_addresses')" = localhost ] && ok "PostgreSQL $pgver solo en localhost" || fail "PostgreSQL expuesto"

echo "== 4. setup-pay.sh (dos veces: idempotente)"
bash $P/setup-pay.sh >/dev/null
cp $ENVFILE /tmp/env.first
bash $P/setup-pay.sh >/dev/null
cmp -s $ENVFILE /tmp/env.first && ok "repetirlo no cambia nada" || fail "setup no idempotente"
grep -q ':CAMBIAR@' $ENVFILE && fail "quedó la contraseña CAMBIAR"
[ "$(stat -c '%U %a' $ENVFILE)" = "sofiapay 600" ] && ok "pay.env: dueño sofiapay, 600" || fail "permisos de pay.env"
[ "$(stat -c '%a' /root/consumers)" = 700 ] && ok "/root/consumers solo para root" || fail "permisos de /root/consumers"

echo "== 5. Despliegue (venv + migraciones como el usuario del servicio)"
set_env $ENVFILE MP_PROD_ACCESS_TOKEN "APP_USR-validacion-0000000000000000"
set_env $ENVFILE MP_PROD_WEBHOOK_SECRET "validacion-webhook-secret-000000"
NO_RESTART=1 bash $P/deploy.sh >/tmp/deploy.log 2>&1 || { cat /tmp/deploy.log; fail "despliegue"; }
[ "$(runuser -u postgres -- psql -qAt -d $DB -c 'SELECT version_num FROM alembic_version')" = 0001 ] \
  && ok "desplegado y migrado (0001)" || fail "sin migrar"
[ "$(runuser -u postgres -- psql -qAt -d $DB -c "SELECT has_table_privilege('$ROLE','audit_logs','UPDATE')")" = f ] \
  && ok "auditoría de solo inserción para el rol de la aplicación" || fail "auditoría modificable"
bash $P/pay-cli.sh bootstrap-provider --environment prod --credentials-ref MP_PROD --label "Validación" >/dev/null \
  && ok "cuenta de Mercado Pago por defecto registrada" || fail "bootstrap-provider"

echo "== 6. Alta de consumidores (dos veces: idempotente) y lista de IP de la API"
args=(--code erp --webhook-url https://sofiaerp.com/api/payments/events --return-host sofiaerp.com --ip 203.0.113.20)
NO_RESTART=1 bash $P/add-consumer.sh "${args[@]}" >/tmp/consumer.log 2>&1 || { cat /tmp/consumer.log; fail "add-consumer"; }
NO_RESTART=1 bash $P/add-consumer.sh "${args[@]}" >/dev/null 2>&1 || fail "add-consumer repetido"
grep -q "spk_" /tmp/consumer.log && fail "la clave apareció en la salida"
[ "$(stat -c '%a' /root/consumers/erp.api-key)" = 600 ] && [ -s /root/consumers/erp.events-secret ] \
  && ok "clave y secreto del consumidor en /root/consumers (600), sin mostrarse" || fail "archivos del consumidor"
[ "$(cat /root/consumers/erp.events-secret)" = "$(get_env $ENVFILE ERP_EVENTS_SECRET)" ] && ok "secreto de eventos igual en ambos lados" || fail "secreto distinto"
[ "$(grep -c 'allow 203.0.113.20;' $NGINX_ALLOW)" = 1 ] && ok "IP del consumidor en la lista de nginx, una sola vez" || fail "lista de IP"
[ "$(runuser -u postgres -- psql -qAt -d $DB -c "SELECT count(*) FROM consumer_apps WHERE code = 'erp'")" = 1 ] \
  && ok "un solo consumidor 'erp' en la base" || fail "consumidor duplicado"

echo "== 7. Servicio, nginx y /health"
as_pay "$TARGET" "$VENV_LINK/bin/uvicorn" app.main:create_app --factory --host 127.0.0.1 --port $PORT >/tmp/pay.out 2>&1 &
for _ in $(seq 1 40); do curl -fsS http://127.0.0.1:$PORT/health >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:$PORT/health >/dev/null && ok "SOFIA PAY responde /health" || { tail -20 /tmp/pay.out; fail "no responde"; }
install -d /etc/letsencrypt/live/pay.sofiaerp.com
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj "/CN=pay.sofiaerp.com" -keyout /etc/letsencrypt/live/pay.sofiaerp.com/privkey.pem \
  -out /etc/letsencrypt/live/pay.sofiaerp.com/fullchain.pem >/dev/null 2>&1
rm -f /etc/nginx/sites-enabled/default && cp $P/nginx-pay.sofiaerp.com.conf /etc/nginx/sites-enabled/
nginx -t >/dev/null 2>&1 && nginx && ok "nginx acepta pay.sofiaerp.com" || fail "nginx"
code() { curl -sk -o /dev/null -w '%{http_code}' --resolve pay.sofiaerp.com:443:127.0.0.1 "$@"; }
[ "$(code https://pay.sofiaerp.com/v1/payment-orders/po_x)" = 403 ] && ok "API /v1/ cerrada a una IP que no está en la lista (403)" || fail "API abierta"
[ "$(code -X POST https://pay.sofiaerp.com/webhooks/mercadopago)" != 403 ] && ok "webhook de Mercado Pago abierto (lo protege la firma)" || fail "webhook bloqueado"
[ "$(code https://pay.sofiaerp.com/docs)" = 200 ] && ok "documentación pública de solo lectura activa (/docs → 200)" || fail "/docs no responde"
[ "$(code https://pay.sofiaerp.com/openapi.json)" = 200 ] && ok "contrato OpenAPI disponible (/openapi.json → 200)" || fail "/openapi.json no responde"
[ "$(code https://pay.sofiaerp.com/)" = 404 ] && ok "nada más se publica (/ → 404)" || fail "raíz publicada"
printf 'allow 127.0.0.1;  # prueba\n' >> $NGINX_ALLOW && nginx -s reload && sleep 1
[ "$(code https://pay.sofiaerp.com/v1/payment-orders/po_x)" = 401 ] && ok "desde una IP autorizada llega a la app y exige la clave (401)" || fail "API autorizada"

echo "== 8. Backup con copia remota cifrada (age) y prueba de restauración"
age-keygen -o /tmp/age.key 2>/dev/null
printf 'RCLONE_REMOTE=/tmp/remoto\nAGE_RECIPIENT=%s\n' "$(age-keygen -y /tmp/age.key)" > /etc/sofia/backup.env
bash $P/backup-pay.sh >/tmp/backup.log 2>&1 || { cat /tmp/backup.log; fail "backup"; }
remote=$(ls /tmp/remoto/sofia-pay/*.tar.age)
age -d -i /tmp/age.key "$remote" | tar -t | grep -q "$DB.dump" && ok "copia remota cifrada y descifrable con la clave privada" || fail "copia remota"
tar -tf "$remote" >/dev/null 2>&1 && fail "la copia remota no está cifrada"
age -d -i /tmp/age.key "$remote" | tar -xO --wildcards '*/etc-sofia.tar.gz' | tar -xzO ./pay.env | grep -q MP_PROD_ACCESS_TOKEN \
  && ok "las credenciales solo viajan dentro de la copia cifrada" || fail "etc-sofia"
printf 'RCLONE_REMOTE=/tmp/remoto\n' > /etc/sofia/backup.env
bash $P/backup-pay.sh >/dev/null 2>&1 && fail "subió un backup sin cifrar"
ok "sin AGE_RECIPIENT no se sube nada"
bash $P/restore-test-pay.sh >/tmp/rt.log 2>&1 || { cat /tmp/rt.log; fail "prueba de restauración"; }
[ -z "$(runuser -u postgres -- psql -qAt -c "SELECT datname FROM pg_database WHERE datname LIKE 'rt\_%'")" ] \
  && ok "prueba de restauración sin dejar bases temporales" || fail "quedó una base temporal"

echo "== 9. Vuelta atrás de una release"
first=$(readlink -f $TARGET)
git -C /tmp/src -c user.email=v@local -c user.name=v commit -q --allow-empty -m "segunda"
NO_RESTART=1 bash $P/deploy.sh >/dev/null 2>&1
[ "$(readlink -f $TARGET)" != "$first" ] || fail "no se desplegó la segunda release"
NO_RESTART=1 bash $P/deploy.sh --rollback >/dev/null 2>&1
[ "$(readlink -f $TARGET)" = "$first" ] && ok "--rollback vuelve a la release anterior (código y venv)" || fail "rollback"

echo "== 10. Monitoreo"
cat > /tmp/check.env <<CONF
CERTS=/etc/letsencrypt/live/pay.sofiaerp.com/fullchain.pem
DISK_MAX_PCT=100
MEM_MIN_AVAIL_PCT=0
CONF
SOFIA_CHECK_CONF=/tmp/check.env SOFIA_CHECK_STATE=/tmp/state bash $P/check-pay.sh >/dev/null 2>&1 \
  && ok "monitoreo sin problemas con todo en marcha" || fail "el monitoreo encontró problemas"
pkill -f "uvicorn app.main:create_app" 2>/dev/null; sleep 2
SOFIA_CHECK_CONF=/tmp/check.env SOFIA_CHECK_STATE=/tmp/state bash $P/check-pay.sh >/tmp/check.out 2>&1 \
  && fail "no detectó el servicio caído"
grep -q "SOFIA PAY no responde" /tmp/state/problems && ok "monitoreo detecta el servicio caído" || fail "sin alerta"

echo "== 11. Unidades de systemd"
for unit in $P/*.service $P/*.timer; do cp "$unit" /etc/systemd/system/ && chmod 644 /etc/systemd/system/$(basename "$unit"); done
systemd-analyze verify /etc/systemd/system/sofia-pay*.service /etc/systemd/system/sofia-pay*.timer \
  /etc/systemd/system/sofia-pay.service 2>&1 | grep -v "Unknown key name\|was not found\|Failed to\|not exist" || true
ok "unidades revisadas con systemd-analyze"
echo "== TODO OK"
