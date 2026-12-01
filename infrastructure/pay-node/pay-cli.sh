#!/bin/bash
# CLI de SOFIA PAY (release activa) como el usuario del servicio y con su pay.env.
#
#   bash infrastructure/pay-node/pay-cli.sh bootstrap-provider --environment prod --credentials-ref MP_PROD --label "Cuenta SOFIA"
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/lib.sh"
[ "$(id -u)" = 0 ] || die "Ejecutar como root"
pay_cli "$@"
