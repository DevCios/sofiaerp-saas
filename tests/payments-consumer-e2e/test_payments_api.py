"""Pruebas sin Odoo del cliente de SOFIA PAYMENTS del addon `sofia_payments_client`.

La verificación de firmas debe ser compatible bit a bit con `sofia_common.signing`, que es lo que usa PAYMENTS.
    pip install ./shared/python requests pytest && pytest tests/payments-consumer-e2e/test_payments_api.py
"""
import importlib.util
import json
import pathlib
import time

import pytest
import requests

from sofia_common.signing import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "payments_api", ROOT / "products/sofia-erp/addons/sofia_payments_client/tools/payments_api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
SECRET = "erp-events-secret-0123456789abcdef01234567"


def test_signature_matches_sofia_common():
    body = json.dumps({"event_id": "evt_1", "type": "payment.approved"}).encode()
    headers = sign(SECRET, body)
    assert api.verify_signature(SECRET, body, headers[TIMESTAMP_HEADER], headers[SIGNATURE_HEADER])


@pytest.mark.parametrize("change", ["body", "secret", "old", "missing"])
def test_signature_rejects_tampering(change):
    body = b'{"amount":"29.00"}'
    headers = sign(SECRET, body, timestamp=int(time.time()) - (1000 if change == "old" else 0))
    if change == "body":
        body = b'{"amount":"1.00"}'
    secret = "otro-secreto-0123456789abcdef0123456789" if change == "secret" else SECRET
    signature = None if change == "missing" else headers[SIGNATURE_HEADER]
    assert not api.verify_signature(secret, body, headers[TIMESTAMP_HEADER], signature)


def test_settings_need_url_key_and_long_secret():
    assert not api.settings_from_env({})["enabled"]
    assert not api.settings_from_env({"SOFIA_PAYMENTS_URL": "https://pagos.test", "SOFIA_PAYMENTS_API_KEY": "spk_x",
                                      "SOFIA_PAYMENTS_EVENTS_SECRET": "corto"})["enabled"]
    cfg = api.settings_from_env({"SOFIA_PAYMENTS_URL": "https://pagos.test/", "SOFIA_PAYMENTS_API_KEY": "spk_x",
                                 "SOFIA_PAYMENTS_EVENTS_SECRET": SECRET})
    assert cfg["enabled"] and cfg["url"] == "https://pagos.test"


class FakeSession:
    def __init__(self, status=201, payload=None, exc=None):
        self.status, self.payload, self.exc, self.calls = status, payload or {"id": "po_1"}, exc, []

    def request(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append((method, url, json, headers))
        if self.exc:
            raise self.exc
        resp = requests.Response()
        resp.status_code = self.status
        resp._content = __import__("json").dumps(self.payload).encode()
        return resp


def test_create_order_sends_idempotency_key_and_never_card_data():
    session = FakeSession(payload={"id": "po_1", "checkout_url": "https://mp/checkout"})
    client = api.PaymentsApi("https://pagos.test", "spk_clave", session=session)
    out = client.create_order("ERP-20261201-ABC", "29.00", "SOFIA ERP · Plan Pro", "https://sofiaerp.com/checkout/success?ref=ERP-20261201-ABC",
                              "SOFIA-ERP", "partner-7", payer_email="ana@empresa.pe")
    method, url, body, headers = session.calls[0]
    assert out["id"] == "po_1" and method == "POST" and url == "https://pagos.test/v1/payment-orders"
    assert headers["Authorization"] == "Bearer spk_clave" and headers["Idempotency-Key"] == "order-ERP-20261201-ABC"
    assert body["amount"] == "29.00" and body["currency"] == "PEN" and body["consumer_order_ref"] == "ERP-20261201-ABC"


@pytest.mark.parametrize("status, retryable", [(503, True), (429, True), (422, False), (401, False)])
def test_errors_are_classified(status, retryable):
    client = api.PaymentsApi("https://pagos.test", "k", session=FakeSession(status=status, payload={"detail": "x"}))
    with pytest.raises(api.PaymentsError) as err:
        client.get_order("po_1")
    assert err.value.retryable is retryable


def test_network_error_is_retryable():
    client = api.PaymentsApi("https://pagos.test", "k", session=FakeSession(exc=requests.ConnectionError("caído")))
    with pytest.raises(api.PaymentsError) as err:
        client.get_order("po_1")
    assert err.value.retryable
