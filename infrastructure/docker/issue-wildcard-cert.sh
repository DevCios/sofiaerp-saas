#!/bin/bash
# ==============================================================================
# SOFIA ERP — Certificado comodín Let's Encrypt por validación DNS-01 (ADR-017)
# ==============================================================================
# Emite un certificado para  <dominio>  y  *.<dominio>  (ej. sofiaerp.com y *.sofiaerp.com).
# Un comodín SOLO se puede validar por DNS: --standalone/--webroot no sirven.
#
# Uso (en el VPS, como root, desde la raíz del repo):
#   CERTBOT_EMAIL=tu@correo DNS_PROVIDER=cloudflare sudo -E bash infrastructure/docker/issue-wildcard-cert.sh sofiaerp.com
#   CERTBOT_EMAIL=tu@correo sudo -E bash infrastructure/docker/issue-wildcard-cert.sh sofiaerp.com   # manual
#
# DNS_PROVIDER=cloudflare  -> renovación automática. Requiere /root/.secrets/cloudflare.ini (chmod 600):
#                               dns_cloudflare_api_token = <token con permiso Zone.DNS:Edit de la zona>
# (vacío)                  -> modo manual: certbot pide crear un TXT _acme-challenge a mano.
#                               NO se renueva solo: repetir cada < 90 días o pasar a un proveedor con API.
# ==============================================================================
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" || ! "$DOMAIN" =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]]; then
  echo "Uso: $0 <dominio>   (ej. sofiaerp.com)" >&2
  exit 1
fi
if [[ -z "${CERTBOT_EMAIL:-}" ]]; then
  echo "Define CERTBOT_EMAIL (correo para avisos de vencimiento de Let's Encrypt)." >&2
  exit 1
fi

COMMON=(certonly --cert-name "$DOMAIN" -d "$DOMAIN" -d "*.$DOMAIN"
        --agree-tos -m "$CERTBOT_EMAIL" --non-interactive --keep-until-expiring)

case "${DNS_PROVIDER:-}" in
  cloudflare)
    CREDS="${CLOUDFLARE_INI:-/root/.secrets/cloudflare.ini}"
    [[ -f "$CREDS" ]] || { echo "Falta $CREDS (dns_cloudflare_api_token = ...)" >&2; exit 1; }
    chmod 600 "$CREDS"
    apt-get install -y certbot python3-certbot-dns-cloudflare >/dev/null
    certbot "${COMMON[@]}" --dns-cloudflare --dns-cloudflare-credentials "$CREDS" \
      --dns-cloudflare-propagation-seconds 30
    ;;
  "")
    apt-get install -y certbot >/dev/null
    # El modo manual es interactivo: se quita --non-interactive
    certbot certonly --cert-name "$DOMAIN" -d "$DOMAIN" -d "*.$DOMAIN" \
      --agree-tos -m "$CERTBOT_EMAIL" --manual --preferred-challenges dns
    ;;
  *)
    echo "DNS_PROVIDER no soportado: ${DNS_PROVIDER}. Usa 'cloudflare' o déjalo vacío (manual)." >&2
    exit 1
    ;;
esac

CERT="/etc/letsencrypt/live/$DOMAIN/fullchain.pem"
if [[ ! -s "$CERT" ]]; then
  echo "!! No se generó $CERT. nginx NO se tocó." >&2
  exit 1
fi
echo ">> Certificado en /etc/letsencrypt/live/$DOMAIN/"

# Activa el server block solo si nginx valida la configuración; si no, lo retira para que un
# reinicio del contenedor nunca encuentre un archivo roto en conf.d.
CONF_DIR="$(cd "$(dirname "$0")" && pwd)/nginx/conf.d"
if [[ -f "$CONF_DIR/$DOMAIN.conf.example" && ! -f "$CONF_DIR/$DOMAIN.conf" ]]; then
  cp "$CONF_DIR/$DOMAIN.conf.example" "$CONF_DIR/$DOMAIN.conf"
  if docker exec sofia-edge-router nginx -t; then
    docker exec sofia-edge-router nginx -s reload
    echo ">> $DOMAIN activo en nginx."
  else
    rm -f "$CONF_DIR/$DOMAIN.conf"
    echo "!! nginx -t falló: se retiró $DOMAIN.conf y nginx sigue con la configuración anterior." >&2
    exit 1
  fi
else
  docker exec sofia-edge-router nginx -s reload
  echo ">> nginx recargado con el certificado nuevo."
fi
