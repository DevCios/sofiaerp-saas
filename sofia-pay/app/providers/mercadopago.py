"""MercadoPagoProvider: Checkout Pro, verificación de webhooks y consultas a la API oficial.

Adapta la lógica probada en producción del billing del gateway (verificación de importe, moneda y referencia) y la
validación x-signature de las integraciones actuales, en un solo lugar (ADR-018).
"""
import hashlib
import hmac
import logging
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Mapping

import httpx

from app.providers.base import (CheckoutRequest, CheckoutSession, ProviderError, ProviderRefund,
                                ProviderTransaction, WebhookCheck)

_logger = logging.getLogger("sofia.pay.mercadopago")
CENT = Decimal("0.01")

# Campos que se guardan de la respuesta de la API: nunca datos de tarjeta ni documentos del pagador.
_SNAPSHOT_KEYS = ("id", "status", "status_detail", "external_reference", "transaction_amount",
                  "transaction_amount_refunded", "currency_id", "payment_method_id", "payment_type_id",
                  "date_created", "date_approved", "date_last_updated", "collector_id", "installments",
                  "live_mode", "operation_type")


def _money(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(CENT)
    except (InvalidOperation, ValueError):
        return None


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class MercadoPagoProvider:
    code = "mercadopago"

    def __init__(self, access_token: str, webhook_secret: str, api_base: str = "https://api.mercadopago.com",
                 max_skew_seconds: int = 300, timeout: float = 15.0, transport: httpx.AsyncBaseTransport | None = None):
        if not access_token:
            raise ValueError("Falta el access token de Mercado Pago")
        self._token = access_token
        self._webhook_secret = webhook_secret
        self._max_skew = max_skew_seconds
        self._client = httpx.AsyncClient(base_url=api_base, timeout=timeout, transport=transport,
                                         headers={"Authorization": f"Bearer {access_token}"})

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        try:
            resp = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Mercado Pago no respondió: {type(exc).__name__}") from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise ProviderError(f"Mercado Pago HTTP {resp.status_code}", status_code=resp.status_code)
        if resp.status_code >= 400:
            # 4xx no se arregla reintentando (credenciales, datos inválidos, pago inexistente)
            _logger.warning("Mercado Pago %s %s → HTTP %s", method, path, resp.status_code)
            raise ProviderError(f"Mercado Pago HTTP {resp.status_code}", retryable=False, status_code=resp.status_code)
        return resp.json()

    # --- Checkout Pro -------------------------------------------------------------------------------------------
    async def create_checkout(self, request: CheckoutRequest) -> CheckoutSession:
        body = {
            "items": [{
                "id": request.external_reference,
                "title": request.concept[:250],
                "quantity": 1,
                "currency_id": request.currency,
                "unit_price": float(request.amount),
            }],
            "external_reference": request.external_reference,
            "expires": True,
            "expiration_date_to": request.expires_at.isoformat(timespec="milliseconds"),
            "statement_descriptor": "SOFIA",
            "metadata": request.metadata,
        }
        # Mercado Pago solo puede llamar y redirigir a URLs públicas https. En un entorno local (sandbox en la PC)
        # se omiten: el pago se confirma con la consulta de respaldo por external_reference (outbox check_order).
        if request.notification_url.startswith("https://"):
            body["notification_url"] = request.notification_url
        if request.return_url.startswith("https://"):
            body["back_urls"] = {"success": request.return_url, "pending": request.return_url,
                                 "failure": request.return_url}
            body["auto_return"] = "approved"
        if request.payer_email:
            body["payer"] = {"email": request.payer_email}
        if request.marketplace_fee and request.marketplace_fee > Decimal("0.00"):
            body["marketplace_fee"] = float(request.marketplace_fee)
        data = await self._request("POST", "/checkout/preferences", json=body,
                                   headers={"X-Idempotency-Key": request.external_reference})
        url = data.get("init_point") or data.get("sandbox_init_point")
        if not data.get("id") or not url:
            raise ProviderError("Respuesta de preferencia incompleta", retryable=False)
        return CheckoutSession(provider_reference=str(data["id"]), checkout_url=url)

    # --- Webhooks -----------------------------------------------------------------------------------------------
    def verify_webhook(self, headers: Mapping[str, str], query: Mapping[str, str], body: dict,
                       now: float | None = None) -> WebhookCheck:
        """Firma x-signature de Mercado Pago: HMAC-SHA256(secreto, "id:<data.id>;request-id:<x-request-id>;ts:<ts>;")."""
        lower = {k.lower(): v for k, v in headers.items()}
        request_id = lower.get("x-request-id")
        raw_action = body.get("action")
        action_prefix = raw_action.split(".")[0] if isinstance(raw_action, str) and raw_action else None
        raw_type = body.get("type")
        body_type = raw_type if isinstance(raw_type, str) and raw_type else None
        topic = query.get("type") or query.get("topic") or body_type or action_prefix or None
        raw_data = body.get("data")
        data_id = raw_data.get("id") if isinstance(raw_data, dict) else None
        resource_id = query.get("data.id") or (str(data_id) if data_id is not None else "") or None
        if not self._webhook_secret:
            return WebhookCheck(False, request_id, topic, resource_id, "secreto de webhook no configurado")

        parts = {}
        for item in (lower.get("x-signature") or "").split(","):
            if "=" in item:
                key, value = item.split("=", 1)
                parts[key.strip()] = value.strip()
        ts, v1 = parts.get("ts"), parts.get("v1")
        if not ts or not v1:
            return WebhookCheck(False, request_id, topic, resource_id, "x-signature incompleta")
        try:
            ts_seconds = int(ts) / (1000 if len(ts) >= 13 else 1)   # Mercado Pago puede enviar segundos o milisegundos
        except ValueError:
            return WebhookCheck(False, request_id, topic, resource_id, "ts inválido")
        if abs((now if now is not None else time.time()) - ts_seconds) > self._max_skew:
            return WebhookCheck(False, request_id, topic, resource_id, "firma vencida")

        manifest = ""
        if resource_id:
            rid = resource_id.lower() if resource_id.isalnum() else resource_id
            manifest += f"id:{rid};"
        if request_id:
            manifest += f"request-id:{request_id};"
        manifest += f"ts:{ts};"
        expected = hmac.new(self._webhook_secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, v1):
            return WebhookCheck(False, request_id, topic, resource_id, "firma inválida")
        return WebhookCheck(True, request_id, topic, resource_id)

    # --- Consultas ----------------------------------------------------------------------------------------------
    def _to_transaction(self, data: dict) -> ProviderTransaction:
        fee_items = data.get("fee_details") or []
        fee_total = Decimal("0")
        mp_fee = Decimal("0")
        app_fee = Decimal("0")
        has_mp_fee = False
        has_app_fee = False
        for f in fee_items:
            amt = _money(f.get("amount")) or Decimal("0")
            fee_total += amt
            if (f.get("type") or "").strip().lower() == "application_fee":
                app_fee += amt
                has_app_fee = True
            else:
                mp_fee += amt
                has_mp_fee = True
        details = data.get("transaction_details") or {}
        return ProviderTransaction(
            provider_payment_id=str(data["id"]),
            provider_status=str(data.get("status") or ""),
            status_detail=data.get("status_detail"),
            external_reference=data.get("external_reference"),
            amount=_money(data.get("transaction_amount")) or Decimal("0.00"),
            amount_refunded=_money(data.get("transaction_amount_refunded")) or Decimal("0.00"),
            currency=str(data.get("currency_id") or "").upper(),
            fee_amount=fee_total.quantize(CENT) if fee_items else None,
            net_amount=_money(details.get("net_received_amount")),
            payment_method=data.get("payment_method_id"),
            payer_email=(data.get("payer") or {}).get("email"),
            collector_id=str(data["collector_id"]) if data.get("collector_id") is not None else None,
            approved_at=_parse_dt(data.get("date_approved")),
            snapshot={k: data.get(k) for k in _SNAPSHOT_KEYS if k in data},
            mp_fee_amount=mp_fee.quantize(CENT) if has_mp_fee else None,
            application_fee_amount=app_fee.quantize(CENT) if has_app_fee else None,
        )

    async def fetch_transaction(self, provider_payment_id: str) -> ProviderTransaction:
        if not str(provider_payment_id).isdigit():
            raise ProviderError("Identificador de pago inválido", retryable=False)
        return self._to_transaction(await self._request("GET", f"/v1/payments/{provider_payment_id}"))

    async def search_by_reference(self, external_reference: str) -> list[ProviderTransaction]:
        data = await self._request("GET", "/v1/payments/search", params={
            "external_reference": external_reference, "sort": "date_created", "criteria": "desc", "limit": 20})
        return [self._to_transaction(item) for item in data.get("results") or [] if item.get("id")]

    async def create_payment(self, payload: dict, idempotency_key: str) -> ProviderTransaction:
        """Crea un pago directo vía Checkout API / Payment Brick (POST /v1/payments)."""
        data = await self._request(
            "POST",
            "/v1/payments",
            json=payload,
            headers={"X-Idempotency-Key": idempotency_key},
        )
        if not data.get("id"):
            raise ProviderError("Respuesta de pago incompleta", retryable=False)
        return self._to_transaction(data)

    async def refund(self, provider_payment_id: str, amount: Decimal | None, idempotency_key: str) -> ProviderRefund:
        body = {} if amount is None else {"amount": float(amount)}
        data = await self._request("POST", f"/v1/payments/{provider_payment_id}/refunds", json=body,
                                   headers={"X-Idempotency-Key": idempotency_key})
        raw_id = data.get("id")
        return ProviderRefund(
            provider_refund_id=str(raw_id) if raw_id is not None else None,
            status=str(data.get("status") or "requested"),
        )
