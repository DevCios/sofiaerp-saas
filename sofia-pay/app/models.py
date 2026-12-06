"""Modelo de datos de SOFIA PAY (docs/architecture/schemas/sofia_pay.sql).

Tipos portables (PostgreSQL en servidores, SQLite en pruebas): JSON→JSONB en PostgreSQL; listas como JSON.
"""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer,
                        Numeric, String, Text, UniqueConstraint)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

JSONType = JSON().with_variant(JSONB(), "postgresql")
Money = Numeric(12, 2)

PAYMENT_STATUSES = ("pending", "approved", "rejected", "cancelled", "refunded", "disputed")
_STATUS_CHECK = "status IN ('pending','approved','rejected','cancelled','refunded','disputed')"


def _uuid() -> str:
    return str(uuid.uuid4())


class PaymentProvider(Base):
    __tablename__ = "payment_providers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class PaymentAccount(Base):
    __tablename__ = "payment_accounts"
    __table_args__ = (CheckConstraint("environment IN ('test','prod')", name="ck_account_env"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("payment_providers.id"))
    environment: Mapped[str] = mapped_column(String(10))
    label: Mapped[str] = mapped_column(String(80))
    credentials_ref: Mapped[str] = mapped_column(String(60))   # nombre del secreto, nunca el valor
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    # Credenciales OAuth de Mercado Pago por negocio (cifradas en reposo con Fernet)
    oauth_access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_public_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    oauth_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    oauth_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    oauth_live_mode: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class Merchant(Base):
    __tablename__ = "merchants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    business_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConsumerApp(Base):
    __tablename__ = "consumer_apps"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    # Clave de API "spk_<api_key_id>_<secreto>": se busca por api_key_id y se compara SHA-256 del secreto.
    # SHA-256 basta porque el secreto es aleatorio de 256 bits (no es una contraseña elegida por una persona).
    api_key_id: Mapped[str] = mapped_column(String(16), unique=True)
    api_key_hash: Mapped[str] = mapped_column(String(64))
    webhook_url: Mapped[str] = mapped_column(Text)
    webhook_secret_ref: Mapped[str] = mapped_column(String(60))  # variable de entorno con el secreto
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment_account_id: Mapped[str | None] = mapped_column(
        ForeignKey("payment_accounts.id", name="fk_consumer_payment_account"), nullable=True
    )
    merchant_id: Mapped[str | None] = mapped_column(
        ForeignKey("merchants.id", name="fk_consumer_merchant"), nullable=True, index=True
    )
    # Configuración Split 1:1 (Marketplace): cero comisiones hardcodeadas
    split_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    fee_mode: Mapped[str] = mapped_column(String(24), default="none")  # none | percent | fixed | percent_plus_fixed
    fee_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)  # ej. 0.0100 = 1.00%
    fee_fixed: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    fee_min: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    fee_max: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    allowed_return_hosts: Mapped[list] = mapped_column(JSONType, default=list)
    scopes: Mapped[list] = mapped_column(JSONType, default=lambda: ["orders:write"])
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaymentOrder(Base):
    __tablename__ = "payment_orders"
    __table_args__ = (
        UniqueConstraint("consumer_app_id", "consumer_order_ref", name="uq_order_consumer_ref"),
        UniqueConstraint("consumer_app_id", "idempotency_key", name="uq_order_idempotency"),
        CheckConstraint(_STATUS_CHECK, name="ck_order_status"),
        CheckConstraint("amount > 0", name="ck_order_amount"),
        CheckConstraint("amount_refunded >= 0 AND amount_refunded <= amount", name="ck_order_refunded"),
        Index("ix_orders_status_expires", "status", "expires_at"),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True)             # po_…
    consumer_app_id: Mapped[str] = mapped_column(ForeignKey("consumer_apps.id"))
    consumer_order_ref: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_sha256: Mapped[str] = mapped_column(String(64))
    product_code: Mapped[str] = mapped_column(String(40))
    organization_ref: Mapped[str] = mapped_column(String(64))
    customer_ref: Mapped[str | None] = mapped_column(String(64))
    payer_email: Mapped[str | None] = mapped_column(String(254))
    concept: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(Money)
    amount_refunded: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    application_fee_planned: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    payment_account_id: Mapped[str] = mapped_column(ForeignKey("payment_accounts.id"))
    return_url: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"
    __table_args__ = (UniqueConstraint("payment_order_id", "seq", name="uq_attempt_seq"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payment_order_id: Mapped[str] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    external_reference: Mapped[str] = mapped_column(String(64), unique=True)   # <po_id>-<seq>
    provider_preference_id: Mapped[str | None] = mapped_column(String(80))
    checkout_url: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (CheckConstraint(_STATUS_CHECK, name="ck_tx_status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payment_order_id: Mapped[str] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    payment_attempt_id: Mapped[str | None] = mapped_column(ForeignKey("payment_attempts.id"))
    provider_payment_id: Mapped[str] = mapped_column(String(40), unique=True)
    status: Mapped[str] = mapped_column(String(12))
    provider_status: Mapped[str] = mapped_column(String(30))
    status_detail: Mapped[str | None] = mapped_column(String(80))
    amount: Mapped[Decimal] = mapped_column(Money)
    amount_refunded: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(3))
    fee_amount: Mapped[Decimal | None] = mapped_column(Money)
    mp_fee_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    application_fee_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    net_amount: Mapped[Decimal | None] = mapped_column(Money)
    payment_method: Mapped[str | None] = mapped_column(String(40))
    payer_email: Mapped[str | None] = mapped_column(String(254))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_snapshot: Mapped[dict] = mapped_column(JSONType)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_refund_amount"),
                      CheckConstraint("status IN ('requested','approved','rejected')", name="ck_refund_status"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True)
    provider_refund_id: Mapped[str | None] = mapped_column(String(40), unique=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(12), default="requested")
    reason: Mapped[str] = mapped_column(String(200))
    requested_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider_id", "request_id", name="uq_webhook_request"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("payment_providers.id"))
    request_id: Mapped[str] = mapped_column(String(80))
    topic: Mapped[str | None] = mapped_column(String(40))
    resource_id: Mapped[str | None] = mapped_column(String(40))
    signature_valid: Mapped[bool] = mapped_column(Boolean)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(40))


class OutboxItem(Base):
    __tablename__ = "outbox"
    __table_args__ = (
        CheckConstraint("kind IN ('verify_payment','notify_consumer','check_order')", name="ck_outbox_kind"),
        CheckConstraint("status IN ('pending','done','failed')", name="ck_outbox_status"),
        Index("ix_outbox_due", "status", "next_attempt_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(20))
    payment_order_id: Mapped[str | None] = mapped_column(ForeignKey("payment_orders.id"))
    payload: Mapped[dict] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)             # evt_…
    payment_order_id: Mapped[str] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict] = mapped_column(JSONType)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReconciliationRecord(Base):
    __tablename__ = "reconciliation_records"
    __table_args__ = (CheckConstraint(
        "result IN ('matched','missing_local','missing_provider','amount_mismatch')", name="ck_rec_result"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_line_id: Mapped[str] = mapped_column(String(80), unique=True)
    transaction_id: Mapped[str | None] = mapped_column(ForeignKey("transactions.id"))
    settlement_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    gross: Mapped[Decimal] = mapped_column(Money)
    fee: Mapped[Decimal] = mapped_column(Money)
    net: Mapped[Decimal] = mapped_column(Money)
    result: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """Solo inserción: en PostgreSQL el rol de la app no tiene UPDATE ni DELETE sobre esta tabla."""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60))
    before: Mapped[dict | None] = mapped_column(JSONType)
    after: Mapped[dict | None] = mapped_column(JSONType)
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
