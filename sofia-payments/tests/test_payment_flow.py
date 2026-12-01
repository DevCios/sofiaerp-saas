"""Flujo completo: webhook → verificación por API → estado → evento firmado al producto."""
import json
import time

from sqlalchemy import func, select

from app.models import AuditLog, OutboxItem, PaymentOrder, Transaction
from sofia_common.signing import verify
from tests.conftest import CONSUMER_SECRET, auth, mp_signature, order_body


async def _create(app_ctx, ref="ERP-ORD-000100", amount="290.00"):
    r = await app_ctx["client"].post("/v1/payment-orders", json=order_body(ref=ref, amount=amount),
                                     headers=auth(app_ctx["keys"]["erp"], f"idem-{ref}"))
    assert r.status_code == 201, r.text
    return r.json()


async def _webhook(app_ctx, payment_id: str, request_id: str, ts: int | None = None):
    return await app_ctx["client"].post(
        f"/webhooks/mercadopago?data.id={payment_id}&type=payment",
        json={"action": "payment.updated", "type": "payment", "data": {"id": payment_id}},
        headers=mp_signature(payment_id, request_id, ts))


async def _order(app_ctx, order_id) -> PaymentOrder:
    async with app_ctx["db"].sessionmaker() as s:
        return (await s.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one()


async def test_approved_payment_end_to_end(app_ctx, mp, consumer_sink):
    order = await _create(app_ctx)
    pid = mp.add_payment(f"{order['id']}-1", "290.00", "approved")

    r = await _webhook(app_ctx, pid, "req-1")
    assert r.status_code == 200
    assert (await _order(app_ctx, order["id"])).status == "pending", "el webhook solo registra"

    await app_ctx["drain"]()
    stored = await _order(app_ctx, order["id"])
    assert stored.status == "approved"

    async with app_ctx["db"].sessionmaker() as s:
        tx = (await s.execute(select(Transaction))).scalar_one()
    assert tx.provider_payment_id == pid and str(tx.net_amount) == "278.40"
    assert "card" not in tx.raw_snapshot, "nunca se guardan datos de tarjeta"

    assert len(consumer_sink.received) == 1
    sent = consumer_sink.received[0]
    assert verify(CONSUMER_SECRET, sent.content, sent.headers["x-sofia-timestamp"], sent.headers["x-sofia-signature"])
    event = json.loads(sent.content)
    assert event["type"] == "payment.approved"
    assert event["data"]["consumer_order_ref"] == "ERP-ORD-000100" and event["data"]["amount"] == "290.00"

    api = await app_ctx["client"].get(f"/v1/payment-orders/{order['id']}", headers=auth(app_ctx["keys"]["erp"]))
    assert api.json()["status"] == "approved" and api.json()["checkout_url"] is None


async def test_webhook_signature_is_required_and_duplicates_are_ignored(app_ctx, mp):
    order = await _create(app_ctx, "ERP-ORD-000101")
    pid = mp.add_payment(f"{order['id']}-1", "290.00")
    c = app_ctx["client"]
    bad = await c.post(f"/webhooks/mercadopago?data.id={pid}&type=payment", json={"type": "payment"},
                       headers={"x-signature": "ts=1,v1=abc", "x-request-id": "req-x"})
    assert bad.status_code == 401
    old = await _webhook(app_ctx, pid, "req-old", ts=int(time.time()) - 3600)
    assert old.status_code == 401, "firma vencida"

    assert (await _webhook(app_ctx, pid, "req-2")).status_code == 200
    assert (await _webhook(app_ctx, pid, "req-2")).status_code == 200
    async with app_ctx["db"].sessionmaker() as s:
        jobs = (await s.execute(select(func.count()).select_from(OutboxItem)
                                .where(OutboxItem.kind == "verify_payment"))).scalar_one()
    assert jobs == 1


async def test_amount_mismatch_is_an_anomaly(app_ctx, mp, consumer_sink):
    order = await _create(app_ctx, "ERP-ORD-000102")
    pid = mp.add_payment(f"{order['id']}-1", "1.00", "approved")
    await _webhook(app_ctx, pid, "req-3")
    await app_ctx["drain"]()
    assert (await _order(app_ctx, order["id"])).status == "pending"
    assert consumer_sink.received == []
    async with app_ctx["db"].sessionmaker() as s:
        anomalies = (await s.execute(select(AuditLog).where(AuditLog.action == "payment.anomaly"))).scalars().all()
    assert len(anomalies) == 1


async def test_unknown_reference_is_ignored(app_ctx, mp, consumer_sink):
    pid = mp.add_payment("SOFIA-SUB-otra-integracion", "290.00")
    await _webhook(app_ctx, pid, "req-4")
    await app_ctx["drain"]()
    assert consumer_sink.received == []


async def test_rejected_then_new_attempt_approved(app_ctx, mp, consumer_sink):
    order = await _create(app_ctx, "ERP-ORD-000103")
    pid1 = mp.add_payment(f"{order['id']}-1", "290.00", "rejected")
    await _webhook(app_ctx, pid1, "req-5")
    await app_ctx["drain"]()
    assert (await _order(app_ctx, order["id"])).status == "rejected"

    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    retry = await c.post(f"/v1/payment-orders/{order['id']}/attempts", headers=auth(key, "idem-retry-1"))
    assert retry.status_code == 201 and retry.json()["checkout_url"]
    pid2 = mp.add_payment(f"{order['id']}-2", "290.00", "approved")
    await _webhook(app_ctx, pid2, "req-6")
    await app_ctx["drain"]()
    assert (await _order(app_ctx, order["id"])).status == "approved"
    types = [json.loads(r.content)["type"] for r in consumer_sink.received]
    assert types == ["payment.rejected", "payment.approved"]


async def test_full_and_partial_refunds(app_ctx, mp, consumer_sink):
    c, key = app_ctx["client"], app_ctx["keys"]["erp"]
    order = await _create(app_ctx, "ERP-ORD-000104", "100.00")
    pid = mp.add_payment(f"{order['id']}-1", "100.00")
    await _webhook(app_ctx, pid, "req-7")
    await app_ctx["drain"]()

    partial = await c.post(f"/v1/payment-orders/{order['id']}/refunds", json={"amount": "40.00", "reason": "ajuste"},
                           headers=auth(key, "idem-ref-p1"))
    assert partial.status_code == 201, partial.text
    again = await c.post(f"/v1/payment-orders/{order['id']}/refunds", json={"amount": "40.00", "reason": "ajuste"},
                         headers=auth(key, "idem-ref-p1"))
    assert again.json()["id"] == partial.json()["id"] and len(mp.refund_calls) == 1, "reembolso idempotente"
    await app_ctx["drain"]()
    stored = await _order(app_ctx, order["id"])
    assert stored.status == "approved" and str(stored.amount_refunded) == "40.00"

    too_much = await c.post(f"/v1/payment-orders/{order['id']}/refunds", json={"amount": "70.00", "reason": "x" * 5},
                            headers=auth(key, "idem-ref-p2"))
    assert too_much.status_code == 409

    rest = await c.post(f"/v1/payment-orders/{order['id']}/refunds", json={"reason": "baja del servicio"},
                        headers=auth(key, "idem-ref-p3"))
    assert rest.status_code == 201
    assert mp.refund_calls[-1]["body"] == {"amount": 60.0}
    await app_ctx["drain"]()
    assert (await _order(app_ctx, order["id"])).status == "refunded"
    types = [json.loads(r.content)["type"] for r in consumer_sink.received]
    assert types == ["payment.approved", "payment.partially_refunded", "payment.refunded"]


async def test_missed_webhook_is_recovered_and_expired_orders_are_cancelled(app_ctx, mp, consumer_sink):
    from datetime import timedelta

    from app import services
    from app.db import utcnow

    paid = await _create(app_ctx, "ERP-ORD-000105")
    unpaid = await _create(app_ctx, "ERP-ORD-000106")
    mp.add_payment(f"{paid['id']}-1", "290.00")            # nunca llegó el webhook
    async with app_ctx["db"].sessionmaker() as s:
        for oid in (paid["id"], unpaid["id"]):
            o = (await s.execute(select(PaymentOrder).where(PaymentOrder.id == oid))).scalar_one()
            o.expires_at = utcnow() - timedelta(minutes=1)
            await services.enqueue(s, "check_order", oid, {})
        await s.commit()
    await app_ctx["drain"]()
    assert (await _order(app_ctx, paid["id"])).status == "approved"
    assert (await _order(app_ctx, unpaid["id"])).status == "cancelled"


async def test_consumer_down_is_retried_with_backoff(app_ctx, mp, consumer_sink):
    order = await _create(app_ctx, "ERP-ORD-000107")
    pid = mp.add_payment(f"{order['id']}-1", "290.00")
    consumer_sink.fail = True
    await _webhook(app_ctx, pid, "req-8")
    await app_ctx["drain"]()
    async with app_ctx["db"].sessionmaker() as s:
        notify = (await s.execute(select(OutboxItem).where(OutboxItem.kind == "notify_consumer"))).scalar_one()
    assert notify.status == "pending" and notify.attempts == 1 and "HTTP 500" in notify.last_error
    assert (await _order(app_ctx, order["id"])).status == "approved", "el pago no depende del consumidor"


async def test_return_page_never_changes_state(app_ctx, mp):
    order = await _create(app_ctx, "ERP-ORD-000108")
    r = await app_ctx["client"].get(f"/retorno/{order['id']}?status=approved&payment_id=999999")
    assert r.status_code == 200 and "Verificando" in r.text
    assert (await _order(app_ctx, order["id"])).status == "pending"
