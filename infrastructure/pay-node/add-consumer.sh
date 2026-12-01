#!/bin/bash
# =============================================================================
# pay-01: da de alta un producto consumidor de SOFIA PAYMENTS. Idempotente por código.
#
#   bash infrastructure/pay-node/add-consumer.sh --code erp \
#        --webhook-url https://sofiaerp.com/api/payments/events --return-host sofiaerp.com \
#        --ip 203.0.113.20 [--ip 2001:db8::20] [--scope refunds:write]
#
# - Genera el secreto de sus eventos (<CÓDIGO>_EVENTS_SECRET en payments.env) y lo deja también en
#   /root/consumers/<código>.events-secret para copiarlo (scp) al servidor del consumidor.
# - Crea el consumidor con su clave de API, que se guarda en /root/consumers/<código>.api-key (0600).
# - Añade sus IP a la lista de nginx que puede usar la API /v1/.
# Nada de esto se muestra en pantalla ni pasa por el chat. Copiados los dos archivos, borrarlos con shred -u.
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
[ "$(id -u)" = 0 ] || die "Ejecutar como root"
code="" webhook="" host="" ips=() scopes=()
while [ $# -gt 0 ]; do
  case "$1" in
    --code) code="$2"; shift 2 ;;
    --webhook-url) webhook="$2"; shift 2 ;;
    --return-host) host="$2"; shift 2 ;;
    --ip) ips+=("$2"); shift 2 ;;
    --scope) scopes+=(--scope "$2"); shift 2 ;;
    *) die "Opción desconocida: $1" ;;
  esac
done
[[ "$code" =~ ^[a-z][a-z0-9]{1,19}$ ]] || die "--code: minúsculas y números, 2 a 20 caracteres"
[[ "$webhook" == https://* ]] || die "--webhook-url debe usar https"
[ -n "$host" ] || die "Falta --return-host"
[ ${#ips[@]} -gt 0 ] || die "Indica al menos una --ip del servidor consumidor"
for ip in "${ips[@]}"; do [[ "$ip" =~ ^[0-9a-fA-F:.]+(/[0-9]{1,3})?$ ]] || die "IP inválida: $ip"; done

ref="$(echo "$code" | tr '[:lower:]' '[:upper:]')_EVENTS_SECRET"
if [ -z "$(get_env "$ENVFILE" "$ref")" ]; then
  set_env "$ENVFILE" "$ref" "$(random_secret)"
  chown "$SERVICE_USER:$SERVICE_USER" "$ENVFILE" && chmod 0600 "$ENVFILE"
fi
( umask 077; get_env "$ENVFILE" "$ref" > "/root/consumers/$code.events-secret" )

if [ ! -s "/root/consumers/$code.api-key" ]; then
  key=$(payments_cli create-consumer --code "$code" --webhook-url "$webhook" --secret-ref "$ref" \
          --return-host "$host" "${scopes[@]}" | sed -n 2p)
  [ -n "$key" ] || die "PAYMENTS no devolvió la clave del consumidor"
  ( umask 077; printf '%s\n' "$key" > "/root/consumers/$code.api-key" )
fi

for ip in "${ips[@]}"; do
  grep -qx "allow $ip;  # $code" "$NGINX_ALLOW" || printf 'allow %s;  # %s\n' "$ip" "$code" >> "$NGINX_ALLOW"
done
if [ "${NO_RESTART:-0}" != 1 ]; then
  nginx -t -q && systemctl reload nginx
  systemctl restart "$UNIT"          # para que el servicio lea el secreto nuevo
fi
log "Consumidor '$code' listo. Copiar al servidor del consumidor (y luego shred -u):"
log "  /root/consumers/$code.api-key  y  /root/consumers/$code.events-secret"
