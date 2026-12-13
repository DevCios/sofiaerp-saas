"""Creación de códigos: valida, detecta repetidos y descuenta solo los nuevos."""
import io
from dataclasses import dataclass, field

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.barcode_engine.formats import BarcodeError, get_format, normalize
from app.core.errors import AppError
from app.models import BarcodeGeneration, BarcodeItem, GenerationItem, UsageRecord, User
from app.services import plans, settings

CHUNK = 500
PREVIEW = 20
SAMPLE = 5


@dataclass
class Candidate:
    value: str
    label: str = ""
    correlative: int | None = None


@dataclass
class Prepared:
    codes: dict[str, Candidate] = field(default_factory=dict)  # código final -> origen
    errors: list[dict] = field(default_factory=list)
    repeated_in_batch: int = 0


def prepare(db: Session, fmt: str, candidates: list[Candidate]) -> Prepared:
    get_format(fmt)
    if fmt in settings.get(db, "disabled_formats"):
        raise AppError("Este formato está deshabilitado por el administrador.", 403, "formato_deshabilitado")
    out = Prepared()
    for row, cand in enumerate(candidates, start=1):
        try:
            code = normalize(fmt, cand.value)
        except BarcodeError as exc:
            out.errors.append({"row": row, "value": cand.value[:64], "message": str(exc)})
            continue
        if code in out.codes:
            out.repeated_in_batch += 1
        else:
            cand.label = ILLEGAL_CHARACTERS_RE.sub("", cand.label)[:120]
            out.codes[code] = cand
    return out


def existing(db: Session, user_id: int, fmt: str, codes: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for i in range(0, len(codes), CHUNK):
        rows = db.execute(select(BarcodeItem.code, BarcodeItem.id).where(
            BarcodeItem.user_id == user_id, BarcodeItem.format == fmt, BarcodeItem.code.in_(codes[i:i + CHUNK])))
        found.update({code: item_id for code, item_id in rows})
    return found


def preview(db: Session, user: User, fmt: str, prepared: Prepared) -> dict:
    q = plans.quota(db, user)
    old = existing(db, user.id, fmt, list(prepared.codes))
    new = len(prepared.codes) - len(old)
    return {
        "total": len(prepared.codes), "new": new, "already_owned": len(old),
        "repeated_in_batch": prepared.repeated_in_batch, "errors": prepared.errors[:50],
        "error_count": len(prepared.errors), "remaining": q.remaining, "max_batch": q.plan.max_batch,
        "enough": q.remaining is None or new <= q.remaining,
        "sample": [{"code": c, "correlative": v.correlative, "label": v.label}
                   for c, v in list(prepared.codes.items())[:SAMPLE]],
    }


def commit(db: Session, user: User, fmt: str, method: str, params: dict, prepared: Prepared) -> dict:
    if prepared.errors:
        first = prepared.errors[0]
        raise AppError(f"Hay {len(prepared.errors)} filas con errores. Fila {first['row']}: {first['message']}",
                       422, "codigo_invalido")
    if not prepared.codes:
        raise AppError("No hay códigos que generar.", 422, "sin_datos")
    # Bloquea al usuario para que dos solicitudes a la vez no superen el límite
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    q = plans.quota(db, user)
    if len(prepared.codes) > q.plan.max_batch:
        raise AppError(f"El plan {q.plan.name} permite {q.plan.max_batch:,} códigos por lote.", 403, "lote_grande")
    codes = list(prepared.codes)
    ids = existing(db, user.id, fmt, codes)
    new = [c for c in codes if c not in ids]
    plans.check_can_consume(db, user, q, len(new))

    generation = BarcodeGeneration(user_id=user.id, method=method, format=fmt, params=params,
                                   total=len(codes), new_units=len(new))
    db.add(generation)
    db.flush()
    for i in range(0, len(new), CHUNK):
        items = [BarcodeItem(user_id=user.id, format=fmt, code=c, label=prepared.codes[c].label[:120],
                             correlative=prepared.codes[c].correlative) for c in new[i:i + CHUNK]]
        db.add_all(items)
        db.flush()
        ids.update({item.code: item.id for item in items})
    for i in range(0, len(codes), CHUNK):
        db.execute(insert(GenerationItem), [
            {"generation_id": generation.id, "item_id": ids[c], "position": i + n}
            for n, c in enumerate(codes[i:i + CHUNK])])
    if new:
        db.add(UsageRecord(user_id=user.id, generation_id=generation.id, units=len(new)))
    db.commit()
    after = plans.quota(db, user)
    return {
        "generation_id": generation.id, "total": len(codes), "new": len(new),
        "already_owned": len(codes) - len(new), "repeated_in_batch": prepared.repeated_in_batch,
        "used": after.used, "remaining": after.remaining,
        "items": [{"id": ids[c], "code": c, "format": fmt, "label": prepared.codes[c].label}
                  for c in codes[:PREVIEW]],
    }


def read_excel(data: bytes, limit: int) -> list[Candidate]:
    """Primera hoja: columna A = valor, columna B = etiqueta opcional. Se omite la cabecera."""
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise AppError("No se pudo leer el archivo. Usa un Excel .xlsx.", 422, "archivo_invalido") from None
    out: list[Candidate] = []
    for n, row in enumerate(book.active.iter_rows(values_only=True)):
        value = row[0] if row else None
        if value is None or str(value).strip() == "":
            continue
        if n == 0 and isinstance(value, str) and not any(ch.isdigit() for ch in value):
            continue
        if isinstance(value, float):
            if not value.is_integer():
                raise AppError(f"Fila {n + 1}: el valor {value} no es un número entero.", 422, "archivo_invalido")
            value = int(value)
        label = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
        out.append(Candidate(str(value).strip(), label))
        if len(out) > limit:
            raise AppError(f"El archivo supera las {limit:,} filas que admite tu plan.", 403, "lote_grande")
    if not out:
        raise AppError("El archivo no tiene datos en la columna A.", 422, "sin_datos")
    return out
