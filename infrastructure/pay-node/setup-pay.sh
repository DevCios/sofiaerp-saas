#!/bin/bash
# =============================================================================
# pay-01: usuario del sistema, base PostgreSQL y /etc/sofia/payments.env. Idempotente: se puede repetir.
#
#   bash infrastructure/pay-node/setup-pay.sh
#
# La contraseña de la base se genera aquí y queda solo en payments.env y en el rol de PostgreSQL (solo 127.0.0.1).
# Un payments.env existente no se pisa: solo se completa lo que falte.
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
[ "$(id -u)" = 0 ] || die "Ejecutar como root"
psql_admin() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qAt "$@"; }

install -d -m 0755 "$SOFIA_ROOT" "$SOFIA_ROOT/venvs" "$SOFIA_ROOT/releases" /etc/nginx/sofia
install -d -m 0711 "$ETC"
install -d -m 0700 "$BACKUPS" /root/consumers
[ -f "$NGINX_ALLOW" ] || printf '# IP de los servidores consumidores autorizados (add-consumer.sh). Vacío = nadie.\n' > "$NGINX_ALLOW"

id -u "$SERVICE_USER" >/dev/null 2>&1 || \
  useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin "$SERVICE_USER"
if [ ! -f "$ENVFILE" ]; then
  install -m 0600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$HERE/payments.env.example" "$ENVFILE"
  log "Creado $ENVFILE desde el ejemplo"
fi
chown "$SERVICE_USER:$SERVICE_USER" "$ENVFILE" && chmod 0600 "$ENVFILE"

url=$(get_env "$ENVFILE" DATABASE_URL)
if [ -z "$url" ] || echo "$url" | grep -q ':CAMBIAR@'; then
  password=$(random_secret)
  set_env "$ENVFILE" DATABASE_URL "postgresql+asyncpg://${ROLE}:${password}@127.0.0.1:5432/${DB}"
else
  password=$(echo "$url" | sed -E 's#^[^:]+://[^:]+:([^@]+)@.*#\1#')
fi
[ "$(psql_admin -c "SELECT 1 FROM pg_roles WHERE rolname = '$ROLE'")" = 1 ] || psql_admin -c "CREATE ROLE $ROLE LOGIN" >/dev/null
# La contraseña entra por la entrada estándar de psql, nunca por la línea de comandos
printf "ALTER ROLE %s WITH LOGIN PASSWORD '%s';\n" "$ROLE" "$password" | psql_admin >/dev/null
[ "$(psql_admin -c "SELECT 1 FROM pg_database WHERE datname = '$DB'")" = 1 ] || \
  psql_admin -c "CREATE DATABASE $DB OWNER $ROLE ENCODING 'UTF8' TEMPLATE template0" >/dev/null
psql_admin -c "REVOKE ALL ON DATABASE $DB FROM PUBLIC" >/dev/null

log "Base $DB y rol $ROLE listos. Falta, EN EL SERVIDOR: MP_PROD_ACCESS_TOKEN, MP_PROD_WEBHOOK_SECRET y"
log "MP_COLLECTOR_ID en $ENVFILE; luego deploy.sh y add-consumer.sh por cada producto."
