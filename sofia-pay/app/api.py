"""Rutas HTTP de SOFIA PAY."""
import hashlib
import html
import json
import logging
import secrets
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import services
from app.auth import authenticate, require_scope
from app.checkout_bricks import render_checkout_page
from app.config import secret
from app.docs_portal import DOCS_HTML
from app.landing import LANDING_HTML
from app.models import ConsumerApp, PaymentAccount, PaymentOrder, PaymentProvider, Transaction, WebhookEvent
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
            mp_fee_amount=money(t.mp_fee_amount) if t.mp_fee_amount is not None else None,
            application_fee_amount=money(t.application_fee_amount) if t.application_fee_amount is not None else None,
            net_amount=money(t.net_amount) if t.net_amount is not None else None,
            payment_method=t.payment_method, approved_at=t.approved_at) for t in txs],
        created_at=order.created_at, updated_at=order.updated_at)


async def _own_order(session: AsyncSession, consumer: ConsumerApp, order_id: str) -> PaymentOrder:
    order = (await session.execute(select(PaymentOrder).where(
        PaymentOrder.id == order_id, PaymentOrder.consumer_app_id == consumer.id))).scalar_one_or_none()
    if order is None:   # una orden de otro producto responde igual que una inexistente
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Orden no encontrada")
    return order


async def _provider_for_order(st, session: AsyncSession, order: PaymentOrder):
    account = await session.get(PaymentAccount, order.payment_account_id)
    if account and account.oauth_access_token_enc and getattr(st, "http", None) is not None:
        from app.oauth_mp import ensure_fresh_oauth_token
        await ensure_fresh_oauth_token(session, account, st.settings, st.http)
    if hasattr(st.registry, "for_order"):
        return await st.registry.for_order(session, order, st.settings)
    return await st.registry.default(session, st.settings)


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
        provider = await _provider_for_order(st, session, order)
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
        provider = await _provider_for_order(st, session, order)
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
        wh_payload = {"provider_payment_id": check.resource_id}
        mp_user_id = str(body.get("user_id") or "").strip()
        if mp_user_id:
            wh_payload["mp_user_id"] = mp_user_id
        await services.enqueue(session, "verify_payment", None, wh_payload)
        event.result = "queued"
    else:
        event.result = "ignored_topic"
    await session.commit()
    return Response(status_code=200)


_REJECTION_MESSAGES = {
    "cc_rejected_bad_filled_card_number": "Revisa el número de tu tarjeta e intenta nuevamente.",
    "cc_rejected_bad_filled_date": "Revisa la fecha de vencimiento de tu tarjeta.",
    "cc_rejected_bad_filled_security_code": "Revisa el código de seguridad (CVV) de tu tarjeta.",
    "cc_rejected_bad_filled_other": "Revisa los datos ingresados e intenta nuevamente.",
    "cc_rejected_insufficient_amount": "Tu tarjeta no cuenta con fondos suficientes.",
    "cc_rejected_call_for_authorize": "Tu banco requiere que autorices este pago antes de reintentar.",
    "cc_rejected_card_disabled": "Tu tarjeta no está habilitada para compras por internet.",
    "cc_rejected_max_attempts": "Llegaste al límite de intentos con esta tarjeta. Prueba con otra.",
    "cc_rejected_high_risk": "El pago fue rechazado por validación de seguridad. Prueba con otro medio.",
}


@router.get("/pagar/{order_id}", response_class=HTMLResponse, include_in_schema=False)
async def hosted_checkout_page(order_id: str, session: AsyncSession = Depends(get_session)):
    """Checkout hospedado de SOFIA PAY con Mercado Pago Payment Brick (PCI SAQ-A)."""
    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one_or_none()
    if order is None:
        return HTMLResponse(_page("Orden no encontrada", "No encontramos esta orden de pago.", None), status_code=404)
    if order.status in ("approved", "cancelled", "refunded"):
        return RedirectResponse(order.return_url, status_code=303)
    account = await session.get(PaymentAccount, order.payment_account_id)
    public_key = (account.oauth_public_key or secret(account.credentials_ref, "PUBLIC_KEY")) if account else ""
    if not public_key:
        return HTMLResponse(
            _page("Checkout no disponible", "La pasarela de pago no está configurada para este comercio.", order.return_url),
            status_code=503,
        )
    attempt = await services.latest_attempt(session, order.id)
    pref_id = attempt.provider_preference_id if attempt else None
    return HTMLResponse(render_checkout_page(order, public_key, account.environment, preference_id=pref_id))


@router.post("/pagar/{order_id}/process", include_in_schema=False)
async def hosted_checkout_process(order_id: str, request: Request, session: AsyncSession = Depends(get_session)):
    """Procesa el token enviado por Mercado Pago Payment Brick forzando el monto real desde la BD."""
    st = _state(request)
    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == order_id))).scalar_one_or_none()
    if order is None:
        return JSONResponse({"detail": "Orden de pago no encontrada."}, status_code=404)
    if order.status not in ("pending", "rejected"):
        return JSONResponse({"detail": "Esta orden ya fue procesada.", "redirect_url": order.return_url}, status_code=409)
    attempt = await services.latest_attempt(session, order.id)
    if attempt is None:
        return JSONResponse({"detail": "No existe un intento de pago activo para esta orden."}, status_code=400)

    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"detail": "Solicitud inválida."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"detail": "Solicitud inválida."}, status_code=400)

    payment_method_id = str(body.get("payment_method_id") or "").strip()
    if not payment_method_id:
        return JSONResponse({"detail": "Selecciona un medio de pago válido."}, status_code=422)

    raw_payer = body.get("payer") if isinstance(body.get("payer"), dict) else {}
    payer_email = str(raw_payer.get("email") or order.payer_email or "").strip()
    if not payer_email:
        return JSONResponse({"detail": "Ingresa un correo electrónico válido para el comprobante."}, status_code=422)

    payer: dict = {"email": payer_email}
    raw_id = raw_payer.get("identification")
    if isinstance(raw_id, dict) and raw_id.get("type") and raw_id.get("number"):
        payer["identification"] = {
            "type": str(raw_id["type"]).strip(),
            "number": str(raw_id["number"]).strip(),
        }

    # Monto, concepto, referencia y webhook SIEMPRE autoritativos desde el servidor (nunca del navegador)
    mp_payload: dict = {
        "transaction_amount": float(order.amount),
        "description": (order.concept or "Pago SOFIA PAY")[:250],
        "payment_method_id": payment_method_id,
        "external_reference": attempt.external_reference,
        "notification_url": f"{st.settings.PUBLIC_BASE_URL.rstrip('/')}/webhooks/mercadopago",
        "payer": payer,
        "metadata": {"payment_order_id": order.id},
    }
    if body.get("token"):
        mp_payload["token"] = str(body["token"]).strip()
    if body.get("issuer_id"):
        mp_payload["issuer_id"] = str(body["issuer_id"]).strip()
    if body.get("installments") is not None:
        try:
            mp_payload["installments"] = max(1, min(12, int(body["installments"])))
        except (TypeError, ValueError):
            mp_payload["installments"] = 1

    # Split 1:1 (Marketplace): inyecta application_fee solo si la orden tiene comisión planificada en cuenta OAuth de tercero
    if order.application_fee_planned and order.application_fee_planned > Decimal("0.00"):
        account = await session.get(PaymentAccount, order.payment_account_id)
        if (
            account
            and account.oauth_access_token_enc
            and (not st.settings.MP_COLLECTOR_ID or account.oauth_user_id != st.settings.MP_COLLECTOR_ID)
        ):
            mp_payload["application_fee"] = float(order.application_fee_planned)

    provider = await _provider_for_order(st, session, order)
    if not hasattr(provider, "create_payment"):
        return JSONResponse({"detail": "La pasarela activa no soporta pagos directos con Bricks."}, status_code=501)

    try:
        ptx = await provider.create_payment(
            mp_payload,
            idempotency_key=f"brick-{attempt.external_reference}-{secrets.token_hex(6)}",
        )
    except ProviderError as exc:
        _logger.warning("Pago Brick falló para orden %s: %s", order.id, exc)
        return JSONResponse({"detail": "No pudimos procesar tu pago con Mercado Pago. Intenta nuevamente."}, status_code=502)

    return_url = order.return_url
    await services.apply_transaction(session, ptx, st.settings)

    mp_status = (ptx.provider_status or "").lower()
    if mp_status == "approved":
        return JSONResponse({
            "status": "approved",
            "status_detail": ptx.status_detail,
            "payment_id": ptx.provider_payment_id,
            "redirect_url": return_url,
        })
    if mp_status in ("pending", "in_process", "authorized"):
        return JSONResponse({
            "status": mp_status,
            "status_detail": ptx.status_detail,
            "payment_id": ptx.provider_payment_id,
            "redirect_url": f"/retorno/{order.id}?payment_id={ptx.provider_payment_id}",
        })

    msg = _REJECTION_MESSAGES.get(
        ptx.status_detail or "",
        "El pago fue rechazado por tu entidad financiera. Puedes intentar con otra tarjeta o medio de pago.",
    )
    return JSONResponse({
        "status": mp_status or "rejected",
        "status_detail": ptx.status_detail,
        "payment_id": ptx.provider_payment_id,
        "message": msg,
    })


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


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def landing_page():
    """Portada comercial pública de SOFIA PAY."""
    return HTMLResponse(LANDING_HTML)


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
