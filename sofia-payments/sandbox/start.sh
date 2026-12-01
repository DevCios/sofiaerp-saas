#!/bin/sh
# Arranque del sandbox: dependencias, migración, cuenta de prueba, consumidor "erp" y servidor.
set -e
python -m venv /state/venv >/dev/null 2>&1 || true
. /state/venv/bin/activate
# El repositorio está montado en solo lectura: sofia_common se carga por PYTHONPATH (ver docker-compose.yml)
pip install -q --disable-pip-version-check -r requirements.txt

if [ -z "$MP_TEST_ACCESS_TOKEN" ]; then
  echo "!! Falta MP_TEST_ACCESS_TOKEN en sandbox/.env.sandbox (credencial de PRUEBA de Mercado Pago)." >&2
  exit 1
fi

alembic upgrade head

if [ ! -f /state/bootstrapped ]; then
  python -m app.cli bootstrap-provider --environment test --credentials-ref MP_TEST --label "Sandbox Mercado Pago"
  python -m app.cli create-consumer --code erp --webhook-url http://receiver:9000/api/events/payments \
      --secret-ref ERP_EVENTS_SECRET --return-host sofiaerp.com --scope refunds:write \
    | tail -n +2 | head -n 1 > /state/consumer_key
  chmod 600 /state/consumer_key
  touch /state/bootstrapped
  echo ">> Consumidor 'erp' creado (clave guardada en el volumen del sandbox)."
fi

echo ">> SOFIA PAYMENTS sandbox en http://localhost:8101"
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8101 --workers 1
