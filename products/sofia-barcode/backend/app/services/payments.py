"""Proveedores de pago. SOFIA PAY se añadirá como otro proveedor con la misma interfaz."""
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import Payment, Plan, Subscription, User, now
from app.services import audit, plans, settings


@dataclass
class Notification:
    provider_ref: str
    status: str  # paid | failed
    amount_cents: int
    currency: str


class PaymentProvider(Protocol):
    name: str

    def instructions(self, db: Session, payment: Payment) -> str: ...

    def parse_notification(self, headers: dict, body: bytes) -> Notification: ...


class ManualProvider:
    """El administrador confirma el pago recibido. No admite notificaciones externas."""

    name = "manual"

    def instructions(self, db, payment):
        return settings.get(db, "payment_instructions")

    def parse_notification(self, headers, body):
        raise AppError("Este proveedor no recibe notificaciones.", 404, "no_encontrado")


class SandboxProvider:
    """Entorno de pruebas: la notificación va firmada con HMAC-SHA256. Nunca en producción."""

    name = "sandbox"

    def instructions(self, db, payment):
        return "Entorno de pruebas: no se cobra dinero."

    @staticmethod
    def sign(body: bytes) -> str:
        return hmac.new(get_settings().payments_sandbox_secret.encode(), body, hashlib.sha256).hexdigest()

    def parse_notification(self, headers, body):
        if not hmac.compare_digest(headers.get("x-signature", ""), self.sign(body)):
            raise AppError("Firma no válida.", 401, "firma_invalida")
        try:
            data = json.loads(body)
            note = Notification(data["provider_ref"], data["status"], int(data["amount_cents"]), data["currency"])
        except (ValueError, KeyError, TypeError):
            raise AppError("Notificación mal formada.", 422, "datos_invalidos") from None
        if note.status not in ("paid", "failed"):
            raise AppError("Estado de pago desconocido.", 422, "datos_invalidos")
        return note


def providers() -> dict[str, PaymentProvider]:
    out: dict[str, PaymentProvider] = {"manual": ManualProvider()}
    if get_settings().sandbox_enabled:
        out["sandbox"] = SandboxProvider()
    return out


def default_provider() -> PaymentProvider:
    available = providers()
    return available.get("sandbox") or available["manual"]


def request_subscription(db: Session, user: User, plan: Plan) -> Payment:
    if plan.price_cents <= 0:
        raise AppError("El plan gratuito no requiere pago.", 422, "datos_invalidos")
    pending = db.scalar(select(Payment).where(
        Payment.user_id == user.id, Payment.plan_id == plan.id, Payment.status == "pending"))
    if pending:
        return pending
    sub = Subscription(user_id=user.id, plan_id=plan.id, status="pending")
    db.add(sub)
    db.flush()
    payment = Payment(user_id=user.id, subscription_id=sub.id, plan_id=plan.id, provider=default_provider().name,
                      provider_ref=f"SB-{secrets.token_hex(12)}", amount_cents=plan.price_cents,
                      currency=plan.currency)
    db.add(payment)
    db.flush()
    return payment


def apply(db: Session, payment: Payment, note: Notification, actor: int | None = None) -> Payment:
    """Único camino que activa una suscripción. Repetir la misma notificación no tiene efecto."""
    if payment.status == "paid":
        return payment
    if note.amount_cents != payment.amount_cents or note.currency != payment.currency:
        raise AppError("El importe notificado no coincide con el del pago.", 409, "importe_distinto")
    sub = db.get(Subscription, payment.subscription_id)
    if note.status == "failed":
        payment.status = "failed"
        sub.status = "canceled"
    else:
        payment.status, payment.paid_at = "paid", now()
        user = db.get(User, payment.user_id)
        current = plans.active_subscription(db, user)
        months = plans.months_of(payment.plan.period)
        if current and current.plan_id == payment.plan_id:
            # Renovación: se suma al final del periodo en curso
            current.current_period_end = plans.add_months(current.current_period_end, months)
            current.cancel_at_period_end = False
            payment.subscription_id = current.id
            if sub.id != current.id:
                sub.status = "canceled"
        else:
            if current:
                current.status = "canceled"
                current.current_period_end = now()
            sub.status = "active"
            sub.current_period_start = now()
            sub.current_period_end = plans.add_months(now(), months)
    audit.log(db, f"pago.{payment.status}", actor or payment.user_id, payment=payment.id, provider=payment.provider)
    return payment
