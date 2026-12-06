"""Interfaz común de pasarelas de pago. Primera implementación: MercadoPagoProvider."""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Protocol


class ProviderError(Exception):
    """La pasarela no respondió o respondió con error. Reintentable salvo que `retryable` sea False."""

    def __init__(self, message: str, retryable: bool = True, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


@dataclass(frozen=True)
class CheckoutRequest:
    external_reference: str
    concept: str
    currency: str
    amount: Decimal
    notification_url: str
    return_url: str            # página de retorno de SOFIA PAY (solo informa)
    expires_at: datetime
    payer_email: str | None = None
    metadata: dict = field(default_factory=dict)
    marketplace_fee: Decimal | None = None


@dataclass(frozen=True)
class CheckoutSession:
    provider_reference: str    # id de la preferencia
    checkout_url: str


@dataclass(frozen=True)
class WebhookCheck:
    valid: bool
    request_id: str | None
    topic: str | None
    resource_id: str | None
    reason: str = ""


@dataclass(frozen=True)
class ProviderTransaction:
    provider_payment_id: str
    provider_status: str
    status_detail: str | None
    external_reference: str | None
    amount: Decimal
    amount_refunded: Decimal
    currency: str
    fee_amount: Decimal | None
    net_amount: Decimal | None
    payment_method: str | None
    payer_email: str | None
    collector_id: str | None
    approved_at: datetime | None
    snapshot: dict
    mp_fee_amount: Decimal | None = None
    application_fee_amount: Decimal | None = None


@dataclass(frozen=True)
class ProviderRefund:
    provider_refund_id: str
    status: str                # approved | rejected | requested


class PaymentProviderInterface(Protocol):
    code: str

    async def create_checkout(self, request: CheckoutRequest) -> CheckoutSession: ...

    def verify_webhook(self, headers: Mapping[str, str], query: Mapping[str, str], body: dict,
                       now: float | None = None) -> WebhookCheck: ...

    async def fetch_transaction(self, provider_payment_id: str) -> ProviderTransaction: ...

    async def search_by_reference(self, external_reference: str) -> list[ProviderTransaction]: ...

    async def refund(self, provider_payment_id: str, amount: Decimal | None, idempotency_key: str) -> ProviderRefund: ...
