"""Panel administrativo. Solo rol admin."""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.billing import payment_out, plan_out
from app.api.deps import admin_user
from app.barcode_engine.formats import FORMATS
from app.core.db import get_db
from app.core.errors import AppError
from app.models import (AuditLog, BarcodeItem, Payment, Plan, Role, Subscription, UsageRecord, User, UserSession,
                        now)
from app.services import audit, payments, plans, settings

router = APIRouter(prefix="/admin", tags=["Administración"], dependencies=[Depends(admin_user)])
Feature = Literal["png", "svg", "pdf", "excel", "history", "templates", "custom_templates", "api"]
FEATURES = list(Feature.__args__)


class UserPatch(BaseModel):
    is_active: bool | None = None
    role: Literal["admin", "user"] | None = None
    verified: bool | None = None


class PlanData(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    price_cents: int = Field(ge=0, le=10_000_000)
    period: Literal["month", "year", "never"]
    code_limit: int | None = Field(None, ge=0)
    max_batch: int = Field(ge=1, le=50_000)
    history_days: int | None = Field(None, ge=1)
    features: list[Feature]
    active: bool = True


class NewPlan(PlanData):
    code: str = Field(pattern=r"^[a-z0-9_-]{2,30}$")


class SettingsData(BaseModel):
    disabled_formats: list[str] = Field(default_factory=list)
    fair_use_daily: int = Field(ge=100, le=10_000_000)
    warn_percent: int = Field(ge=1, le=100)
    payment_instructions: str = Field(max_length=1000)


class Grant(BaseModel):
    plan: str
    months: int = Field(1, ge=1, le=36)


def page_of(db: Session, query, page: int, size: int):
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    return total, db.scalars(query.offset((page - 1) * size).limit(size)).all()


def emails_of(db: Session, ids) -> dict[int, str]:
    return dict(db.execute(select(User.id, User.email).where(User.id.in_(list(ids)))).all())


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    month = now() - timedelta(days=30)

    def count(query) -> int:
        return int(db.scalar(query) or 0)

    by_format = db.execute(select(BarcodeItem.format, func.count()).group_by(BarcodeItem.format)).all()
    return {
        "users": count(select(func.count(User.id))),
        "users_30d": count(select(func.count(User.id)).where(User.created_at >= month)),
        "codes": count(select(func.count(BarcodeItem.id))),
        "codes_30d": count(select(func.sum(UsageRecord.units)).where(UsageRecord.created_at >= month)),
        "active_subscriptions": count(select(func.count(Subscription.id)).where(
            Subscription.status == "active", Subscription.current_period_end > now())),
        "revenue_30d_cents": count(select(func.sum(Payment.amount_cents)).where(
            Payment.status == "paid", Payment.paid_at >= month, Payment.provider != "sandbox")),
        "pending_payments": count(select(func.count(Payment.id)).where(Payment.status == "pending")),
        "by_format": {fmt: n for fmt, n in by_format},
    }


@router.get("/users")
def users(q: str = Query("", max_length=80), page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    query = select(User).order_by(User.id.desc())
    if q:
        query = query.where(User.email.contains(q.lower(), autoescape=True)
                            | User.full_name.contains(q, autoescape=True))
    total, rows = page_of(db, query, page, 25)
    items = []
    for u in rows:
        quota = plans.quota(db, u)
        items.append({"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.name,
                      "is_active": u.is_active, "verified": bool(u.email_verified_at), "plan": quota.plan.name,
                      "used": quota.used, "limit": quota.plan.code_limit, "created_at": u.created_at})
    db.commit()
    return {"total": total, "page": page, "size": 25, "items": items}


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise AppError("Usuario no encontrado.", 404, "no_encontrado")
    if user.id == admin.id and (body.is_active is False or body.role == "user"):
        raise AppError("No puedes quitarte el acceso a ti mismo.", 409, "accion_no_permitida")
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                       .values(revoked_at=now()))
    if body.role:
        user.role = db.scalar(select(Role).where(Role.name == body.role))
    if body.verified:
        user.email_verified_at = user.email_verified_at or now()
    audit.log(db, "admin.usuario", admin.id, target=user.id, **body.model_dump(exclude_none=True))
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/grant")
def grant(user_id: int, body: Grant, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Asigna un plan sin cobro (cortesía o acuerdo fuera de línea). Queda auditado."""
    user = db.get(User, user_id)
    plan = db.scalar(select(Plan).where(Plan.code == body.plan))
    if not user or not plan:
        raise AppError("Usuario o plan no encontrado.", 404, "no_encontrado")
    current = plans.active_subscription(db, user)
    if current:
        current.status, current.current_period_end = "canceled", now()
    if plan.code != "free":
        db.add(Subscription(user_id=user.id, plan_id=plan.id, status="active", current_period_start=now(),
                            current_period_end=plans.add_months(now(), body.months)))
    audit.log(db, "admin.plan_asignado", admin.id, target=user.id, plan=plan.code, months=body.months)
    db.commit()
    return {"ok": True}


@router.get("/plans")
def all_plans(db: Session = Depends(get_db)):
    return {"features": FEATURES, "plans": [plan_out(p) for p in db.scalars(select(Plan).order_by(Plan.sort))]}


def apply_plan(plan: Plan, body: PlanData) -> None:
    data = body.model_dump(exclude={"code"})
    data["is_active"] = data.pop("active")
    for key, value in data.items():
        setattr(plan, key, value)


@router.post("/plans", status_code=201)
def create_plan(body: NewPlan, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.scalar(select(Plan.id).where(Plan.code == body.code)):
        raise AppError("Ya existe un plan con ese código.", 409, "codigo_en_uso")
    plan = Plan(code=body.code, sort=int(db.scalar(select(func.max(Plan.sort))) or 0) + 1)
    apply_plan(plan, body)
    db.add(plan)
    audit.log(db, "admin.plan_creado", admin.id, plan=body.code)
    db.commit()
    return plan_out(plan)


@router.put("/plans/{code}")
def update_plan(code: str, body: PlanData, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    plan = db.scalar(select(Plan).where(Plan.code == code))
    if not plan:
        raise AppError("Plan no encontrado.", 404, "no_encontrado")
    if code == "free" and (not body.active or body.price_cents):
        raise AppError("El plan gratuito debe seguir activo y sin precio.", 409, "accion_no_permitida")
    apply_plan(plan, body)
    audit.log(db, "admin.plan_editado", admin.id, plan=code, price=body.price_cents, limit=body.code_limit)
    db.commit()
    return plan_out(plan)


@router.get("/payments")
def all_payments(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    total, rows = page_of(db, select(Payment).order_by(Payment.id.desc()), page, 25)
    emails = emails_of(db, (p.user_id for p in rows))
    return {"total": total, "page": page, "size": 25,
            "items": [{**payment_out(db, p), "email": emails.get(p.user_id)} for p in rows]}


@router.post("/payments/{payment_id}/confirm")
def confirm_payment(payment_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Confirma un pago recibido fuera de línea (proveedor manual)."""
    payment = db.get(Payment, payment_id)
    if not payment or payment.provider != "manual" or payment.status != "pending":
        raise AppError("Solo se confirman pagos manuales pendientes.", 409, "accion_no_permitida")
    note = payments.Notification(payment.provider_ref, "paid", payment.amount_cents, payment.currency)
    payments.apply(db, payment, note, admin.id)
    db.commit()
    return {"ok": True}


@router.get("/subscriptions")
def all_subscriptions(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    query = select(Subscription).where(Subscription.status != "pending").order_by(Subscription.id.desc())
    total, rows = page_of(db, query, page, 25)
    emails = emails_of(db, (s.user_id for s in rows))
    return {"total": total, "page": page, "size": 25,
            "items": [{"id": s.id, "email": emails.get(s.user_id), "plan": s.plan.name, "status": s.status,
                       "period_end": s.current_period_end, "cancel_at_period_end": s.cancel_at_period_end}
                      for s in rows]}


@router.get("/settings")
def get_all(db: Session = Depends(get_db)):
    return {key: settings.get(db, key) for key in settings.DEFAULTS} | {
        "formats": [{"key": f.key, "name": f.name} for f in FORMATS.values()]}


@router.put("/settings")
def put_all(body: SettingsData, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    unknown = set(body.disabled_formats) - set(FORMATS)
    if unknown:
        raise AppError(f"Formatos desconocidos: {', '.join(unknown)}", 422, "datos_invalidos")
    for key, value in body.model_dump().items():
        settings.put(db, key, value)
    audit.log(db, "admin.parametros", admin.id, **body.model_dump())
    db.commit()
    return {"ok": True}


@router.get("/audit")
def audit_log(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    total, rows = page_of(db, select(AuditLog).order_by(AuditLog.id.desc()), page, 50)
    emails = emails_of(db, (r.user_id for r in rows if r.user_id))
    return {"total": total, "page": page, "size": 50,
            "items": [{"id": r.id, "email": emails.get(r.user_id), "action": r.action, "detail": r.detail,
                       "ip": r.ip, "created_at": r.created_at} for r in rows]}
