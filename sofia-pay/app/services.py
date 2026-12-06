"""Lógica de SOFIA PAY. El webhook solo registra; todo cambio de estado pasa por apply_transaction, que siempre
parte de datos leídos de la API oficial de Mercado Pago (nunca del navegador ni del cuerpo del webhook)."""
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, secret
from app.db import aware, utcnow
from app.models import (AuditLog, ConsumerApp, OutboxItem, PaymentAccount, PaymentAttempt, PaymentEvent,
                        PaymentOrder, Refund, Transaction)
from app.providers import CheckoutRequest, PaymentProviderInterface, ProviderTransaction
from app.split import calculate_application_fee
from app.state import EVENT_FOR_STATUS, can_transition, map_provider_status, order_status_from_transaction
from sofia_common.ids import new_id

_logger = logging.getLogger("sofia.pay")


class ConflictError(Exception):
    """Idempotencia o regla de negocio violada (HTTP 409)."""


class ValidationProblem(Exception):
    """Datos válidos en forma pero no aceptables (HTTP 422)."""


# --- utilidades ---------------------------------------------------------------------------------------------------
def request_fingerprint(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


async def audit(session: AsyncSession, actor: str, action: str, entity: str, entity_id: str,
                before: dict | None = None, after: dict | None = None, ip: str | None = None) -> None:
    session.add(AuditLog(actor=actor, action=action, entity=entity, entity_id=entity_id, before=before, after=after, ip=ip))


async def enqueue(session: AsyncSession, kind: str, order_id: str | None, payload: dict, delay_seconds: int = 0) -> None:
    session.add(OutboxItem(kind=kind, payment_order_id=order_id, payload=payload,
                           next_attempt_at=utcnow() + timedelta(seconds=delay_seconds)))


async def has_pending_job(session: AsyncSession, kind: str, order_id: str, payload_key: str | None = None,
                          payload_value: str | None = None) -> bool:
    rows = (await session.execute(select(OutboxItem).where(
        OutboxItem.kind == kind, OutboxItem.payment_order_id == order_id, OutboxItem.status == "pending"))).scalars()
    return any(payload_key is None or str(item.payload.get(payload_key)) == str(payload_value) for item in rows)


async def emit_event(session: AsyncSession, order: PaymentOrder, event_type: str, data: dict) -> PaymentEvent:
    """Evento de dominio + entrega a la consumer_app, en la misma transacción que el cambio de estado (ADR-019)."""
    event = PaymentEvent(id=new_id("evt"), payment_order_id=order.id, type=event_type, data={
        "payment_order_id": order.id, "consumer_order_ref": order.consumer_order_ref, **data})
    session.add(event)
    await enqueue(session, "notify_consumer", order.id, {"event_id": event.id})
    return event


def money_str(value: Decimal) -> str:
    return f"{value:.2f}"


# --- creación de órdenes ------------------------------------------------------------------------------------------
@dataclass
class OrderInput:
    consumer_order_ref: str
    product_code: str
    organization_ref: str
    concept: str
    currency: str
    amount: Decimal
    return_url: str
    customer_ref: str | None = None
    payer_email: str | None = None
    expires_in_minutes: int = 1440
    correlation_id: str | None = None


async def _default_account(session: AsyncSession, settings: Settings) -> PaymentAccount:
    account = (await session.execute(select(PaymentAccount).where(
        PaymentAccount.environment == settings.MP_ENVIRONMENT, PaymentAccount.is_default.is_(True)))).scalar_one_or_none()
    if account is None:
        raise ValidationProblem("No hay cuenta de pago por defecto configurada para este entorno")
    return account


def _check_return_url(consumer: ConsumerApp, url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in [h.lower() for h in consumer.allowed_return_hosts or []]:
        raise ValidationProblem("return_url debe ser https y pertenecer a un dominio autorizado del producto")


async def create_order(session: AsyncSession, consumer: ConsumerApp, idempotency_key: str, data: OrderInput,
                       raw_body: dict, settings: Settings) -> tuple[PaymentOrder, bool]:
    """Devuelve (orden, creada). Misma clave + mismo cuerpo → la misma orden. Otra variante → ConflictError."""
    fingerprint = request_fingerprint(raw_body)
    existing = (await session.execute(select(PaymentOrder).where(
        PaymentOrder.consumer_app_id == consumer.id, PaymentOrder.idempotency_key == idempotency_key))).scalar_one_or_none()
    if existing:
        if existing.request_sha256 != fingerprint:
            raise ConflictError("Idempotency-Key reutilizada con un cuerpo distinto")
        return existing, False
    same_ref = (await session.execute(select(PaymentOrder.id).where(
        PaymentOrder.consumer_app_id == consumer.id,
        PaymentOrder.consumer_order_ref == data.consumer_order_ref))).scalar_one_or_none()
    if same_ref:
        raise ConflictError(f"consumer_order_ref ya tiene la orden {same_ref}")
    if data.currency != "PEN":
        raise ValidationProblem("Moneda no habilitada")
    if data.amount <= 0:
        raise ValidationProblem("El importe debe ser mayor que cero")
    _check_return_url(consumer, data.return_url)

    if consumer.payment_account_id:
        account = await session.get(PaymentAccount, consumer.payment_account_id)
        if account is None:
            account = await _default_account(session, settings)
    else:
        account = await _default_account(session, settings)

    # Split 1:1 solo aplica cuando el negocio tiene split_enabled y cuenta OAuth propia (distinta al integrador)
    is_third_party_oauth = bool(
        account.oauth_access_token_enc
        and (not settings.MP_COLLECTOR_ID or account.oauth_user_id != settings.MP_COLLECTOR_ID)
    )
    planned_fee = (
        calculate_application_fee(
            data.amount,
            split_enabled=bool(getattr(consumer, "split_enabled", False)),
            fee_mode=getattr(consumer, "fee_mode", "none") or "none",
            fee_percent=getattr(consumer, "fee_percent", None),
            fee_fixed=getattr(consumer, "fee_fixed", None),
            fee_min=getattr(consumer, "fee_min", None),
            fee_max=getattr(consumer, "fee_max", None),
        )
        if is_third_party_oauth
        else Decimal("0.00")
    )

    expires_at = utcnow() + timedelta(minutes=data.expires_in_minutes)
    order = PaymentOrder(
        id=new_id("po"), consumer_app_id=consumer.id, consumer_order_ref=data.consumer_order_ref,
        idempotency_key=idempotency_key, request_sha256=fingerprint, product_code=data.product_code,
        organization_ref=data.organization_ref, customer_ref=data.customer_ref, payer_email=data.payer_email,
        concept=data.concept, currency=data.currency, amount=data.amount, amount_refunded=Decimal("0.00"),
        application_fee_planned=planned_fee if planned_fee > Decimal("0.00") else None,
        status="pending", payment_account_id=account.id, return_url=data.return_url,
        correlation_id=data.correlation_id, expires_at=expires_at)
    session.add(order)
    await session.flush()      # la orden antes que su intento (clave foránea en PostgreSQL)
    session.add(PaymentAttempt(payment_order_id=order.id, seq=1, external_reference=f"{order.id}-1",
                               expires_at=expires_at))
    await audit(session, f"consumer:{consumer.code}", "order.created", "payment_order", order.id,
                after={"amount": money_str(data.amount), "currency": data.currency, "ref": data.consumer_order_ref})
    await session.commit()
    return order, True


async def latest_attempt(session: AsyncSession, order_id: str) -> PaymentAttempt | None:
    return (await session.execute(select(PaymentAttempt).where(PaymentAttempt.payment_order_id == order_id)
                                  .order_by(PaymentAttempt.seq.desc()).limit(1))).scalar_one_or_none()


async def ensure_checkout(session: AsyncSession, provider: PaymentProviderInterface, order: PaymentOrder,
                          settings: Settings) -> PaymentAttempt:
    """Asigna checkout hospedado SOFIA PAY (Bricks) si hay PUBLIC_KEY, o crea preferencia Checkout Pro."""
    attempt = await latest_attempt(session, order.id)
    if attempt is None:
        raise ValidationProblem("La orden no tiene intentos")
    if attempt.checkout_url or order.status not in ("pending", "rejected"):
        return attempt

    # Si la cuenta de Mercado Pago tiene PUBLIC_KEY (OAuth o env var), usar Checkout Bricks hospedado en sofiapay.app
    account = await session.get(PaymentAccount, order.payment_account_id)
    public_key = (account.oauth_public_key or secret(account.credentials_ref, "PUBLIC_KEY")) if account else ""
    mp_fee = order.application_fee_planned if (order.application_fee_planned and order.application_fee_planned > Decimal("0.00")) else None
    if account and public_key:
        # También creamos la preferencia para habilitar Dinero en cuenta (mercadoPago) dentro del Payment Brick
        if not attempt.provider_preference_id:
            try:
                session_ = await provider.create_checkout(CheckoutRequest(
                    external_reference=attempt.external_reference, concept=order.concept, currency=order.currency,
                    amount=order.amount, notification_url=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/webhooks/mercadopago",
                    return_url=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/retorno/{order.id}",
                    expires_at=aware(attempt.expires_at), payer_email=order.payer_email,
                    metadata={"payment_order_id": order.id}, marketplace_fee=mp_fee))
                attempt.provider_preference_id = session_.provider_reference
            except Exception as exc:  # noqa: BLE001
                _logger.warning("No se pudo pre-crear preferenceId para Bricks en orden %s: %s", order.id, exc)
        attempt.checkout_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/pagar/{order.id}"
        await session.commit()
        return attempt

    session_ = await provider.create_checkout(CheckoutRequest(
        external_reference=attempt.external_reference, concept=order.concept, currency=order.currency,
        amount=order.amount, notification_url=f"{settings.PUBLIC_BASE_URL}/webhooks/mercadopago",
        return_url=f"{settings.PUBLIC_BASE_URL}/retorno/{order.id}", expires_at=aware(attempt.expires_at),
        payer_email=order.payer_email, metadata={"payment_order_id": order.id}, marketplace_fee=mp_fee))
    attempt.provider_preference_id = session_.provider_reference
    attempt.checkout_url = session_.checkout_url
    await session.commit()
    return attempt


async def new_attempt(session: AsyncSession, order: PaymentOrder, minutes: int = 1440) -> PaymentAttempt:
    if order.status not in ("pending", "rejected"):
        raise ConflictError("La orden ya no admite nuevos intentos")
    last = await latest_attempt(session, order.id)
    seq = (last.seq if last else 0) + 1
    expires_at = utcnow() + timedelta(minutes=minutes)
    attempt = PaymentAttempt(payment_order_id=order.id, seq=seq, external_reference=f"{order.id}-{seq}",
                             expires_at=expires_at)
    order.expires_at = max(aware(order.expires_at), expires_at)
    session.add(attempt)
    await session.commit()
    return attempt


async def cancel_order(session: AsyncSession, order: PaymentOrder, actor: str) -> PaymentOrder:
    if order.status not in ("pending", "rejected"):
        raise ConflictError("Solo se cancelan órdenes pendientes o rechazadas")
    before = order.status
    order.status = "cancelled"
    await emit_event(session, order, "payment.cancelled", {})
    await audit(session, actor, "order.cancelled", "payment_order", order.id, {"status": before}, {"status": "cancelled"})
    await session.commit()
    return order


# --- aplicar el resultado verificado ------------------------------------------------------------------------------
async def apply_transaction(session: AsyncSession, ptx: ProviderTransaction, settings: Settings) -> str:
    """Registra la transacción leída de la API y aplica la transición de estado. Devuelve el resultado para auditoría."""
    reference = ptx.external_reference or ""
    attempt = (await session.execute(select(PaymentAttempt).where(
        PaymentAttempt.external_reference == reference))).scalar_one_or_none()
    if attempt is None:
        # Pago de la misma cuenta que no pertenece a SOFIA PAY (otras integraciones conviven, ADR-018 § 9)
        _logger.info("Pago %s con referencia ajena %r: se ignora.", ptx.provider_payment_id, reference)
        return "unknown_reference"

    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == attempt.payment_order_id)
                                   .with_for_update())).scalar_one()
    tx_status = map_provider_status(ptx.provider_status)

    problems = []
    if ptx.amount != order.amount:
        problems.append(f"importe {ptx.amount} ≠ {order.amount}")
    if ptx.currency != order.currency:
        problems.append(f"moneda {ptx.currency} ≠ {order.currency}")
    account = await session.get(PaymentAccount, order.payment_account_id)
    expected_collector = (account.oauth_user_id if account and account.oauth_user_id else settings.MP_COLLECTOR_ID)
    if expected_collector and ptx.collector_id != expected_collector:
        problems.append("cuenta receptora distinta")

    tx = (await session.execute(select(Transaction).where(
        Transaction.provider_payment_id == ptx.provider_payment_id))).scalar_one_or_none()
    if tx is None:
        tx = Transaction(payment_order_id=order.id, payment_attempt_id=attempt.id,
                         provider_payment_id=ptx.provider_payment_id)
        session.add(tx)
    tx.status = tx_status
    tx.provider_status = ptx.provider_status
    tx.status_detail = ptx.status_detail
    tx.amount = ptx.amount
    tx.amount_refunded = ptx.amount_refunded
    tx.currency = ptx.currency
    tx.fee_amount = ptx.fee_amount
    tx.mp_fee_amount = ptx.mp_fee_amount
    tx.application_fee_amount = ptx.application_fee_amount
    tx.net_amount = ptx.net_amount
    tx.payment_method = ptx.payment_method
    tx.payer_email = ptx.payer_email
    tx.approved_at = ptx.approved_at
    tx.raw_snapshot = ptx.snapshot
    tx.verified_at = utcnow()

    if problems:
        await audit(session, "system", "payment.anomaly", "payment_order", order.id,
                    after={"provider_payment_id": ptx.provider_payment_id, "problems": problems})
        _logger.error("ANOMALÍA en pago %s de la orden %s: %s. La orden no cambia de estado.",
                      ptx.provider_payment_id, order.id, "; ".join(problems))
        await session.commit()
        return "anomaly"

    # Si otra transacción de la orden ya está aprobada, un rechazo posterior de otro intento no la degrada.
    if tx_status in ("rejected", "cancelled", "pending") and order.status in ("approved", "refunded", "disputed"):
        await session.commit()
        return "ignored_older_attempt"

    new_status = order_status_from_transaction(tx_status, ptx.amount_refunded, order.amount)
    before = {"status": order.status, "amount_refunded": money_str(order.amount_refunded)}
    result = "unchanged"

    if new_status != order.status:
        if not can_transition(order.status, new_status):
            await audit(session, "system", "payment.invalid_transition", "payment_order", order.id,
                        before, {"status": new_status, "provider_payment_id": ptx.provider_payment_id})
            _logger.error("Transición no válida %s → %s en la orden %s (pago %s); revisar manualmente.",
                          order.status, new_status, order.id, ptx.provider_payment_id)
            await session.commit()
            return "invalid_transition"
        if order.status == "cancelled" and new_status == "approved":
            _logger.warning("Orden %s cancelada recibió un pago aprobado; se notifica al producto.", order.id)
        order.status = new_status
        result = f"status:{new_status}"
        data = {"amount": money_str(order.amount), "currency": order.currency,
                "provider_payment_id": ptx.provider_payment_id}
        if new_status == "approved":
            data["approved_at"] = ptx.approved_at.isoformat() if ptx.approved_at else None
        if new_status == "rejected":
            data["status_detail"] = ptx.status_detail
        if new_status == "refunded":
            data["amount_refunded"] = money_str(ptx.amount_refunded)
        await emit_event(session, order, EVENT_FOR_STATUS[new_status], data)

    if ptx.amount_refunded > order.amount_refunded:
        partial = ptx.amount_refunded < order.amount
        order.amount_refunded = ptx.amount_refunded
        if partial:
            await emit_event(session, order, "payment.partially_refunded",
                             {"amount_refunded": money_str(ptx.amount_refunded), "currency": order.currency})
            result = "partially_refunded"

    if result != "unchanged":
        await audit(session, "system", "order.status_applied", "payment_order", order.id, before,
                    {"status": order.status, "amount_refunded": money_str(order.amount_refunded),
                     "provider_payment_id": ptx.provider_payment_id})
    await session.commit()
    return result


async def verify_payment(session: AsyncSession, provider: PaymentProviderInterface, provider_payment_id: str,
                         settings: Settings) -> str:
    ptx = await provider.fetch_transaction(provider_payment_id)
    return await apply_transaction(session, ptx, settings)


async def check_order(session: AsyncSession, provider: PaymentProviderInterface, order_id: str,
                      settings: Settings) -> str:
    """Consulta a Mercado Pago los pagos de cada intento (respaldo ante webhooks perdidos) y vence la orden si toca."""
    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one()
    attempts = (await session.execute(select(PaymentAttempt).where(PaymentAttempt.payment_order_id == order_id)
                                      .order_by(PaymentAttempt.seq))).scalars().all()
    found = []
    for attempt in attempts:
        found.extend(await provider.search_by_reference(attempt.external_reference))
    # Primero los no aprobados, al final los aprobados: el estado final refleja el mejor resultado
    found.sort(key=lambda t: map_provider_status(t.provider_status) == "approved")
    result = "no_payments"
    for ptx in found:
        result = await apply_transaction(session, ptx, settings)

    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one()
    order.last_checked_at = utcnow()
    if order.status in ("pending", "rejected") and aware(order.expires_at) <= utcnow():
        order.status = "cancelled"
        await emit_event(session, order, "payment.cancelled", {"reason": "expired"})
        await audit(session, "system", "order.expired", "payment_order", order.id)
        result = "expired"
    await session.commit()
    return result


# --- reembolsos ---------------------------------------------------------------------------------------------------
async def request_refund(session: AsyncSession, provider: PaymentProviderInterface, order: PaymentOrder,
                         amount: Decimal | None, reason: str, idempotency_key: str, actor: str) -> Refund:
    scoped_key = f"{order.id}:{idempotency_key}"
    # Bloquear la orden para evitar sobre-reembolsos concurrentes (TOCTOU)
    locked_order = (await session.execute(
        select(PaymentOrder).where(PaymentOrder.id == order.id).with_for_update()
    )).scalar_one()

    existing = (await session.execute(select(Refund).where(Refund.idempotency_key == scoped_key))).scalar_one_or_none()
    if existing and (existing.provider_refund_id is not None or existing.status != "requested"):
        return existing

    if locked_order.status != "approved":
        raise ConflictError("Solo se reembolsan órdenes aprobadas")
    tx = (await session.execute(select(Transaction).where(Transaction.payment_order_id == locked_order.id,
                                                          Transaction.status == "approved")
                                .order_by(Transaction.created_at.desc()).limit(1))).scalar_one_or_none()
    if tx is None:
        raise ConflictError("La orden no tiene una transacción aprobada")

    if existing is not None:
        # Reintento con la misma Idempotency-Key tras un 502/timeout previo antes de recibir respuesta de MP
        refund = existing
        value = refund.amount
    else:
        prior_refunds = (await session.execute(
            select(Refund.amount).where(
                Refund.transaction_id == tx.id,
                Refund.status.in_(("requested", "approved")),
            )
        )).scalars().all()
        committed_refunded = max(locked_order.amount_refunded, sum(prior_refunds, Decimal("0.00")))
        refundable = locked_order.amount - committed_refunded
        value = refundable if amount is None else amount
        if value <= 0 or value > refundable:
            raise ConflictError(f"Importe a reembolsar fuera de rango (máximo {money_str(refundable)})")

        refund = Refund(transaction_id=tx.id, idempotency_key=scoped_key, amount=value, reason=reason, requested_by=actor)
        session.add(refund)
        await audit(session, actor, "refund.requested", "payment_order", locked_order.id,
                    after={"amount": money_str(value), "reason": reason})
        await session.commit()

    full = value == locked_order.amount and locked_order.amount_refunded == 0
    result = await provider.refund(tx.provider_payment_id, None if full else value, scoped_key)
    refund.provider_refund_id = result.provider_refund_id
    refund.status = result.status if result.status in ("approved", "rejected") else "requested"
    # El estado de la orden se confirma releyendo el pago en la API (nunca por la respuesta del reembolso)
    await enqueue(session, "verify_payment", locked_order.id, {"provider_payment_id": tx.provider_payment_id})
    await session.commit()
    return refund
