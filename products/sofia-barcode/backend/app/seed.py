"""Datos iniciales. Idempotente: no pisa lo que el administrador haya cambiado."""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models import BarcodeTemplate, Plan, Role, User, now
from app.services.exports import Sheet

log = logging.getLogger("sofia_barcode.seed")

BASE = ["png", "svg"]
PAID = BASE + ["pdf", "excel", "history", "templates"]
PLANS = [
    {"code": "free", "name": "Gratis", "price_cents": 0, "code_limit": 100, "max_batch": 100,
     "history_days": 30, "features": BASE, "sort": 1},
    {"code": "emprendedor", "name": "Emprendedor", "price_cents": 490, "code_limit": 10_000, "max_batch": 2_000,
     "history_days": 90, "features": PAID, "sort": 2},
    {"code": "avanzado", "name": "Avanzado", "price_cents": 990, "code_limit": None, "max_batch": 20_000,
     "history_days": None, "features": PAID + ["custom_templates", "api"], "sort": 3},
]

TEMPLATES = [
    ("A4, 24 etiquetas de 63,5 × 33,9 mm", Sheet()),
    ("A4, 65 etiquetas de 38,1 × 21,2 mm",
     Sheet(columns=5, rows=13, label_width=38.1, label_height=21.2, margin_left=4.7, margin_top=10.7,
           show_label=False)),
    ("Carta, 30 etiquetas de 66,7 × 25,4 mm",
     Sheet(paper="letter", columns=3, rows=10, label_width=66.7, label_height=25.4, gap_x=3.1,
           margin_left=4.8, margin_top=12.7, show_label=False)),
    ("Rollo térmico 50 × 30 mm",
     Sheet(paper="custom", width=50, height=30, columns=1, rows=1, label_width=50, label_height=30,
           gap_x=0, margin_left=0, margin_top=0)),
]


def seed(db: Session) -> None:
    roles = {r.name: r for r in db.scalars(select(Role))}
    for name in ("admin", "user"):
        if name not in roles:
            roles[name] = Role(name=name)
            db.add(roles[name])
    for data in PLANS:
        if not db.scalar(select(Plan.id).where(Plan.code == data["code"])):
            db.add(Plan(period="month", **data))
    if not db.scalar(select(BarcodeTemplate.id).where(BarcodeTemplate.user_id.is_(None))):
        for name, sheet in TEMPLATES:
            db.add(BarcodeTemplate(name=name, config={"sheet": sheet.model_dump(), "options": {}}))
    db.flush()
    s = get_settings()
    if s.admin_email and s.admin_password:
        email = s.admin_email.lower()
        if not db.scalar(select(User.id).where(User.email == email)):
            if len(s.admin_password) < 12:
                log.error("ADMIN_PASSWORD debe tener al menos 12 caracteres; no se creó el administrador.")
            else:
                db.add(User(email=email, full_name="Administrador", password_hash=hash_password(s.admin_password),
                            role=roles["admin"], email_verified_at=now()))
    db.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as session:
        seed(session)
