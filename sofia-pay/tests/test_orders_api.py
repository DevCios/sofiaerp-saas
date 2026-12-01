"""Creación de órdenes, idempotencia, autenticación y aislamiento entre productos."""
from tests.conftest import auth, order_body


async def test_create_order_returns_checkout_and_is_idempotent(app_ctx, mp):
    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    r1 = await c.post("/v1/payment-orders", json=order_body(), headers=auth(key, "idem-0001"))
    assert r1.status_code == 201, r1.text
    order = r1.json()
    assert order["id"].startswith("po_") and order["status"] == "pending"
    assert order["checkout_url"].startswith("https://mp.test/checkout/")
    pref = next(iter(mp.preferences.values()))
    assert pref["external_reference"] == f"{order['id']}-1"
    assert pref["notification_url"] == "https://pagos.test/webhooks/mercadopago"
    assert pref["back_urls"]["success"] == f"https://pagos.test/retorno/{order['id']}"
    assert pref["items"][0]["unit_price"] == 290.0

    r2 = await c.post("/v1/payment-orders", json=order_body(), headers=auth(key, "idem-0001"))
    assert r2.status_code == 201 and r2.json()["id"] == order["id"]
    assert len(mp.preferences) == 1, "no debe crear otra preferencia"

    r3 = await c.post("/v1/payment-orders", json=order_body(amount="1.00"), headers=auth(key, "idem-0001"))
    assert r3.status_code == 409
    r4 = await c.post("/v1/payment-orders", json=order_body(), headers=auth(key, "idem-0002"))
    assert r4.status_code == 409, "misma consumer_order_ref con otra clave"


async def test_return_url_must_belong_to_consumer(app_ctx):
    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    r = await c.post("/v1/payment-orders", json=order_body(host="evil.example"), headers=auth(key, "idem-evil1"))
    assert r.status_code == 422


async def test_requires_valid_api_key_and_idempotency(app_ctx):
    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    assert (await c.post("/v1/payment-orders", json=order_body())).status_code == 401
    bad = auth(key[:-2] + "xx", "idem-0003")
    assert (await c.post("/v1/payment-orders", json=order_body(), headers=bad)).status_code == 401
    assert (await c.post("/v1/payment-orders", json=order_body(), headers=auth(key))).status_code == 400
    extra = {**order_body(), "unexpected": 1}
    assert (await c.post("/v1/payment-orders", json=extra, headers=auth(key, "idem-0004"))).status_code == 422


async def test_consumer_cannot_see_other_consumer_orders(app_ctx):
    c = app_ctx["client"]
    created = await c.post("/v1/payment-orders", json=order_body(), headers=auth(app_ctx["keys"]["erp"], "idem-0005"))
    order_id = created.json()["id"]
    r = await c.get(f"/v1/payment-orders/{order_id}", headers=auth(app_ctx["keys"]["gateway"]))
    assert r.status_code == 404


async def test_provider_failure_returns_502_and_retry_completes(app_ctx, mp):
    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    mp.fail_next_preference = True
    r1 = await c.post("/v1/payment-orders", json=order_body(), headers=auth(key, "idem-0006"))
    assert r1.status_code == 502
    r2 = await c.post("/v1/payment-orders", json=order_body(), headers=auth(key, "idem-0006"))
    assert r2.status_code == 201 and r2.json()["checkout_url"]


async def test_refunds_require_scope(app_ctx):
    c, key = app_ctx["client"], app_ctx["keys"]["gateway"]
    created = await c.post("/v1/payment-orders", json=order_body(host="gateway.test"), headers=auth(key, "idem-0007"))
    r = await c.post(f"/v1/payment-orders/{created.json()['id']}/refunds", json={"reason": "prueba"},
                     headers=auth(key, "idem-ref-1"))
    assert r.status_code == 403


async def test_health(app_ctx):
    r = await app_ctx["client"].get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_public_developer_docs_and_openapi(app_ctx):
    c = app_ctx["client"]
    docs = await c.get("/docs")
    assert docs.status_code == 200
    assert "SOFIA PAY" in docs.text and "X-Sofia-Signature" in docs.text
    spec = await c.get("/openapi.json")
    assert spec.status_code == 200
    assert "/v1/payment-orders" in spec.json()["paths"]
