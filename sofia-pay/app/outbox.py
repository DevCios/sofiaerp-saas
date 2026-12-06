"""Procesador de la outbox (ADR-019) y entrega de eventos firmados a los productos consumidores."""
import asyncio
import json
import logging
import os
from datetime import timedelta
from typing import Callable

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import services
from app.config import Settings, secret
from app.crypto import decrypt_secret
from app.db import utcnow
from app.models import ConsumerApp, OutboxItem, PaymentAccount, PaymentEvent, PaymentOrder
from app.providers import PaymentProviderInterface, ProviderError
from sofia_common.signing import EVENT_ID_HEADER, sign

_logger = logging.getLogger("sofia.pay.outbox")
BACKOFF_SECONDS = (60, 300, 1800, 7200, 21600, 43200)


class ProviderRegistry:
    """Un proveedor por cuenta (credentials_ref). En el MVP: la cuenta por defecto del entorno."""

    def __init__(self, factory: Callable[[str], PaymentProviderInterface]):
        self._factory = factory
        self._cache: dict[str, PaymentProviderInterface] = {}

    def for_ref(self, ref: str) -> PaymentProviderInterface:
        if ref not in self._cache:
            self._cache[ref] = self._factory(ref)
        return self._cache[ref]

    def for_account(self, account: PaymentAccount, settings: Settings) -> PaymentProviderInterface:
        """Devuelve el proveedor para una cuenta (soporta cuentas OAuth cifradas y cuentas por env var)."""
        if account.oauth_access_token_enc:
            from app.providers.mercadopago import MercadoPagoProvider
            cache_key = f"oauth:{account.id}:{account.oauth_access_token_enc[:16]}"
            if cache_key not in self._cache:
                token = decrypt_secret(account.oauth_access_token_enc, settings.SOFIA_PAY_MASTER_KEY)
                wh_secret = secret("MP_PROD" if account.environment == "prod" else "MP_TEST", "WEBHOOK_SECRET")
                self._cache[cache_key] = MercadoPagoProvider(
                    token,
                    wh_secret,
                    api_base=settings.MP_API_BASE,
                    max_skew_seconds=settings.WEBHOOK_MAX_SKEW_SECONDS,
                    timeout=settings.HTTP_TIMEOUT_SECONDS,
                )
            return self._cache[cache_key]
        return self.for_ref(account.credentials_ref)

    async def for_order(self, session: AsyncSession, order: PaymentOrder, settings: Settings) -> PaymentProviderInterface:
        account = await session.get(PaymentAccount, order.payment_account_id)
        if account is None:
            return await self.default(session, settings)
        return self.for_account(account, settings)

    async def default(self, session: AsyncSession, settings: Settings) -> PaymentProviderInterface:
        account = (await session.execute(select(PaymentAccount).where(
            PaymentAccount.environment == settings.MP_ENVIRONMENT,
            PaymentAccount.is_default.is_(True)))).scalar_one()
        return self.for_ref(account.credentials_ref)

    async def aclose(self) -> None:
        for provider in self._cache.values():
            close = getattr(provider, "aclose", None)
            if close:
                await close()


def mercadopago_factory(settings: Settings) -> Callable[[str], PaymentProviderInterface]:
    from app.providers.mercadopago import MercadoPagoProvider

    def build(ref: str) -> PaymentProviderInterface:
        return MercadoPagoProvider(secret(ref, "ACCESS_TOKEN"), secret(ref, "WEBHOOK_SECRET"),
                                   api_base=settings.MP_API_BASE, max_skew_seconds=settings.WEBHOOK_MAX_SKEW_SECONDS,
                                   timeout=settings.HTTP_TIMEOUT_SECONDS)
    return build


async def deliver_event(session: AsyncSession, event_id: str, http: httpx.AsyncClient,
                        settings: Settings | None = None) -> str:
    event = (await session.execute(select(PaymentEvent).where(PaymentEvent.id == event_id))).scalar_one()
    if event.delivered_at:
        return "already_delivered"
    order = (await session.execute(select(PaymentOrder).where(PaymentOrder.id == event.payment_order_id))).scalar_one()
    consumer = (await session.execute(select(ConsumerApp).where(ConsumerApp.id == order.consumer_app_id))).scalar_one()
    if consumer.webhook_secret_enc and settings and settings.SOFIA_PAY_MASTER_KEY:
        shared_secret = decrypt_secret(consumer.webhook_secret_enc, settings.SOFIA_PAY_MASTER_KEY)
    else:
        shared_secret = (os.environ.get(consumer.webhook_secret_ref) or "").strip()
    if not shared_secret:
        raise ProviderError(f"Falta el secreto {consumer.webhook_secret_ref} del consumidor {consumer.code}")
    body = json.dumps({
        "event_id": event.id, "type": event.type, "occurred_at": event.occurred_at.isoformat(),
        "source": "sofia-pay", "correlation_id": order.correlation_id, "data": event.data,
    }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", EVENT_ID_HEADER: event.id, **sign(shared_secret, body)}
    try:
        resp = await http.post(consumer.webhook_url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise ProviderError(f"Consumidor {consumer.code} no respondió: {type(exc).__name__}") from exc
    if not 200 <= resp.status_code < 300:
        raise ProviderError(f"Consumidor {consumer.code} respondió HTTP {resp.status_code}")
    event.delivered_at = utcnow()
    await session.commit()
    return "delivered"


async def _handle(session: AsyncSession, item: OutboxItem, registry: ProviderRegistry, settings: Settings,
                  http: httpx.AsyncClient) -> str:
    if item.kind == "notify_consumer":
        return await deliver_event(session, item.payload["event_id"], http, settings)
    if item.kind == "check_order" and item.payment_order_id:
        order = await session.get(PaymentOrder, item.payment_order_id)
        if order:
            account = await session.get(PaymentAccount, order.payment_account_id)
            if account and account.oauth_access_token_enc:
                from app.oauth_mp import ensure_fresh_oauth_token
                await ensure_fresh_oauth_token(session, account, settings, http)
            provider = await registry.for_order(session, order, settings)
        else:
            provider = await registry.default(session, settings)
        return await services.check_order(session, provider, item.payment_order_id, settings)
    if item.kind == "verify_payment":
        mp_user_id = str(item.payload.get("mp_user_id") or "").strip()
        provider = None
        if mp_user_id:
            account = (
                await session.execute(
                    select(PaymentAccount).where(
                        PaymentAccount.oauth_user_id == mp_user_id,
                        PaymentAccount.oauth_access_token_enc.is_not(None),
                    ).limit(1)
                )
            ).scalar_one_or_none()
            if account is not None:
                from app.oauth_mp import ensure_fresh_oauth_token
                await ensure_fresh_oauth_token(session, account, settings, http)
                provider = registry.for_account(account, settings)
        if provider is None:
            provider = await registry.default(session, settings)
        return await services.verify_payment(session, provider, str(item.payload["provider_payment_id"]), settings)
    raise ProviderError(f"Tipo de trabajo desconocido: {item.kind}", retryable=False)


async def process_one(sessionmaker: async_sessionmaker, registry: ProviderRegistry, settings: Settings,
                      http: httpx.AsyncClient) -> bool:
    """Procesa un trabajo vencido. Devuelve False si no había trabajos."""
    async with sessionmaker() as session:
        item = (await session.execute(
            select(OutboxItem).where(OutboxItem.status == "pending", OutboxItem.next_attempt_at <= utcnow())
            .order_by(OutboxItem.next_attempt_at).limit(1).with_for_update(skip_locked=True))).scalar_one_or_none()
        if item is None:
            return False
        item_id = item.id
        try:
            result = await _handle(session, item, registry, settings, http)
        except Exception as exc:  # noqa: BLE001 - cualquier fallo se registra y se reintenta
            await session.rollback()
            retryable = getattr(exc, "retryable", True)
            async with sessionmaker() as s2:
                failed = (await s2.execute(select(OutboxItem).where(OutboxItem.id == item_id))).scalar_one()
                failed.attempts += 1
                failed.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                if not retryable or failed.attempts >= settings.OUTBOX_MAX_ATTEMPTS:
                    failed.status = "failed"
                    _logger.error("Outbox %s (%s) FALLÓ definitivamente: %s", item_id, failed.kind, failed.last_error)
                else:
                    delay = BACKOFF_SECONDS[min(failed.attempts - 1, len(BACKOFF_SECONDS) - 1)]
                    failed.next_attempt_at = utcnow() + timedelta(seconds=delay)
                    _logger.warning("Outbox %s (%s) reintento %s en %ss: %s", item_id, failed.kind,
                                    failed.attempts, delay, failed.last_error)
                await s2.commit()
            return True
        done = (await session.execute(select(OutboxItem).where(OutboxItem.id == item_id))).scalar_one()
        done.status, done.done_at, done.last_error = "done", utcnow(), None
        await session.commit()
        _logger.info("Outbox %s (%s): %s", item_id, done.kind, result)
        return True


async def schedule_checks(sessionmaker: async_sessionmaker, settings: Settings) -> int:
    """Encola check_order para órdenes pendientes sin noticias o vencidas (respaldo ante webhooks perdidos)."""
    now = utcnow()
    threshold = now - timedelta(seconds=settings.PENDING_POLL_AFTER_SECONDS)
    count = 0
    async with sessionmaker() as session:
        orders = (await session.execute(select(PaymentOrder).where(
            PaymentOrder.status.in_(("pending", "rejected")),
            or_(PaymentOrder.expires_at <= now, PaymentOrder.created_at <= threshold),
            or_(PaymentOrder.last_checked_at.is_(None), PaymentOrder.last_checked_at <= threshold),
        ).limit(100))).scalars().all()
        for order in orders:
            if not await services.has_pending_job(session, "check_order", order.id):
                await services.enqueue(session, "check_order", order.id, {})
                count += 1
        await session.commit()
    return count


async def run_worker(sessionmaker: async_sessionmaker, registry: ProviderRegistry, settings: Settings,
                     http: httpx.AsyncClient, stop: asyncio.Event) -> None:
    _logger.info("Outbox iniciada")
    last_schedule = 0.0
    loop = asyncio.get_running_loop()
    while not stop.is_set():
        try:
            if loop.time() - last_schedule > 60:
                await schedule_checks(sessionmaker, settings)
                last_schedule = loop.time()
            processed = 0
            while processed < settings.OUTBOX_BATCH and await process_one(sessionmaker, registry, settings, http):
                processed += 1
        except Exception:  # noqa: BLE001 - el bucle nunca debe morir
            _logger.exception("Error en el bucle de la outbox")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.OUTBOX_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
