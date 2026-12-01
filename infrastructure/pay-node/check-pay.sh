#!/bin/bash
# =============================================================================
# Monitoreo ligero de pay-01 (sin Prometheus: un solo servicio, poca RAM y la menor superficie posible).
# Lo ejecuta sofia-pay-check.timer cada 5 minutos. Configuración en /etc/sofia/check.env:
#
#   ALERT_WEBHOOK_URL=https://…        destino de las alertas: recibe POST JSON {"text": "…"} (ntfy, Slack, Discord
#                                      con /slack, Telegram vía puente, etc.). Vacío = solo registro en el journal.
#   DISK_MAX_PCT=85  MEM_MIN_AVAIL_PCT=10  SWAP_MAX_PCT=50  CERT_MIN_DAYS=14  BACKUP_MAX_HOURS=26
#
# Avisa una vez por problema, recuerda cada 6 h si sigue y avisa cuando se resuelve. Sale con 1 si hay problemas.
# =============================================================================
set -uo pipefail
CONF="${SOFIA_CHECK_CONF:-/etc/sofia/check.env}"
[ -f "$CONF" ] && . "$CONF"
STATE="${SOFIA_CHECK_STATE:-/var/lib/sofia/check}"
DISK_MAX_PCT="${DISK_MAX_PCT:-85}" MEM_MIN_AVAIL_PCT="${MEM_MIN_AVAIL_PCT:-10}" SWAP_MAX_PCT="${SWAP_MAX_PCT:-50}"
CERT_MIN_DAYS="${CERT_MIN_DAYS:-14}" BACKUP_MAX_HOURS="${BACKUP_MAX_HOURS:-26}" REMIND_SECONDS="${REMIND_SECONDS:-21600}"
HOST="$(hostname)"
install -d -m 0700 "$STATE"
problems=()

problem() { problems+=("$1"); }

check_url() {    # check_url <nombre> <url>
  curl -fsS --max-time 10 -o /dev/null "$2" 2>/dev/null || problem "$1 no responde ($2)"
}

check_unit() {
  [ -d /run/systemd/system ] || return 0          # sin systemd en marcha (contenedor de prueba) no se evalúa
  systemctl is-active --quiet "$1" || problem "servicio $1 detenido"
}

check_cert() {   # check_cert <archivo fullchain.pem>
  [ -f "$1" ] || { problem "falta el certificado $1"; return; }
  openssl x509 -checkend $((CERT_MIN_DAYS * 86400)) -noout -in "$1" >/dev/null \
    || problem "el certificado $(basename "$(dirname "$1")") vence en menos de $CERT_MIN_DAYS días"
}

check_fresh() {  # check_fresh <archivo con marca de tiempo> <horas máximas> <descripción>
  if [ ! -f "$1" ]; then problem "$3: nunca se ejecutó"; return; fi
  age=$(( ($(date +%s) - $(stat -c %Y "$1")) / 3600 ))
  [ "$age" -le "$2" ] || problem "$3: último hace $age h"
}

# --- comunes a los dos nodos --------------------------------------------------------------------------------------
for mount in / ${EXTRA_MOUNTS:-}; do
  pct=$(df -P "$mount" | awk 'NR == 2 { gsub("%", "", $5); print $5 }')
  [ "${pct:-0}" -lt "$DISK_MAX_PCT" ] || problem "disco $mount al $pct %"
done
read -r total avail swap_total swap_free < <(awk '/^MemTotal/ {t=$2} /^MemAvailable/ {a=$2} /^SwapTotal/ {st=$2}
  /^SwapFree/ {sf=$2} END {print t, a, st, sf}' /proc/meminfo)
[ $((avail * 100 / total)) -ge "$MEM_MIN_AVAIL_PCT" ] || problem "memoria disponible $((avail * 100 / total)) %"
if [ "$swap_total" -gt 0 ]; then
  used=$(( (swap_total - swap_free) * 100 / swap_total ))
  [ "$used" -le "$SWAP_MAX_PCT" ] || problem "swap usada al $used % (falta RAM de forma sostenida)"
fi
if [ -d /run/systemd/system ]; then
  failed=$(systemctl list-units --state=failed --no-legend --plain 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
  [ -z "$failed" ] || problem "unidades fallidas: $failed"
fi

# --- pay-01 ---------------------------------------------------------------------------------------------------
for unit in postgresql sofia-payments nginx nftables; do check_unit "$unit"; done
check_url "SOFIA PAYMENTS" "${PAYMENTS_HEALTH:-http://127.0.0.1:8101/health}"
pay_backups="${SOFIA_PAY_BACKUPS:-/var/lib/sofia/backups/payments}"
check_fresh "$pay_backups/last-backup" "$BACKUP_MAX_HOURS" "backup de pay-01"
check_fresh "$pay_backups/last-restore-test" $((35 * 24)) "prueba de restauración de pay-01"
for cert in ${CERTS:-/etc/letsencrypt/live/pagos.sofiaerp.com/fullchain.pem}; do check_cert "$cert"; done

# --- alertas sin repetir -----------------------------------------------------------------------------------------
send() {
  logger -t sofia-check "$1" 2>/dev/null || echo "$1"
  [ -n "${ALERT_WEBHOOK_URL:-}" ] || return 0
  body=$(python3 -c 'import json, sys; print(json.dumps({"text": sys.argv[1]}))' "$1")
  curl -fsS --max-time 15 -H "Content-Type: application/json" -d "$body" "$ALERT_WEBHOOK_URL" >/dev/null \
    || logger -t sofia-check "No se pudo enviar la alerta" 2>/dev/null || true
}

current=$(printf '%s\n' "${problems[@]:-}" | sed '/^$/d' | sort)
previous=$(cat "$STATE/problems" 2>/dev/null || true)
now=$(date +%s)
last_sent=$(cat "$STATE/last-sent" 2>/dev/null || echo 0)
if [ -n "$current" ]; then
  if [ "$current" != "$previous" ] || [ $((now - last_sent)) -ge "$REMIND_SECONDS" ]; then
    send "🔴 [$HOST] $(echo "$current" | wc -l) problema(s): $(echo "$current" | paste -sd ';' - | sed 's/;/; /g')"
    echo "$now" > "$STATE/last-sent"
  fi
  printf '%s\n' "$current" > "$STATE/problems"
  exit 1
fi
if [ -n "$previous" ]; then
  send "✅ [$HOST] resuelto: $(echo "$previous" | paste -sd ';' - | sed 's/;/; /g')"
fi
rm -f "$STATE/problems" "$STATE/last-sent"
exit 0
