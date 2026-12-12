"""Plan vigente y consumo. Todo límite se decide aquí, nunca en el navegador."""
import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Plan, Subscription, UsageRecord, User, now
from app.services import settings


def add_months(date: datetime, months: int) -> datetime:
    y, m = divmod(date.month - 1 + months, 12)
    year, month = date.year + y, m + 1
    return date.replace(year=year, month=month, day=min(date.day, calendar.monthrange(year, month)[1]))


def months_of(period: str) -> int:
    return 12 if period == "year" else 1


def window(anchor: datetime, period: str) -> tuple[datetime | None, datetime | None]:
    """Periodo de consumo vigente, contado en tramos desde la fecha de partida."""
    if period == "never":
        return None, None
    step, n = months_of(period), 0
    while add_months(anchor, (n + 1) * step) <= now():
        n += 1
    return add_months(anchor, n * step), add_months(anchor, (n + 1) * step)


def active_subscription(db: Session, user: User) -> Subscription | None:
    subs = db.scalars(select(Subscription).where(Subscription.user_id == user.id, Subscription.status == "active")
                      .order_by(Subscription.id.desc())).all()
    current = None
    for sub in subs:
        if sub.current_period_end and sub.current_period_end <= now():
            sub.status = "canceled" if sub.cancel_at_period_end else "expired"
        elif current is None:
            current = sub
    return current


@dataclass
class Quota:
    plan: Plan
    subscription: Subscription | None
    used: int
    period_start: datetime | None
    period_end: datetime | None

    @property
    def remaining(self) -> int | None:
        return None if self.plan.code_limit is None else max(0, self.plan.code_limit - self.used)

    def has(self, feature: str) -> bool:
        return feature in self.plan.features

    def require(self, feature: str, label: str) -> None:
        if not self.has(feature):
            raise AppError(f"Tu plan {self.plan.name} no incluye {label}.", 403, "plan_sin_funcion")


def used_since(db: Session, user_id: int, since: datetime | None) -> int:
    query = select(func.coalesce(func.sum(UsageRecord.units), 0)).where(UsageRecord.user_id == user_id)
    if since:
        query = query.where(UsageRecord.created_at >= since)
    return int(db.scalar(query))


def quota(db: Session, user: User) -> Quota:
    sub = active_subscription(db, user)
    if sub:
        # Una renovación alarga la suscripción, pero el límite se reinicia en cada periodo
        plan, anchor = sub.plan, sub.current_period_start
    else:
        plan = db.scalar(select(Plan).where(Plan.code == "free"))
        anchor = user.created_at
    start, end = window(anchor, plan.period)
    return Quota(plan, sub, used_since(db, user.id, start), start, end)


def check_can_consume(db: Session, user: User, q: Quota, units: int) -> None:
    if units <= 0:
        return
    if q.remaining is not None and units > q.remaining:
        raise AppError(
            f"Necesitas {units} códigos y te quedan {q.remaining} en el plan {q.plan.name}.",
            403, "limite_alcanzado")
    daily = settings.get(db, "fair_use_daily")
    if used_since(db, user.id, now() - timedelta(days=1)) + units > daily:
        raise AppError(f"Se alcanzó el tope de uso razonable de {daily:,} códigos en 24 horas.",
                       429, "uso_razonable")
