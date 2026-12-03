#!/bin/bash
# Datos y utilidades comunes de los scripts de pay-01 (ADR-018). Se incluye con: . "$(dirname "$0")/lib.sh"
SOFIA_ROOT="${SOFIA_ROOT:-/opt/sofia}"
REPO="${REPO:-$SOFIA_ROOT/repo}"
ETC="${SOFIA_ETC:-/etc/sofia}"
ENVFILE="$ETC/pay.env"
BACKUPS="${SOFIA_PAY_BACKUPS:-/var/lib/sofia/backups/sofia-pay}"
SERVICE_USER=sofiapay
DB=sofia_pay
ROLE=pay_app
UNIT=sofia-pay
PORT=8101
TARGET="$SOFIA_ROOT/sofia-pay"          # enlace a la release activa
VENV_LINK="$SOFIA_ROOT/venvs/sofia-pay"
NGINX_ALLOW="/etc/nginx/sofia/pay-api-allow.conf"

random_secret() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }    # 48 hex (192 bits)

# set_env <archivo> <CLAVE> <valor>: reemplaza o añade CLAVE=valor sin mostrar el valor
set_env() {
  local file="$1" key="$2" value="$3"
  if grep -q "^${key}=" "$file"; then
    ( umask 077; awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; next } { print }' "$file" > "$file.tmp" )
    cat "$file.tmp" > "$file" && rm -f "$file.tmp"
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

get_env() { grep -m1 "^$2=" "$1" 2>/dev/null | cut -d= -f2-; }

# as_pay <carpeta> <comando…>: como el usuario del servicio, con pay.env cargado igual que EnvironmentFile=
as_pay() {
  local dir="$1"; shift
  runuser -u "$SERVICE_USER" -- python3 -c '
import os, sys
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
for line in open(sys.argv[1], encoding="utf-8").read().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip("\"").strip("\x27")
os.chdir(sys.argv[2])
os.execvpe(sys.argv[3], sys.argv[3:], env)' "$ENVFILE" "$dir" "$@"
}

# CLI de la release activa: pay_cli <args…>
pay_cli() { as_pay "$TARGET" "$VENV_LINK/bin/python" -m app.cli "$@"; }

log() { printf '>> %s\n' "$*"; }
die() { printf '!! %s\n' "$*" >&2; exit 1; }
