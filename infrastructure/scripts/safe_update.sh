#!/usr/bin/env bash
# =============================================================================
# SOFIA ERP — Actualización segura del VPS
#
# 1. Descarga la última versión de GitHub en /tmp (no toca el servidor en uso).
# 2. Compila el Python con el intérprete del contenedor de Odoo.
# 3. Actualiza los módulos indicados en cada base con el código nuevo, en un contenedor de prueba.
#    Si alguna falla, se detiene SIN tocar el servidor (Odoo deshace la actualización fallida).
# 4. Aplica el código al servidor, reinicia Odoo y verifica el sitio; si no responde, vuelve atrás.
#
# Uso:
#   safe_update.sh                                   # sofia_pos_express en sofia_tenant_sofiaerp
#   safe_update.sh "sofia_pos_express,l10n_pe_edi_sofia"        # varios módulos
#   safe_update.sh l10n_pe_edi_sofia --all           # plantilla + todos los tenants con el módulo
#   safe_update.sh l10n_pe_edi_sofia sofia_tenant_x  # una base concreta
#   safe_update.sh sofia_pe_taxes --all --install    # instala el módulo donde falte (y actualiza donde ya está)
#   safe_update.sh sofia_pe_taxes sofia_template_db,sofia_tenant_x --install   # varias bases concretas
# =============================================================================
set -uo pipefail
MODULES="${1:-sofia_pos_express}"
TARGET="${2:-sofia_tenant_sofiaerp}"
MODE="${3:-}"   # --install: instala los módulos que falten en cada base
REPO=/opt/sofiaerp
TMP=/tmp/sofia_new
cd "$REPO/infrastructure/docker" || exit 1
PREV=$(git -C "$REPO" rev-parse HEAD)
RUN=(docker compose run --rm --no-deps -e PYTHONPYCACHEPREFIX=/tmp/pyc -v "$TMP/products:/mnt/products:ro" odoo-runtime)

echo ">> 1/4 Descargando la versión nueva en $TMP ..."
rm -rf "$TMP" && git clone -q --depth 1 https://github.com/DevCios/sofiaerp-saas.git "$TMP" || exit 1
NEW=$(git -C "$TMP" rev-parse --short HEAD)

echo ">> 2/4 Compilando el código Python ($NEW) ..."
if ! "${RUN[@]}" python3 -m compileall -q /mnt/products/sofia-erp >/tmp/sofia_compile.log 2>&1; then
  echo "!! Error de sintaxis. El servidor NO se tocó:"; grep -v '^Listing' /tmp/sofia_compile.log | tail -20; exit 1
fi

# Bases a actualizar
set -a; . ./.env; set +a
if [ "$TARGET" = "--all" ]; then
  DBS=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d postgres -Atc \
    "SELECT datname FROM pg_database WHERE datname = 'sofia_template_db' OR datname LIKE 'sofia_tenant_%' ORDER BY datname")
else
  DBS="${TARGET//,/ }"   # una o varias bases separadas por coma
fi

echo ">> 3/4 Actualizando $MODULES con el código nuevo en contenedores de prueba ..."
UPDATED=0
for DB in $DBS; do
  # Actualizar los módulos instalados; con --install, instalar también los que falten
  INSTALLED=""
  TO_INSTALL=""
  for M in ${MODULES//,/ }; do
    ST=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$DB" -Atc \
      "SELECT state FROM ir_module_module WHERE name = '$M'" 2>/dev/null)
    if [ "$ST" = "installed" ]; then INSTALLED="${INSTALLED:+$INSTALLED,}$M"
    elif [ "$MODE" = "--install" ]; then TO_INSTALL="${TO_INSTALL:+$TO_INSTALL,}$M"; fi
  done
  if [ -z "$INSTALLED$TO_INSTALL" ]; then echo "   - $DB: sin módulos instalados de la lista, se omite"; continue; fi
  ARGS="${INSTALLED:+-u $INSTALLED} ${TO_INSTALL:+-i $TO_INSTALL}"
  "${RUN[@]}" sh -c "odoo -c /tmp/sofia-odoo.conf --db_host pgbouncer --db_port 5432 --db_user \"\$USER\" --db_password \"\$PASSWORD\" -d $DB $ARGS --stop-after-init --no-http" \
    >"/tmp/sofia_upgrade_$DB.log" 2>&1
  if grep -qE "Traceback|CRITICAL|Failed to load registry" "/tmp/sofia_upgrade_$DB.log" || ! grep -q "Modules loaded" "/tmp/sofia_upgrade_$DB.log"; then
    echo "!! $DB: la actualización falló. El servidor NO se tocó. Error:"
    grep -A40 "Traceback" "/tmp/sofia_upgrade_$DB.log" | grep -vE '^\s*\^+\s*$' | tail -25
    exit 1
  fi
  grep -h "SOFIA PE: impuestos SUNAT" "/tmp/sofia_upgrade_$DB.log" | sed 's/^.*SOFIA PE: /     /'
  echo "   - $DB: OK (actualizados: ${INSTALLED:-ninguno}; instalados: ${TO_INSTALL:-ninguno})"
  UPDATED=$((UPDATED + 1))
done

echo ">> 4/4 Aplicando $NEW al servidor y reiniciando Odoo ($UPDATED base(s) actualizadas) ..."
git -C "$REPO" checkout -q main && git -C "$REPO" pull -q --ff-only origin main || exit 1
docker compose restart odoo-runtime >/dev/null && sleep 25
CODE=$(curl -s -o /dev/null -m 20 -w '%{http_code}' https://sofiaerp.com/web/login)
if [ "$CODE" != "200" ]; then
  echo "!! El sitio respondió $CODE: volviendo a la versión anterior ($PREV) ..."
  git -C "$REPO" checkout -q "$PREV" && docker compose restart odoo-runtime >/dev/null
  exit 1
fi
echo ">> Listo: $(git -C "$REPO" log --oneline -1)  (sofiaerp.com -> $CODE)"
