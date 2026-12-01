#!/bin/bash
# =============================================================================
# Backup diario de pay-01 (sofia-pay-backup.timer): la base de pagos y /etc/sofia (credenciales incluidas).
#
# - pg_dump en formato personalizado y SHA256SUMS.
# - Copia externa (ADR-006) SOLO cifrada con age: con RCLONE_REMOTE y sin AGE_RECIPIENT no se sube nada.
#   Contiene datos financieros y las credenciales de Mercado Pago: la clave privada de age NO vive en servidores.
# - Retención local de KEEP_DAYS días (7 por defecto); quedan siempre los 2 más recientes.
#
# Configuración en /etc/sofia/backup.env: RCLONE_REMOTE, AGE_RECIPIENT, KEEP_DAYS.
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
[ -f "$ETC/backup.env" ] && . "$ETC/backup.env"
KEEP_DAYS="${KEEP_DAYS:-7}"
if [ -n "${RCLONE_REMOTE:-}" ] && [ -z "${AGE_RECIPIENT:-}" ]; then
  die "RCLONE_REMOTE definido sin AGE_RECIPIENT: no se sube un backup sin cifrar"
fi
stamp=$(date -u +%Y%m%d-%H%M%S)
dir="$BACKUPS/$stamp"
install -d -m 0700 "$dir"

runuser -u postgres -- pg_dump --format=custom --compress=6 --no-owner "$DB" > "$dir/$DB.dump"
tar -C "$ETC" -czf "$dir/etc-sofia.tar.gz" .
( cd "$dir" && sha256sum -- "$DB.dump" etc-sofia.tar.gz > SHA256SUMS )
log "Backup local en $dir"

if [ -n "${RCLONE_REMOTE:-}" ]; then
  archive="$BACKUPS/pay-$stamp.tar.age"
  tar -C "$BACKUPS" -cf - "$stamp" | age -r "$AGE_RECIPIENT" -o "$archive"
  rclone copyto "$archive" "$RCLONE_REMOTE/sofia-pay/$(basename "$archive")"
  rm -f "$archive"
  log "Copia cifrada enviada a $RCLONE_REMOTE/sofia-pay/"
fi

ls -1d "$BACKUPS"/2*/ 2>/dev/null | sort -r | tail -n +3 | while read -r old; do
  [ "$(find "$old" -maxdepth 0 -mtime +"$KEEP_DAYS")" ] && rm -rf "$old"
done
echo "$stamp" > "$BACKUPS/last-backup"
