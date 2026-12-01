#!/bin/sh
# SOFIA PAYMENTS real (SQLite) para la prueba: cuenta de Mercado Pago simulado y consumidor "erp" (checkout de
# sofiaerp.com en Odoo). La clave y el secreto del consumidor quedan en /shared, como haría add-consumer.sh.
set -eu
export PYTHONPATH=/repo/shared/python PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
cd /repo/sofia-payments
pip install -q --root-user-action=ignore --disable-pip-version-check -r requirements-dev.txt
alembic upgrade head
python -m app.cli bootstrap-provider --environment test --credentials-ref MP_TEST --label "Mercado Pago simulado"
python -m app.cli create-consumer --code erp --webhook-url http://odoo:8069/api/payments/events \
    --secret-ref ERP_EVENTS_SECRET --return-host sofiaerp.test | sed -n 2p > /shared/payments_key.tmp
printf '%s' "$ERP_EVENTS_SECRET" > /shared/events_secret
mv /shared/payments_key.tmp /shared/payments_key
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8101
