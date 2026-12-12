"""Parámetros generales modificables desde administración."""
from sqlalchemy.orm import Session

from app.models import SystemSetting

DEFAULTS = {
    "disabled_formats": [],
    "fair_use_daily": 100_000,  # tope diario también para planes ilimitados
    "warn_percent": 80,
    "payment_instructions": "Escríbenos a soporte@sofiaerp.com para completar el pago.",
}


def get(db: Session, key: str):
    row = db.get(SystemSetting, key)
    return row.value["v"] if row else DEFAULTS[key]


def put(db: Session, key: str, value) -> None:
    row = db.get(SystemSetting, key)
    if row:
        row.value = {"v": value}
    else:
        db.add(SystemSetting(key=key, value={"v": value}))
