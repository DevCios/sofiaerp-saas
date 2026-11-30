#!/bin/bash
# ==============================================================================
# SOFIA ERP — Entrypoint del runtime Odoo (ADR-016)
# Genera una copia privada de odoo.conf con la contraseña maestra (admin_passwd) tomada de
# ODOO_MASTER_PASSWORD. El secreto nunca está en el repositorio. Si la variable está vacía se usa
# una contraseña aleatoria de un solo uso: el gestor de bases queda inutilizable (falla cerrado).
# Después delega en el entrypoint oficial de la imagen (/entrypoint.sh), que añade la conexión a BD.
# ==============================================================================
set -euo pipefail

SRC=/etc/odoo/odoo.conf
DST=/tmp/sofia-odoo.conf

if [ -f "$SRC" ]; then
    umask 077
    grep -v -E '^[[:space:]]*admin_passwd[[:space:]]*=' "$SRC" > "$DST"
    PW="${ODOO_MASTER_PASSWORD:-}"
    if [ -z "$PW" ]; then
        PW="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
        echo "SOFIA: ODOO_MASTER_PASSWORD vacío; se usa una contraseña maestra aleatoria (gestor de bases deshabilitado)." >&2
    fi
    printf '\nadmin_passwd = %s\n' "$PW" >> "$DST"
    unset PW ODOO_MASTER_PASSWORD

    # Reemplaza la ruta de configuración en los argumentos por la copia generada
    ARGS=()
    for arg in "$@"; do
        if [ "$arg" = "$SRC" ]; then
            ARGS+=("$DST")
        else
            ARGS+=("$arg")
        fi
    done
    set -- "${ARGS[@]}"
fi

exec /entrypoint.sh "$@"
