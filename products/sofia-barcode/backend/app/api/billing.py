"""Planes, suscripciones, pagos y consumo."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, web_user
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.models import Payment, Plan, UsageRecord, User
from app.services import audit, payments, plans, settings

router = APIRouter()


class Subscribe(BaseModel):
    plan: str


class SandboxResult(BaseModel):
    result: Literal["paid", "failed"] = "paid"


def plan_out(p: Plan) -> dict:
    return {"code": p.code, "name": p.name, "price_cents": p.price_cents, "currency": p.currency,
            "period": p.period, "code_limit": p.code_limit, "max_batch": p.max_batch,
            "history_days": p.history_days, "features": p.features, "active": p.is_active}


def payment_out(db: Session, p: Payment) -> dict:
    provider = payments.providers().get(p.provider)
    return {"id": p.id, "plan": p.plan.name, "amount_cents": p.amount_cents, "currency": p.currency,
            "status": p.status, "provider": p.provider, "created_at": p.created_at, "paid_at": p.paid_at,
            "instructions": provider.instructions(db, p) if provider and p.status == "pending" else None}


@router.get("/plans", tags=["Planes"])
def list_plans(db: Session = Depends(get_db)):
    rows = db.scalars(select(Plan).where(Plan.is_active).order_by(Plan.sort))
    return [plan_out(p) for p in rows]


@router.get("/usage", tags=["Consumo"])
def usage(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = plans.quota(db, user)
    percent = None if q.plan.code_limit in (None, 0) else round(100 * q.used / q.plan.code_limit)
    rows = db.scalars(select(UsageRecord).where(UsageRecord.user_id == user.id)
                      .order_by(UsageRecord.id.desc()).limit(20))
    result = {"plan": plan_out(q.plan), "used": q.used, "remaining": q.remaining, "percent": percent,
              "warning": percent is not None and percent >= settings.get(db, "warn_percent"),
              "total_generated": plans.used_since(db, user.id, None),
              "period_start": q.period_start, "period_end": q.period_end,
              "history": [{"units": r.units, "created_at": r.created_at, "generation_id": r.generation_id}
                          for r in rows]}
    db.commit()  # persiste suscripciones que acaban de vencer
    return result


@router.get("/subscriptions", tags=["Suscripciones"])
def my_subscription(user: User = Depends(web_user), db: Session = Depends(get_db)):
    q = plans.quota(db, user)
    rows = db.scalars(select(Payment).where(Payment.user_id == user.id).order_by(Payment.id.desc()).limit(50))
    sub = q.subscription
    result = {"plan": plan_out(q.plan),
              "subscription": sub and {"status": sub.status, "period_end": sub.current_period_end,
                                       "cancel_at_period_end": sub.cancel_at_period_end},
              "payments": [payment_out(db, p) for p in rows], "sandbox": get_settings().sandbox_enabled}
    db.commit()
    return result


@router.post("/subscriptions", status_code=201, tags=["Suscripciones"])
def subscribe(body: Subscribe, user: User = Depends(web_user), db: Session = Depends(get_db)):
    """Contratar o renovar: crea un pago pendiente. Solo el proveedor lo confirma."""
    plan = db.scalar(select(Plan).where(Plan.code == body.plan, Plan.is_active))
    if not plan:
        raise AppError("Plan no encontrado.", 404, "no_encontrado")
    payment = payments.request_subscription(db, user, plan)
    audit.log(db, "suscripcion.solicitada", user.id, plan=plan.code)
    db.commit()
    db.refresh(payment)
    return payment_out(db, payment)


@router.post("/subscriptions/cancel", tags=["Suscripciones"])
def cancel(user: User = Depends(web_user), db: Session = Depends(get_db)):
    sub = plans.active_subscription(db, user)
    if not sub:
        raise AppError("No tienes una suscripción activa.", 404, "no_encontrado")
    sub.cancel_at_period_end = True
    audit.log(db, "suscripcion.cancelada", user.id)
    db.commit()
    return {"ok": True, "period_end": sub.current_period_end}


@router.post("/subscriptions/sandbox/{payment_id}", tags=["Suscripciones"])
def sandbox_pay(payment_id: int, body: SandboxResult, user: User = Depends(web_user), db: Session = Depends(get_db)):
    """Solo entorno de pruebas: genera la notificación firmada que enviaría el proveedor."""
    sandbox = payments.providers().get("sandbox")
    payment = db.get(Payment, payment_id)
    if not sandbox or not payment or payment.user_id != user.id or payment.provider != "sandbox":
        raise AppError("Pago no encontrado.", 404, "no_encontrado")
    raw = json.dumps({"provider_ref": payment.provider_ref, "status": body.result,
                      "amount_cents": payment.amount_cents, "currency": payment.currency}).encode()
    note = sandbox.parse_notification({"x-signature": sandbox.sign(raw)}, raw)
    payments.apply(db, payment, note)
    db.commit()
    return payment_out(db, payment)


def process_notification(db: Session, provider: str, note: payments.Notification) -> None:
    payment = db.scalar(select(Payment).where(
        Payment.provider == provider, Payment.provider_ref == note.provider_ref).with_for_update(of=Payment))
    if not payment:
        raise AppError("Pago no encontrado.", 404, "no_encontrado")
    payments.apply(db, payment, note)
    db.commit()


@router.post("/payments/webhook/{provider}", tags=["Suscripciones"])
async def webhook(provider: str, request: Request, db: Session = Depends(get_db)):
    """Notificación autenticada del proveedor de pagos."""
    handler = payments.providers().get(provider)
    if not handler:
        raise AppError("Proveedor no disponible.", 404, "no_encontrado")
    note = handler.parse_notification(dict(request.headers), await request.body())
    await run_in_threadpool(process_notification, db, provider, note)
    return {"ok": True}
