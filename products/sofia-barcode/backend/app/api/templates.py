"""Plantillas de etiquetas: las del sistema (solo lectura) y las propias."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.barcode_engine.render import RenderOptions
from app.core.db import get_db
from app.core.errors import AppError
from app.models import BarcodeTemplate, User
from app.services import plans
from app.services.exports import Sheet

router = APIRouter(prefix="/templates", tags=["Plantillas"])


class Template(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    sheet: Sheet
    options: RenderOptions = RenderOptions()


def out(t: BarcodeTemplate) -> dict:
    return {"id": t.id, "name": t.name, "system": t.user_id is None, **t.config}


def own(db: Session, user: User, template_id: int) -> BarcodeTemplate:
    row = db.get(BarcodeTemplate, template_id)
    if not row or row.user_id != user.id:
        raise AppError("Plantilla no encontrada.", 404, "no_encontrado")
    return row


def require_custom(db: Session, user: User) -> None:
    plans.quota(db, user).require("custom_templates", "plantillas personalizadas")


@router.get("")
def index(user: User = Depends(current_user), db: Session = Depends(get_db)):
    plans.quota(db, user).require("templates", "plantillas de etiquetas")
    rows = db.scalars(select(BarcodeTemplate).where(
        BarcodeTemplate.user_id.is_(None) | (BarcodeTemplate.user_id == user.id)).order_by(BarcodeTemplate.id))
    return [out(t) for t in rows]


@router.post("", status_code=201)
def create(body: Template, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_custom(db, user)
    row = BarcodeTemplate(user_id=user.id, name=body.name,
                          config={"sheet": body.sheet.model_dump(), "options": body.options.model_dump()})
    db.add(row)
    db.commit()
    return out(row)


@router.put("/{template_id}")
def replace(template_id: int, body: Template, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_custom(db, user)
    row = own(db, user, template_id)
    row.name, row.config = body.name, {"sheet": body.sheet.model_dump(), "options": body.options.model_dump()}
    db.commit()
    return out(row)


@router.delete("/{template_id}")
def delete(template_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own(db, user, template_id))
    db.commit()
    return {"ok": True}
