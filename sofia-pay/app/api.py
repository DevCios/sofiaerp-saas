"""Rutas HTTP de SOFIA PAY."""
import hashlib
import html
import json
import logging
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import services
from app.auth import authenticate, require_scope
from app.docs_portal import DOCS_HTML
from app.models import ConsumerApp, PaymentOrder, PaymentProvider, Transaction, WebhookEvent
from app.providers import ProviderError
from app.schemas import PaymentOrderCreate, PaymentOrderOut, RefundCreate, RefundOut, TransactionOut

_logger = logging.getLogger("sofia.pay.api")
router = APIRouter()


def _state(request: Request):
    return request.app.state


async def get_session(request: Request):
    async with _state(request).db.sessionmaker() as session:
        yield session


async def get_consumer(request: Request, session: AsyncSession = Depends(get_session)) -> ConsumerApp:
    return await authenticate(request, session)


def problem(status_code: int, title: str, detail: str = "") -> JSONResponse:
    return JSONResponse({"type": "about:blank", "title": title, "status": status_code, "detail": detail},
                        status_code=status_code, media_type="application/problem+json")


def _idem(key: str | None) -> str:
    if not key or not 8 <= len(key) <= 128:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Falta Idempotency-Key (8–128 caracteres)")
    return key


async def _order_out(session: AsyncSession, order: PaymentOrder) -> PaymentOrderOut:
    attempt = await services.latest_attempt(session, order.id)
    txs = (await session.execute(select(Transaction).where(Transaction.payment_order_id == order.id)
                                 .order_by(Transaction.created_at))).scalars().all()
    money = services.money_str
    return PaymentOrderOut(
        id=order.id, status=order.status, consumer_order_ref=order.consumer_order_ref,
        product_code=order.product_code, organization_ref=order.organization_ref, concept=order.concept,
        currency=order.currency, amount=money(order.amount), amount_refunded=money(order.amount_refunded),
        checkout_url=attempt.checkout_url if attempt and order.status in ("pending", "rejected") else None,
        expires_at=order.expires_at, transactions=[TransactionOut(
            id=t.id, provider_payment_id=t.provider_payment_id, status=t.status, status_detail=t.status_detail,
            amount=money(t.amount), amount_refunded=money(t.amount_refunded),
            fee_amount=money(t.fee_amount) if t.fee_amount is not None else None,
            net_amount=money(t.net_amount) if t.net_amount is not None else None,
            payment_method=t.payment_method, approved_at=t.approved_at) for t in txs],
        created_at=order.created_at, updated_at=order.updated_at)


async def _own_order(session: AsyncSession, consumer: ConsumerApp, order_id: str) -> PaymentOrder:
    order = (await session.execute(select(PaymentOrder).where(
        PaymentOrder.id == order_id, PaymentOrder.consumer_app_id == consumer.id))).scalar_one_or_none()
    if order is None:   # una orden de otro producto responde igual que una inexistente
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Orden no encontrada")
    return order


@router.post("/v1/payment-orders", status_code=201, response_model=PaymentOrderOut)
async def create_payment_order(body: PaymentOrderCreate, request: Request,
                               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                               session: AsyncSession = Depends(get_session),
                               consumer: ConsumerApp = Depends(get_consumer)):
    require_scope(consumer, "orders:write")
    key = _idem(idempotency_key)
    st = _state(request)
    data = services.OrderInput(
        consumer_order_ref=body.consumer_order_ref, product_code=body.product_code,
        organization_ref=body.organization_ref, customer_ref=body.customer_ref,
        payer_email=str(body.payer_email) if body.payer_email else None, concept=body.concept,
        currency=body.currency, amount=Decimal(body.amount), return_url=body.return_url,
        expires_in_minutes=body.expires_in_minutes, correlation_id=body.correlation_id)
    try:
        order, _ = await services.create_order(session, consumer, key, data, body.model_dump(mode="json"), st.settings)
    except services.ConflictError as exc:
        return problem(409, "Conflicto", str(exc))
    except services.ValidationProblem as exc:
        return problem(422, "Datos no aceptados", str(exc))
    except IntegrityError:
        await session.rollback()
        return problem(409, "Conflicto", "Solicitud concurrente con la misma referencia; reintentar")
    try:
        provider = await st.registry.default(session, st.settings)
        await services.ensure_checkout(session, provider, order, st.settings)
    except ProviderError as exc:
        _logger.warning("No se pudo crear el checkout de %s: %s", order.id, exc)
        return _provider_problem(exc)
    return await _order_out(session, order)


def _provider_problem(exc: ProviderError) -> JSONResponse:
    if exc.status_code in (401, 403):
        # Error de configuración del servicio, no del producto consumidor: no se exponen detalles de la cuenta
        return problem(502, "Pasarela no configurada", "Mercado Pago rechazó las credenciales del servicio de pagos")
    return problem(502, "Mercado Pago no disponible", "Reintentar con la misma Idempotency-Key")


@router.get("/v1/payment-orders/{order_id}", response_model=PaymentOrderOut)
async def get_payment_order(order_id: str, session: AsyncSession = Depends(get_session),
                            consumer: ConsumerApp = Depends(get_consumer)):
    return await _order_out(session, await _own_order(session, consumer, order_id))


@router.post("/v1/payment-orders/{order_id}/attempts", status_code=201, response_model=PaymentOrderOut)
async def create_attempt(order_id: str, request: Request,
                         idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                         session: AsyncSession = Depends(get_session),
                         consumer: ConsumerApp = Depends(get_consumer)):
    require_scope(consumer, "orders:write")
    _idem(idempotency_key)
    st = _state(request)
    order = await _own_order(session, consumer, order_id)
    attempt = await services.latest_attempt(session, order.id)
    try:
        # Si el último intento aún no tiene checkout (fallo previo) se reutiliza en vez de crear otro
        if attempt is None or attempt.checkout_url:
            await services.new_attempt(session, order)
        provider = await st.registry.default(session, st.settings)
        await services.ensure_checkout(session, provider, order, st.settings)
    except services.ConflictError as exc:
        return problem(409, "Conflicto", str(exc))
    except ProviderError as exc:
        return _provider_problem(exc)
    return await _order_out(session, order)


@router.post("/v1/payment-orders/{order_id}/cancel", response_model=PaymentOrderOut)
async def cancel(order_id: str, session: AsyncSession = Depends(get_session),
                 consumer: ConsumerApp = Depends(get_consumer)):
    require_scope(consumer, "orders:write")
    order = await _own_order(session, consumer, order_id)
    try:
        await services.cancel_order(session, order, f"consumer:{consumer.code}")
    except services.ConflictError as exc:
        return problem(409, "Conflicto", str(exc))
    return await _order_out(session, order)


@router.post("/v1/payment-orders/{order_id}/refunds", status_code=201, response_model=RefundOut)
async def refund(order_id: str, body: RefundCreate, request: Request,
                 idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                 session: AsyncSession = Depends(get_session), consumer: ConsumerApp = Depends(get_consumer)):
    require_scope(consumer, "refunds:write")
    key = _idem(idempotency_key)
    st = _state(request)
    order = await _own_order(session, consumer, order_id)
    try:
        provider = await st.registry.default(session, st.settings)
        result = await services.request_refund(session, provider, order, Decimal(body.amount) if body.amount else None,
                                               body.reason, key, f"consumer:{consumer.code}")
    except services.ConflictError as exc:
        return problem(409, "Conflicto", str(exc))
    except ProviderError as exc:
        _logger.warning("Error de proveedor al reembolsar %s: %s", order.id, exc)
        return _provider_problem(exc)
    return RefundOut(id=result.id, payment_order_id=order.id, amount=services.money_str(result.amount),
                     status=result.status, created_at=result.created_at)


@router.post("/webhooks/mercadopago")
async def mercadopago_webhook(request: Request, session: AsyncSession = Depends(get_session)):
    """Solo valida, registra y encola. Responde rápido: Mercado Pago reintenta si tardamos."""
    st = _state(request)
    raw = await request.body()
    try:
        body = json.loads(raw) if raw else {}
        if not isinstance(body, dict):
            body = {}
    except ValueError:
        body = {}
    provider = await st.registry.default(session, st.settings)
    check = provider.verify_webhook(request.headers, request.query_params, body)
    if not check.valid:
        _logger.warning("Webhook de Mercado Pago rechazado: %s (request-id=%s)", check.reason, check.request_id)
        return Response(status_code=401)
    provider_row = (await session.execute(select(PaymentProvider).where(PaymentProvider.code == "mercadopago"))).scalar_one()
    event = WebhookEvent(provider_id=provider_row.id, request_id=check.request_id or hashlib.sha256(raw).hexdigest(),
                         topic=check.topic, resource_id=check.resource_id, signature_valid=True,
                         payload_sha256=hashlib.sha256(raw).hexdigest())
    session.add(event)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return Response(status_code=200)       # ya recibido: idempotente
    if check.topic == "payment" and check.resource_id and check.resource_id.isdigit():
        await services.enqueue(session, "verify_payment", None, {"provider_payment_id": check.resource_id})
        event.result = "queued"
    else:
        event.result = "ignored_topic"
    await session.commit()
    return Response(status_code=200)


@router.get("/retorno/{order_id}", response_class=HTMLResponse)
async def return_page(order_id: str, request: Request, session: AsyncSession = Depends(get_session)):
    """Página a la que vuelve el comprador. SOLO informa; puede adelantar una verificación por API."""
    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one_or_none()
    if order is None:
        return HTMLResponse(_page("Orden no encontrada", "No encontramos esta orden de pago.", None), status_code=404)
    payment_id = request.query_params.get("payment_id") or request.query_params.get("collection_id") or ""
    if order.status in ("pending", "rejected") and payment_id.isdigit() and not await services.has_pending_job(
            session, "verify_payment", order.id, "provider_payment_id", payment_id):
        await services.enqueue(session, "verify_payment", order.id, {"provider_payment_id": payment_id})
        await session.commit()
    if order.status == "pending":
        return HTMLResponse(_page("Verificando tu pago…", "Estamos confirmando tu pago con Mercado Pago. "
                                  "Esta página se actualiza sola.", order.return_url, refresh=True))
    return RedirectResponse(order.return_url, status_code=303)


def _page(title: str, message: str, back_url: str | None, refresh: bool = False) -> str:
    meta = '<meta http-equiv="refresh" content="4">' if refresh else ""
    link = f'<p><a href="{html.escape(back_url, quote=True)}">Volver</a></p>' if back_url else ""
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">{meta}'
            f"<title>{html.escape(title)}</title><style>body{{font-family:system-ui,sans-serif;background:#F6F7F9;"
            f"color:#1F2937;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}"
            f"main{{background:#fff;border:1px solid #E2E5EC;border-radius:12px;padding:32px;max-width:420px;"
            f"margin:16px}}a{{color:#017E84;font-weight:600}}</style></head><body><main>"
            f"<h1 style=\"font-size:20px\">{html.escape(title)}</h1><p>{html.escape(message)}</p>{link}"
            f"</main></body></html>")


@router.get("/docs", response_class=HTMLResponse, include_in_schema=False)
async def developer_docs():
    """Portal de documentación pública de solo lectura (Odoo 20 Design System)."""
    return HTMLResponse(DOCS_HTML)


@router.get("/health")
async def health(session: AsyncSession = Depends(get_session)):
    try:
        await session.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "degraded"}, status_code=503)
    return {"status": "ok"}
