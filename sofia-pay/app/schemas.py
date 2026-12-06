"""Esquemas de entrada y salida (docs/api/sofia-pay.openapi.yaml)."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

MONEY_PATTERN = r"^[0-9]{1,10}\.[0-9]{2}$"


class PaymentOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consumer_order_ref: str = Field(min_length=1, max_length=64)
    product_code: str = Field(min_length=1, max_length=40)
    organization_ref: str = Field(min_length=1, max_length=64)
    customer_ref: str | None = Field(default=None, max_length=64)
    payer_email: EmailStr | None = None
    concept: str = Field(min_length=1, max_length=120)
    currency: Literal["PEN"]
    amount: str = Field(pattern=MONEY_PATTERN)
    return_url: str = Field(max_length=500)
    expires_in_minutes: int = Field(default=1440, ge=15, le=4320)
    correlation_id: str | None = Field(default=None, max_length=64)

    @field_validator("amount")
    @classmethod
    def positive(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("El importe debe ser mayor que cero")
        return value


class RefundCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str | None = Field(default=None, pattern=MONEY_PATTERN, description="Omitido = reembolso del saldo")
    reason: str = Field(min_length=3, max_length=200)


class TransactionOut(BaseModel):
    id: str
    provider_payment_id: str
    status: str
    status_detail: str | None
    amount: str
    amount_refunded: str
    fee_amount: str | None
    mp_fee_amount: str | None = None
    application_fee_amount: str | None = None
    net_amount: str | None
    payment_method: str | None
    approved_at: datetime | None


class PaymentOrderOut(BaseModel):
    id: str
    status: str
    consumer_order_ref: str
    product_code: str
    organization_ref: str
    concept: str
    currency: str
    amount: str
    amount_refunded: str
    checkout_url: str | None
    expires_at: datetime
    provider: str = "mercadopago"
    transactions: list[TransactionOut]
    created_at: datetime
    updated_at: datetime


class RefundOut(BaseModel):
    id: str
    payment_order_id: str
    amount: str
    status: str
    created_at: datetime
