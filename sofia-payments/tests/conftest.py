"""Entorno de pruebas: SQLite en memoria, Mercado Pago simulado y un consumidor simulado."""
import hashlib
import hmac
import json
import os
import time
from decimal import Decimal

import httpx
import pytest

from app.auth import new_api_key
from app.config import Settings
from app.db import Database
from app.main import create_app
from app.models import ConsumerApp, PaymentAccount, PaymentProvider
from app.outbox import ProviderRegistry, process_one
from app.providers.mercadopago import MercadoPagoProvider

MP_TOKEN = "TEST-access-token-0123456789abcdef"
MP_SECRET = "mp-webhook-secret-0123456789abcdef"
CONSUMER_SECRET = "erp-events-secret-0123456789abcdef01234567"


class FakeMercadoPago:
    """API mínima de Mercado Pago: preferencias, pagos, búsqueda y reembolsos."""

    def __init__(self):
        self.preferences: dict[str, dict] = {}
        self.payments: dict[str, dict] = {}
        self.fail_next_preference = False
        self.refund_calls: list[dict] = []
        self._seq = 1000

    def add_payment(self, external_reference: str, amount: str, status: str = "approved",
                    currency: str = "PEN", refunded: str = "0.00") -> str:
        self._seq += 1
        pid = str(self._seq)
        self.payments[pid] = {
            "id": int(pid), "status": status, "status_detail": "accredited" if status == "approved" else "cc_rejected",
            "external_reference": external_reference, "transaction_amount": float(amount),
            "transaction_amount_refunded": float(refunded), "currency_id": currency,
            "payment_method_id": "visa", "payment_type_id": "credit_card", "collector_id": 777,
            "date_approved": "2026-12-01T10:00:00.000-05:00" if status == "approved" else None,
            "fee_details": [{"amount": round(float(amount) * 0.04, 2)}],
            "transaction_details": {"net_received_amount": round(float(amount) * 0.96, 2)},
            "payer": {"email": "comprador@example.com"},
            "card": {"first_six_digits": "450995", "last_four_digits": "3704"},
        }
        return pid

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {MP_TOKEN}"
        path = request.url.path
        if request.method == "POST" and path == "/checkout/preferences":
            if self.fail_next_preference:
                self.fail_next_preference = False
                return httpx.Response(503, json={"message": "unavailable"})
            body = json.loads(request.content)
            pref_id = f"pref-{len(self.preferences) + 1}"
            self.preferences[pref_id] = body
            return httpx.Response(201, json={"id": pref_id, "init_point": f"https://mp.test/checkout/{pref_id}"})
        if request.method == "GET" and path == "/v1/payments/search":
            ref = request.url.params["external_reference"]
            return httpx.Response(200, json={"results": [p for p in self.payments.values()
                                                         if p["external_reference"] == ref]})
        if request.method == "GET" and path.startswith("/v1/payments/"):
            pid = path.rsplit("/", 1)[-1]
            if pid not in self.payments:
                return httpx.Response(404, json={"message": "not found"})
            return httpx.Response(200, json=self.payments[pid])
        if request.method == "POST" and path.endswith("/refunds"):
            pid = path.split("/")[3]
            body = json.loads(request.content or b"{}")
            payment = self.payments[pid]
            amount = body.get("amount", payment["transaction_amount"] - payment["transaction_amount_refunded"])
            self.refund_calls.append({"payment_id": pid, "body": body,
                                      "idempotency": request.headers.get("x-idempotency-key")})
            payment["transaction_amount_refunded"] = round(payment["transaction_amount_refunded"] + amount, 2)
            if payment["transaction_amount_refunded"] >= payment["transaction_amount"]:
                payment["status"] = "refunded"
            return httpx.Response(201, json={"id": 9000 + len(self.refund_calls), "status": "approved"})
        return httpx.Response(404)


class FakeConsumer:
    def __init__(self):
        self.received: list[httpx.Request] = []
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            return httpx.Response(500)
        self.received.append(request)
        return httpx.Response(204)


def mp_signature(data_id: str, request_id: str, ts: int | None = None, secret: str = MP_SECRET) -> dict[str, str]:
    ts = ts if ts is not None else int(time.time())
    manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
    v1 = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={v1}", "x-request-id": request_id}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MP_TEST_ACCESS_TOKEN", MP_TOKEN)
    monkeypatch.setenv("MP_TEST_WEBHOOK_SECRET", MP_SECRET)
    monkeypatch.setenv("ERP_EVENTS_SECRET", CONSUMER_SECRET)


@pytest.fixture
def mp():
    return FakeMercadoPago()


@pytest.fixture
def consumer_sink():
    return FakeConsumer()


@pytest.fixture
async def app_ctx(env, mp, consumer_sink):
    # TEST_DATABASE_URL=postgresql+asyncpg://… ejecuta las mismas pruebas contra PostgreSQL (CI y core-01)
    url = os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite://")
    settings = Settings(ENVIRONMENT="test", DATABASE_URL=url, OUTBOX_ENABLED=False,
                        MP_ENVIRONMENT="test", PUBLIC_BASE_URL="https://pagos.test", MP_COLLECTOR_ID="777")
    db = Database(settings.DATABASE_URL)
    if url.startswith("postgresql"):
        from app.db import Base
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    await db.create_all()
    registry = ProviderRegistry(lambda ref: MercadoPagoProvider(
        MP_TOKEN, MP_SECRET, api_base="https://api.mercadopago.test", transport=httpx.MockTransport(mp.handler)))
    http = httpx.AsyncClient(transport=httpx.MockTransport(consumer_sink.handler))
    app = create_app(settings=settings, db=db, registry=registry, http=http)

    keys = {}
    async with db.sessionmaker() as session:
        provider = PaymentProvider(code="mercadopago", name="Mercado Pago")
        session.add(provider)
        await session.flush()
        session.add(PaymentAccount(provider_id=provider.id, environment="test", label="Pruebas",
                                   credentials_ref="MP_TEST", is_default=True))
        for code, scopes in (("erp", ["orders:write", "refunds:write"]), ("gateway", ["orders:write"])):
            key, key_id, key_hash = new_api_key()
            keys[code] = key
            session.add(ConsumerApp(code=code, api_key_id=key_id, api_key_hash=key_hash,
                                    webhook_url=f"https://{code}.test/api/events/payments",
                                    webhook_secret_ref="ERP_EVENTS_SECRET", allowed_return_hosts=[f"{code}.test"],
                                    scopes=scopes))
        await session.commit()

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://pagos.test")

    async def drain(max_items: int = 50) -> int:
        count = 0
        while count < max_items and await process_one(db.sessionmaker, registry, settings, http):
            count += 1
        return count

    yield {"app": app, "client": client, "db": db, "settings": settings, "keys": keys, "drain": drain,
           "registry": registry, "http": http}
    await client.aclose()
    await http.aclose()
    await registry.aclose()
    await db.engine.dispose()


def order_body(ref: str = "ERP-ORD-000001", amount: str = "290.00", host: str = "erp.test") -> dict:
    return {"consumer_order_ref": ref, "product_code": "SOFIA_WEB", "organization_ref": "org_1",
            "customer_ref": "usr_1", "concept": "SOFIA WEB · Plan Emprendedor · Anual", "currency": "PEN",
            "amount": amount, "return_url": f"https://{host}/cuenta/ordenes/{ref}"}


def auth(key: str, idem: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {key}"}
    if idem:
        headers["Idempotency-Key"] = idem
    return headers


D = Decimal
