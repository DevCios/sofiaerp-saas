"""Pruebas unitarias: estados, firma de Mercado Pago, configuración y biblioteca común."""
import time
from decimal import Decimal

from app.config import Settings, startup_problems
from app.providers.mercadopago import MercadoPagoProvider
from app.state import can_transition, map_provider_status, order_status_from_transaction
from sofia_common import ids, signing
from tests.conftest import MP_SECRET, mp_signature


def test_status_mapping():
    assert map_provider_status("approved") == "approved"
    assert map_provider_status("in_process") == "pending"
    assert map_provider_status("charged_back") == "disputed"
    assert map_provider_status("algo_nuevo") == "pending", "lo desconocido nunca activa nada"


def test_transitions():
    assert can_transition("pending", "approved")
    assert can_transition("rejected", "approved")
    assert can_transition("cancelled", "approved")
    assert not can_transition("refunded", "approved")
    assert not can_transition("approved", "pending")
    assert order_status_from_transaction("approved", Decimal("100.00"), Decimal("100.00")) == "refunded"
    assert order_status_from_transaction("approved", Decimal("40.00"), Decimal("100.00")) == "approved"


def _provider():
    return MercadoPagoProvider("token", MP_SECRET, max_skew_seconds=300)


def test_mercadopago_signature():
    p = _provider()
    headers = mp_signature("123", "req-a")
    ok = p.verify_webhook(headers, {"data.id": "123", "type": "payment"}, {})
    assert ok.valid and ok.topic == "payment" and ok.resource_id == "123"
    assert not p.verify_webhook(headers, {"data.id": "124", "type": "payment"}, {}).valid, "otro recurso"
    ms = mp_signature("123", "req-b", ts=int(time.time() * 1000))
    assert p.verify_webhook(ms, {"data.id": "123"}, {}).valid, "acepta ts en milisegundos"
    stale = mp_signature("123", "req-c", ts=int(time.time()) - 900)
    assert p.verify_webhook(stale, {"data.id": "123"}, {}).reason == "firma vencida"
    no_secret = MercadoPagoProvider("token", "")
    assert not no_secret.verify_webhook(headers, {"data.id": "123"}, {}).valid, "falla cerrado sin secreto"


def test_startup_problems(monkeypatch):
    monkeypatch.delenv("MP_PROD_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("MP_PROD_WEBHOOK_SECRET", "x" * 40)
    monkeypatch.setenv("ERP_EVENTS_SECRET", "corto")
    problems = startup_problems(Settings(ENVIRONMENT="production", PUBLIC_BASE_URL="http://pagos"), ["MP_PROD"],
                                ["ERP_EVENTS_SECRET"])
    assert any("MP_PROD_ACCESS_TOKEN" in p for p in problems)
    assert any("ERP_EVENTS_SECRET" in p for p in problems)
    assert any("https" in p for p in problems)


def test_common_signing_and_ids():
    body = b'{"a":1}'
    headers = signing.sign("s" * 32, body, timestamp=1_000_000)
    ts, sig = headers[signing.TIMESTAMP_HEADER], headers[signing.SIGNATURE_HEADER]
    assert signing.verify("s" * 32, body, ts, sig, now=1_000_100)
    assert not signing.verify("s" * 32, body + b" ", ts, sig, now=1_000_100)
    assert not signing.verify("s" * 32, body, ts, sig, now=1_000_000 + 301)
    a, b = ids.new_id("po"), ids.new_id("po")
    assert a != b and len(a) == 27 and a.startswith("po_")
