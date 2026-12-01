#!/bin/sh
# Checkout de sofiaerp.com cobrado por SOFIA PAY: Odoo 20 y SOFIA PAY reales; Mercado Pago y Control Plane
# simulados. Requiere Docker e internet (imágenes y dependencias).
set -eu
cd "$(dirname "$0")"
compose="docker compose -f docker-compose.yml"
trap '$compose down -v >/dev/null 2>&1 || true' EXIT
$compose down -v >/dev/null 2>&1 || true
$compose up -d mp-mock cp-mock pay odoo
$compose run --rm driver
