#!/bin/sh
# Copia comprimida de la base de datos; conserva 14 días. Programar con cron:
#   15 3 * * * cd /opt/sofiaerp/products/sofia-barcode && sh scripts/respaldo.sh
set -eu
dir="${1:-/var/backups/sofia-barcode}"
mkdir -p "$dir"
file="$dir/barcode-$(date +%Y%m%d-%H%M).dump"
docker compose exec -T db pg_dump -U barcode -Fc barcode > "$file.tmp"
mv "$file.tmp" "$file"
find "$dir" -name 'barcode-*.dump' -mtime +14 -delete
echo "Respaldo: $file"
