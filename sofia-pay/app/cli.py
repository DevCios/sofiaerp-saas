"""Administración por consola en pay-01 (como el usuario `sofiapay`; ver infrastructure/pay-node/pay-cli.sh):

    python -m app.cli bootstrap-provider --environment prod --credentials-ref MP_PROD --label "Cuenta SOFIA"
    python -m app.cli create-consumer --code erp --webhook-url https://sofiaerp.com/api/payments/events \
        --secret-ref ERP_EVENTS_SECRET --return-host sofiaerp.com [--scope refunds:write]

La clave de API del consumidor se muestra UNA sola vez; solo se guarda su hash.
"""
import argparse
import asyncio

from sqlalchemy import select

from app.auth import new_api_key
from app.config import get_settings
from app.db import Database
from app.models import ConsumerApp, PaymentAccount, PaymentProvider
from app.services import audit


async def bootstrap_provider(db: Database, environment: str, ref: str, label: str) -> None:
    async with db.sessionmaker() as session:
        provider = (await session.execute(select(PaymentProvider).where(PaymentProvider.code == "mercadopago"))).scalar_one_or_none()
        if provider is None:
            provider = PaymentProvider(code="mercadopago", name="Mercado Pago")
            session.add(provider)
            await session.flush()
        current = (await session.execute(select(PaymentAccount).where(
            PaymentAccount.environment == environment, PaymentAccount.is_default.is_(True)))).scalar_one_or_none()
        if current:
            current.is_default = False
        session.add(PaymentAccount(provider_id=provider.id, environment=environment, label=label,
                                   credentials_ref=ref, is_default=True))
        await audit(session, "cli", "account.default_set", "payment_account", ref, after={"environment": environment})
        await session.commit()
    print(f"Cuenta por defecto ({environment}) → secretos {ref}_ACCESS_TOKEN y {ref}_WEBHOOK_SECRET")


async def create_consumer(db: Database, code: str, webhook_url: str, secret_ref: str, hosts: list[str],
                          scopes: list[str]) -> None:
    key, key_id, key_hash = new_api_key()
    async with db.sessionmaker() as session:
        session.add(ConsumerApp(code=code, api_key_id=key_id, api_key_hash=key_hash, webhook_url=webhook_url,
                                webhook_secret_ref=secret_ref, allowed_return_hosts=hosts,
                                scopes=["orders:write", *scopes]))
        await audit(session, "cli", "consumer.created", "consumer_app", code, after={"scopes": scopes, "hosts": hosts})
        await session.commit()
    print(f"Consumidor {code} creado. Clave de API (se muestra una sola vez):\n{key}")
    print(f"Define {secret_ref} (>= 32 caracteres) en /etc/sofia/pay.env y el mismo valor en el receptor.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="sofia-pay")
    sub = parser.add_subparsers(dest="command", required=True)
    p1 = sub.add_parser("bootstrap-provider")
    p1.add_argument("--environment", choices=["test", "prod"], required=True)
    p1.add_argument("--credentials-ref", required=True)
    p1.add_argument("--label", required=True)
    p2 = sub.add_parser("create-consumer")
    p2.add_argument("--code", required=True)
    p2.add_argument("--webhook-url", required=True)
    p2.add_argument("--secret-ref", required=True)
    p2.add_argument("--return-host", action="append", required=True)
    p2.add_argument("--scope", action="append", default=[])
    args = parser.parse_args()
    db = Database(get_settings().DATABASE_URL)
    if args.command == "bootstrap-provider":
        asyncio.run(bootstrap_provider(db, args.environment, args.credentials_ref, args.label))
    else:
        asyncio.run(create_consumer(db, args.code, args.webhook_url, args.secret_ref, args.return_host, args.scope))


if __name__ == "__main__":
    main()
