#!/bin/bash
# =============================================================================
# Despliega SOFIA PAYMENTS en pay-01 desde /opt/sofia/repo, en una release versionada por commit.
#
#   bash infrastructure/pay-node/deploy.sh [ref de git]      # por defecto origin/main
#   bash infrastructure/pay-node/deploy.sh --rollback        # vuelve a la release anterior
#
# 1. Copia sofia-payments y shared/python a /opt/sofia/releases/payments/<commit> (de root, solo lectura).
# 2. venv propio con las dependencias fijadas.
# 3. Migraciones como el usuario del servicio (solo hacia adelante; la 0001 está congelada).
# 4. Cambia el enlace /opt/sofia/sofia-payments, reinicia y comprueba /health; si falla, vuelve sola a la anterior.
# NO_RESTART=1 omite el reinicio (validación sin systemd).
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
[ "$(id -u)" = 0 ] || die "Ejecutar como root"
releases="$SOFIA_ROOT/releases/payments"
src=sofia-payments

restart_and_check() {
  [ "${NO_RESTART:-0}" = 1 ] && return 0
  systemctl daemon-reload
  systemctl restart "$UNIT"
  for _ in $(seq 1 30); do
    curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

if [ "${1:-}" = "--rollback" ]; then
  current_release="$(readlink -f "$TARGET")"; current_release="${current_release%/$src}"
  previous=$(ls -1dt "$releases"/*/ 2>/dev/null | sed 's#/$##' | grep -vx "$current_release" | head -1)
  [ -n "$previous" ] || die "No hay release anterior"
  ln -sfn "$previous/$src" "$TARGET"
  ln -sfn "$SOFIA_ROOT/venvs/payments-$(basename "$previous")" "$VENV_LINK"
  restart_and_check || die "La release anterior tampoco responde: revisar journalctl -u $UNIT"
  log "PAYMENTS volvió a $(basename "$previous"). Las migraciones NO se revierten (solo hacia adelante)."
  exit 0
fi

ref="${1:-origin/main}"
git -C "$REPO" fetch --quiet origin
commit=$(git -C "$REPO" rev-parse --short=12 "$ref^{commit}")
release="$releases/$commit"
if [ ! -d "$release" ]; then
  log "Preparando PAYMENTS en $commit"
  install -d -m 0755 "$release"
  git -C "$REPO" archive "$commit" "$src" shared/python | tar -x -C "$release"
  chown -R root:root "$release" && chmod -R go-w "$release"
fi
venv="$SOFIA_ROOT/venvs/payments-$commit"
if [ ! -x "$venv/bin/uvicorn" ]; then
  python3 -m venv "$venv"
  "$venv/bin/pip" install --quiet --disable-pip-version-check -r "$release/$src/requirements.txt" "$release/shared/python"
fi

log "Migraciones (como $SERVICE_USER)"
as_payments "$release/$src" "$venv/bin/alembic" upgrade head

previous_target=$(readlink -f "$TARGET" 2>/dev/null || true)
previous_venv=$(readlink -f "$VENV_LINK" 2>/dev/null || true)
ln -sfn "$release/$src" "$TARGET"
ln -sfn "$venv" "$VENV_LINK"
if restart_and_check; then
  log "PAYMENTS en $commit y respondiendo en 127.0.0.1:$PORT"
  # Se conservan las 5 releases más recientes (con sus venvs) para poder volver atrás
  ls -1dt "$releases"/*/ | tail -n +6 | while read -r old; do
    rm -rf "$old" "$SOFIA_ROOT/venvs/payments-$(basename "$old")"
  done
else
  [ -n "$previous_target" ] && ln -sfn "$previous_target" "$TARGET" && ln -sfn "$previous_venv" "$VENV_LINK" \
    && restart_and_check || true
  die "PAYMENTS no respondió en /health: se volvió a la release anterior. Revisar journalctl -u $UNIT"
fi
