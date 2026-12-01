#!/bin/bash
# =============================================================================
# Prueba de restauración de pay-01 (sofia-pay-restore-test.timer, mensual; también a mano).
#
#   bash infrastructure/pay-node/restore-test-pay.sh [carpeta del backup]   # por defecto, el más reciente
#
# Verifica los SHA-256, restaura la base en una base TEMPORAL, comprueba alembic_version y las tablas, y la borra.
# Nunca toca la base en uso. Restauración real: docs/operations/pay-01-runbook.md § Restaurar pay-01.
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
dir="${1:-$BACKUPS/$(cat "$BACKUPS/last-backup" 2>/dev/null)}"
[ -f "$dir/SHA256SUMS" ] || die "No hay backup en $dir"
( cd "$dir" && sha256sum --quiet -c SHA256SUMS ) || die "SHA-256 no coincide en $dir"
psql_admin() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 -qAt "$@"; }

temp="rt_${DB}_$(head -c 4 /dev/urandom | od -An -tx1 | tr -d ' \n')"
psql_admin -c "CREATE DATABASE $temp" >/dev/null
status=0
# La carpeta de backups es de root (0700): el volcado entra por la entrada estándar
if runuser -u postgres -- pg_restore --no-owner --exit-on-error -d "$temp" < "$dir/$DB.dump" \
   && version=$(psql_admin -d "$temp" -c "SELECT version_num FROM alembic_version") \
   && tables=$(psql_admin -d "$temp" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'") \
   && [ "$tables" -gt 5 ]; then
  log "$DB: restaurado en $temp (migración $version, $tables tablas)"
else
  status=1
fi
psql_admin -c "DROP DATABASE IF EXISTS $temp" >/dev/null
tar -tzf "$dir/etc-sofia.tar.gz" >/dev/null || die "etc-sofia.tar.gz dañado"
[ "$status" = 0 ] || die "Prueba de restauración FALLIDA"
date -u +%Y-%m-%dT%H:%M:%SZ > "$BACKUPS/last-restore-test"
log "Prueba de restauración correcta: $(basename "$dir")"
