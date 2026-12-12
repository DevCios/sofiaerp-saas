"""Modelo relacional. Importes en céntimos; fechas en UTC sin zona."""
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Stamped:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


def fk(target: str, ondelete: str = "CASCADE"):
    return mapped_column(ForeignKey(target, ondelete=ondelete), index=True)


class Role(Stamped, Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(20), unique=True)


class User(Stamped, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role_id: Mapped[int] = fk("roles.id", "RESTRICT")
    is_active: Mapped[bool] = mapped_column(default=True)
    email_verified_at: Mapped[datetime | None]
    role: Mapped[Role] = relationship(lazy="joined")

    @property
    def is_admin(self) -> bool:
        return self.role.name == "admin"


class UserSession(Stamped, Base):
    __tablename__ = "user_sessions"
    user_id: Mapped[int] = fk("users.id")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(200), default="")


class EmailToken(Stamped, Base):
    __tablename__ = "email_tokens"
    user_id: Mapped[int] = fk("users.id")
    purpose: Mapped[str] = mapped_column(String(10))  # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class ApiKey(Stamped, Base):
    __tablename__ = "api_keys"
    user_id: Mapped[int] = fk("users.id")
    name: Mapped[str] = mapped_column(String(60))
    prefix: Mapped[str] = mapped_column(String(12))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    revoked_at: Mapped[datetime | None]


class Plan(Stamped, Base):
    __tablename__ = "plans"
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    price_cents: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="PEN")
    period: Mapped[str] = mapped_column(String(10), default="month")  # month | year | never
    code_limit: Mapped[int | None]  # None: ilimitado
    max_batch: Mapped[int] = mapped_column(default=100)
    history_days: Mapped[int | None]  # None: sin límite
    features: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(default=True)
    sort: Mapped[int] = mapped_column(default=0)


class Subscription(Stamped, Base):
    __tablename__ = "subscriptions"
    user_id: Mapped[int] = fk("users.id")
    plan_id: Mapped[int] = fk("plans.id", "RESTRICT")
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | active | canceled | expired
    current_period_start: Mapped[datetime | None]
    current_period_end: Mapped[datetime | None]
    cancel_at_period_end: Mapped[bool] = mapped_column(default=False)
    plan: Mapped[Plan] = relationship(lazy="joined")


class Payment(Stamped, Base):
    __tablename__ = "payments"
    user_id: Mapped[int] = fk("users.id")
    subscription_id: Mapped[int] = fk("subscriptions.id")
    plan_id: Mapped[int] = fk("plans.id", "RESTRICT")
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str] = mapped_column(String(80), unique=True)
    amount_cents: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | paid | failed
    paid_at: Mapped[datetime | None]
    plan: Mapped[Plan] = relationship(lazy="joined")


class BarcodeGeneration(Stamped, Base):
    __tablename__ = "barcode_generations"
    user_id: Mapped[int] = fk("users.id")
    method: Mapped[str] = mapped_column(String(10))
    format: Mapped[str] = mapped_column(String(10))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    total: Mapped[int]
    new_units: Mapped[int]


class BarcodeItem(Stamped, Base):
    __tablename__ = "barcode_items"
    __table_args__ = (UniqueConstraint("user_id", "format", "code", name="uq_item_user_code"),)
    user_id: Mapped[int] = fk("users.id")
    format: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(120), default="")
    correlative: Mapped[int | None] = mapped_column(BigInteger)


class GenerationItem(Base):
    __tablename__ = "generation_items"
    generation_id: Mapped[int] = mapped_column(
        ForeignKey("barcode_generations.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("barcode_items.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int]


class BarcodeTemplate(Stamped, Base):
    __tablename__ = "barcode_templates"
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    config: Mapped[dict] = mapped_column(JSON)


class UsageRecord(Stamped, Base):
    __tablename__ = "usage_records"
    __table_args__ = (Index("ix_usage_user_date", "user_id", "created_at"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    generation_id: Mapped[int | None] = mapped_column(ForeignKey("barcode_generations.id", ondelete="SET NULL"))
    units: Mapped[int]


class AuditLog(Stamped, Base):
    __tablename__ = "audit_logs"
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
