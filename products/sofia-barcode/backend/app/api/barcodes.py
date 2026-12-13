"""Generación, consulta y descarga de códigos. Cada usuario solo ve los suyos."""
import base64
import json
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.barcode_engine import formula
from app.barcode_engine.formats import FORMATS, normalize
from app.barcode_engine.render import RenderOptions, to_png, to_sample_png, to_svg
from app.core import ratelimit
from app.core.db import get_db
from app.core.errors import AppError
from app.models import BarcodeGeneration, BarcodeItem, GenerationItem, User, now
from app.services import exports, generation, plans, settings
from app.services.generation import Candidate

router = APIRouter(prefix="/barcodes", tags=["Códigos"])
MAX_REQUEST = 50_000
MEDIA = {"png": "image/png", "svg": "image/svg+xml", "pdf": "application/pdf", "zip": "application/zip",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class Value(BaseModel):
    format: str
    value: str = Field(max_length=64)


class Single(Value):
    label: str = Field("", max_length=120)


class Preview(Value):
    options: RenderOptions = RenderOptions()


class Bulk(BaseModel):
    method: Literal["list", "range", "formula"]
    format: str = "ean13"
    dry_run: bool = False
    values: list[str] = Field(default_factory=list, max_length=MAX_REQUEST)
    # range y formula
    start: int = Field(1, ge=0, le=10**15)
    end: int | None = Field(None, ge=0, le=10**15)
    quantity: int | None = Field(None, ge=1, le=MAX_REQUEST)
    prefix: str = Field("", max_length=40)
    pad: int = Field(0, ge=0, le=40, description="range: rellenar el número con ceros hasta este ancho")
    # formula
    factor: int | None = Field(None, ge=1, le=10**15)
    auto_adjust: bool = True
    pad_zeros: bool = False


class Export(BaseModel):
    type: Literal["zip", "pdf", "xlsx"]
    ids: list[int] = Field(default_factory=list, max_length=MAX_REQUEST)
    generation_id: int | None = None
    offset: int = Field(0, ge=0)
    limit: int | None = Field(None, ge=1, le=MAX_REQUEST)
    image: Literal["png", "svg"] = "png"
    options: RenderOptions = RenderOptions()
    sheet: exports.Sheet = exports.Sheet()


def item_out(item: BarcodeItem) -> dict:
    return {"id": item.id, "code": item.code, "format": item.format, "label": item.label,
            "correlative": item.correlative, "created_at": item.created_at}


def own_item(db: Session, user: User, item_id: int) -> BarcodeItem:
    item = db.get(BarcodeItem, item_id)
    if not item or item.user_id != user.id:
        raise AppError("Código no encontrado.", 404, "no_encontrado")
    return item


def attachment(data, kind: str, name: str) -> Response:
    return Response(data, media_type=MEDIA[kind],
                    headers={"Content-Disposition": f'attachment; filename="{name}.{kind}"'})


def parse_options(raw: str | None) -> RenderOptions:
    if not raw:
        return RenderOptions()
    try:
        return RenderOptions(**json.loads(raw))
    except (ValueError, TypeError) as exc:
        raise AppError(f"Opciones de imagen no válidas: {exc}"[:200], 422, "datos_invalidos") from None


def candidates(body: Bulk) -> list[Candidate]:
    if body.method == "list":
        return [Candidate(v) for v in body.values if v.strip()]
    if body.end is None and body.quantity is None:
        raise AppError("Indica el correlativo final o la cantidad.", 422, "datos_invalidos")
    end = body.end if body.end is not None else body.start + body.quantity - 1
    if end < body.start:
        raise AppError("El correlativo final es menor que el inicial.", 422, "datos_invalidos")
    if end - body.start + 1 > MAX_REQUEST:
        raise AppError(f"Máximo {MAX_REQUEST:,} códigos por solicitud.", 422, "lote_grande")
    if body.method == "formula":
        if body.factor is None:
            raise AppError("Indica el factor (F2).", 422, "datos_invalidos")
        if body.format != "ean13":
            raise AppError("La fórmula del Excel genera códigos EAN-13.", 422, "datos_invalidos")
        rows = formula.generate(body.start, end, body.factor, auto_adjust=body.auto_adjust,
                                pad_zeros=body.pad_zeros, prefix=body.prefix)
        return [Candidate(r.code, correlative=r.correlative) for r in rows]
    return [Candidate(f"{body.prefix}{str(n).zfill(body.pad)}", correlative=n) for n in range(body.start, end + 1)]


def formula_generation(db: Session, user: User, generation_id: int) -> tuple[str, list[formula.FormulaRow]] | None:
    """Recalcula las filas de una generación por fórmula a partir de sus parámetros."""
    gen = db.get(BarcodeGeneration, generation_id)
    if not gen or gen.user_id != user.id:
        raise AppError("Generación no encontrada.", 404, "no_encontrado")
    if gen.method != "formula":
        return None
    p = gen.params
    end = p["end"] if p["end"] is not None else p["start"] + p["quantity"] - 1
    rows = formula.generate(p["start"], end, p["factor"], auto_adjust=p["auto_adjust"],
                            pad_zeros=p["pad_zeros"], prefix=p["prefix"])
    return p["prefix"], rows


def run(db: Session, user: User, fmt: str, method: str, params: dict, cands: list[Candidate], dry_run: bool) -> dict:
    ratelimit.check(f"generate:{user.id}", 60)
    prepared = generation.prepare(db, fmt, cands)
    if dry_run:
        return {"dry_run": True, **generation.preview(db, user, fmt, prepared)}
    return generation.commit(db, user, fmt, method, params, prepared)


@router.get("/formats")
def formats(db: Session = Depends(get_db)):
    disabled = settings.get(db, "disabled_formats")
    return [{"key": f.key, "name": f.name, "hint": f.hint, "gs1": f.gs1, "enabled": f.key not in disabled}
            for f in FORMATS.values()]


@router.post("/validate")
def validate(body: Value, user: User = Depends(current_user)):
    return {"valid": True, "code": normalize(body.format, body.value)}


@router.post("/preview")
def preview(body: Preview, user: User = Depends(current_user)):
    """Vista previa marcada como muestra: no guarda el código ni consume."""
    ratelimit.check(f"preview:{user.id}", 120)
    code = normalize(body.format, body.value)
    data = base64.b64encode(to_sample_png(body.format, code, body.options)).decode()
    return {"code": code, "image": f"data:image/png;base64,{data}"}


@router.post("", status_code=201)
def create(body: Single, user: User = Depends(verified_user), db: Session = Depends(get_db)):
    return run(db, user, body.format, "single", {}, [Candidate(body.value, body.label)], False)


@router.post("/bulk")
def bulk(body: Bulk, user: User = Depends(verified_user), db: Session = Depends(get_db)):
    params = body.model_dump(exclude={"values", "dry_run"})
    return run(db, user, body.format, body.method, params, candidates(body), body.dry_run)


@router.post("/bulk/import")
def bulk_import(file: UploadFile = File(), format: str = Form("ean13"), dry_run: bool = Form(False),
                user: User = Depends(verified_user), db: Session = Depends(get_db)):
    data = file.file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise AppError("El archivo supera los 5 MB.", 413, "archivo_grande")
    cands = generation.read_excel(data, plans.quota(db, user).plan.max_batch)
    return run(db, user, format, "import", {"file": (file.filename or "")[:120]}, cands, dry_run)


@router.get("")
def mine(q: str = Query("", max_length=64), format: str = Query("", max_length=10),
         generation_id: int | None = None, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=100),
         user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(BarcodeItem).where(BarcodeItem.user_id == user.id)
    if generation_id:
        query = query.join(GenerationItem, GenerationItem.item_id == BarcodeItem.id).where(
            GenerationItem.generation_id == generation_id)
    if q:
        query = query.where(BarcodeItem.code.contains(q, autoescape=True)
                            | BarcodeItem.label.contains(q, autoescape=True))
    if format:
        query = query.where(BarcodeItem.format == format)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(BarcodeItem.id.desc()).offset((page - 1) * size).limit(size))
    return {"total": total, "page": page, "size": size, "items": [item_out(i) for i in rows]}


@router.get("/history")
def history(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = plans.quota(db, user)
    q.require("history", "el historial de generaciones")
    query = select(BarcodeGeneration).where(BarcodeGeneration.user_id == user.id)
    if q.plan.history_days:
        query = query.where(BarcodeGeneration.created_at >= now() - timedelta(days=q.plan.history_days))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(BarcodeGeneration.id.desc()).offset((page - 1) * size).limit(size))
    return {"total": total, "page": page, "size": size,
            "items": [{"id": g.id, "method": g.method, "format": g.format, "total": g.total,
                       "new_units": g.new_units, "created_at": g.created_at} for g in rows]}


@router.get("/generations/{generation_id}/rows")
def generation_rows(generation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Columnas F1, F2, P, N y código de una generación por fórmula."""
    found = formula_generation(db, user, generation_id)
    if not found:
        raise AppError("Esta generación no se hizo con la fórmula.", 404, "no_encontrado")
    return {"rows": [{"f1": r.correlative, "f2": r.factor, "p": r.product, "n": int(r.code[-1]), "code": r.code}
                     for r in found[1]]}


@router.post("/export")
def export(body: Export, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ratelimit.check(f"export:{user.id}", 20)
    q = plans.quota(db, user)
    if body.type == "pdf":
        q.require("pdf", "la descarga en PDF")
    if body.type == "xlsx":
        q.require("excel", "la exportación a Excel")
    if body.type == "zip":
        q.require(body.image, f"la descarga {body.image.upper()}")
    if body.type == "xlsx" and body.generation_id:
        found = formula_generation(db, user, body.generation_id)
        if found:
            return attachment(exports.formula_excel(found[1], found[0]), "xlsx", "codigos")
    query = select(BarcodeItem).where(BarcodeItem.user_id == user.id)
    if body.generation_id:
        query = (query.join(GenerationItem, GenerationItem.item_id == BarcodeItem.id)
                 .where(GenerationItem.generation_id == body.generation_id).order_by(GenerationItem.position))
    elif body.ids:
        query = query.where(BarcodeItem.id.in_(body.ids)).order_by(BarcodeItem.id)
    else:
        query = query.order_by(BarcodeItem.id)
    query = query.offset(body.offset).limit(body.limit or exports.LIMITS[body.type] + 1)
    items = list(db.scalars(query))
    if body.type == "zip":
        return attachment(exports.images_zip(items, body.image, body.options), "zip", "codigos")
    if body.type == "pdf":
        return attachment(exports.labels_pdf(items, body.sheet, body.options), "pdf", "etiquetas")
    return attachment(exports.excel(items), "xlsx", "codigos")


@router.get("/{item_id}/image")
def image(item_id: int, type: Literal["png", "svg"] = "svg", options: str | None = Query(None, max_length=600),
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = own_item(db, user, item_id)
    plans.quota(db, user).require(type, f"la descarga {type.upper()}")
    opts = parse_options(options)
    data = to_png(item.format, item.code, opts) if type == "png" else to_svg(item.format, item.code, opts)
    return Response(data, media_type=MEDIA[type], headers={"Cache-Control": "private, max-age=300"})


@router.get("/{item_id}/download")
def download(item_id: int, type: Literal["png", "svg", "pdf"] = "png",
             options: str | None = Query(None, max_length=600),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Volver a descargar nunca consume unidades."""
    item = own_item(db, user, item_id)
    plans.quota(db, user).require(type, f"la descarga {type.upper()}")
    opts = parse_options(options)
    if type == "pdf":
        data = exports.single_pdf(item, opts)
    else:
        data = to_png(item.format, item.code, opts) if type == "png" else to_svg(item.format, item.code, opts)
    return attachment(data, type, f"{item.format}_{exports.safe_name(item.code)}")
