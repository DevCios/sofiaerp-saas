#!/bin/bash
# =============================================================================
# VPS exclusivo de pagos pay-01 (ADR-018): Linode 1 GB, Debian 13, sin Docker. Solo SOFIA PAYMENTS.
# Ejecutar como root en un servidor NUEVO. Idempotente.
#
#   ADMIN_IP=198.51.100.7 bash /opt/sofia/repo/infrastructure/pay-node/bootstrap.sh
#
# Deja: PostgreSQL 17 solo en localhost, nginx, Python 3 (venv), certbot, age, rclone, firewall (SSH solo desde
# ADMIN_IP), fail2ban, actualizaciones de seguridad, SSH solo con clave, 1 GB de swap, usuario/base/.env del servicio
# y las unidades de systemd (servicio, backups y monitoreo). No despliega código ni pide certificados: ver el runbook.
# =============================================================================
set -euo pipefail
ADMIN_IP="${ADMIN_IP:?Define ADMIN_IP (IP desde la que administras por SSH)}"
HERE="$(cd "$(dirname "$0")" && pwd)"
export DEBIAN_FRONTEND=noninteractive

echo ">> 1/7 Paquetes de Debian 13 (lo mínimo: nada que no use el servicio de pagos)"
apt-get update -q
apt-get install -y -q --no-install-recommends postgresql postgresql-client nginx python3 python3-venv git curl \
  ca-certificates certbot age rclone nftables fail2ban unattended-upgrades openssl
psql --version

echo ">> 2/7 Swap de 1 GB (colchón; vigilar que no se use de forma sostenida)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
sysctl -q -w vm.swappiness=10 && echo 'vm.swappiness=10' > /etc/sysctl.d/90-sofia.conf

echo ">> 3/7 PostgreSQL 17 solo en localhost"
pgconf=$(ls -d /etc/postgresql/*/main | sort -V | tail -1)
install -d "$pgconf/conf.d"
install -m 0644 "$HERE/templates/postgresql-pay.conf" "$pgconf/conf.d/90-sofia.conf"
systemctl restart postgresql
[ "$(runuser -u postgres -- psql -qAt -c 'SHOW listen_addresses')" = localhost ]

echo ">> 4/7 Usuario, base y /etc/sofia/payments.env"
bash "$HERE/setup-pay.sh"
for f in check backup; do
  [ -f "/etc/sofia/$f.env" ] || install -m 0600 "$HERE/$f.env.example" "/etc/sofia/$f.env"
done

echo ">> 5/7 Unidades de systemd y nginx"
for unit in sofia-payments.service sofia-pay-backup.service sofia-pay-backup.timer sofia-pay-restore-test.service \
            sofia-pay-restore-test.timer sofia-pay-check.service sofia-pay-check.timer; do
  install -m 0644 "$HERE/$unit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable sofia-payments >/dev/null                      # arranca tras el primer deploy.sh
systemctl enable --now sofia-pay-backup.timer sofia-pay-restore-test.timer sofia-pay-check.timer
sed -i -E 's/^[[:space:]]*#?[[:space:]]*server_tokens .*/\tserver_tokens off;/' /etc/nginx/nginx.conf
rm -f /etc/nginx/sites-enabled/default                          # solo se publica pagos.sofiaerp.com
install -d -m 0755 /var/www/certbot
[ -e /etc/nginx/sites-enabled/nginx-pagos.sofiaerp.com.conf ] || install -m 0644 "$HERE/templates/nginx-acme.conf" /etc/nginx/sites-enabled/00-acme.conf
nginx -t && systemctl reload nginx

echo ">> 6/7 Firewall: SSH solo desde ADMIN_IP; 80/443 abiertos; PostgreSQL nunca expuesto"
sed "s#{{ADMIN_IP}}#${ADMIN_IP}#g" "$HERE/templates/nftables-pay.conf" > /etc/nftables.conf
nft -c -f /etc/nftables.conf && systemctl enable --now nftables && nft -f /etc/nftables.conf
install -m 0644 "$HERE/templates/fail2ban-pay.local" /etc/fail2ban/jail.d/sofia.local
systemctl enable --now fail2ban && systemctl restart fail2ban
echo 'APT::Periodic::Update-Package-Lists "1"; APT::Periodic::Unattended-Upgrade "1";' > /etc/apt/apt.conf.d/20auto-upgrades

echo ">> 7/7 SSH solo con clave"
sed -i -E 's/^#?PasswordAuthentication .*/PasswordAuthentication no/; s/^#?PermitRootLogin .*/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config
sshd -t && systemctl reload ssh

echo
echo "pay-01 base lista. Siguientes pasos en docs/operations/pay-01-runbook.md:"
echo "  certificado → credenciales de Mercado Pago en /etc/sofia/payments.env → deploy.sh → pay-cli.sh bootstrap-provider"
echo "  → add-consumer.sh por cada producto → backup.env y check.env"
