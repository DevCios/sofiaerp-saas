#!/bin/sh
# Checkout de sofiaerp.com cobrado por SOFIA PAYMENTS: Odoo 20 y PAYMENTS reales; Mercado Pago y Control Plane
# simulados. Requiere Docker e internet (imágenes y dependencias).
set -eu
cd "$(dirname "$0")"
compose="docker compose -f docker-compose.yml"
trap '$compose down -v >/dev/null 2>&1 || true' EXIT
$compose down -v >/dev/null 2>&1 || true
$compose up -d mp-mock cp-mock payments odoo
$compose run --rm driver
