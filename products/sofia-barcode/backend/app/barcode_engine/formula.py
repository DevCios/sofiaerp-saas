"""Fórmula del Excel de SOFIA ERP: P = F1 × F2 y dígito verificador EAN-13."""
from dataclasses import dataclass

from app.barcode_engine.formats import BarcodeError, gtin_check_digit

BODY = 12


@dataclass(frozen=True)
class FormulaRow:
    correlative: int  # F1
    factor: int  # F2 realmente usado
    product: str  # P (12 dígitos)
    code: str  # P + dígito verificador


def generate(start: int, end: int, factor: int, *, auto_adjust: bool = True,
             pad_zeros: bool = False, prefix: str = "") -> list[FormulaRow]:
    """
    Genera los códigos de start a end. Con prefijo, P ocupa los dígitos restantes.

    auto_adjust: cuando F1×F2 no cabe, quita el último dígito a F2 (regla del Excel).
    Sin él, se lanza un error. P nunca se trunca.
    """
    if start < 1 or end < start:
        raise BarcodeError("El rango del correlativo no es válido.")
    if factor < 1:
        raise BarcodeError("El factor debe ser un entero positivo.")
    if prefix and (not prefix.isdigit() or len(prefix) >= BODY):
        raise BarcodeError("El prefijo debe ser numérico y de menos de 12 dígitos.")
    room = BODY - len(prefix)
    rows: list[FormulaRow] = []
    current = factor
    for f1 in range(start, end + 1):
        product = f1 * current
        while len(str(product)) > room:
            if not auto_adjust:
                raise BarcodeError(
                    f"F1={f1}: {f1} × {current} = {product} supera los {room} dígitos disponibles."
                )
            current //= 10
            if current == 0:
                raise BarcodeError(f"F1={f1}: el correlativo ya no cabe en {room} dígitos.")
            product = f1 * current
        text = str(product)
        if len(text) < room:
            if not pad_zeros:
                raise BarcodeError(
                    f"F1={f1}: {f1} × {current} = {product} tiene menos de {room} dígitos. "
                    "Usa un factor mayor o activa el relleno con ceros."
                )
            text = text.zfill(room)
        body = prefix + text
        rows.append(FormulaRow(f1, current, body, body + gtin_check_digit(body)))
    return rows


def segments(rows: list[FormulaRow]) -> list[dict]:
    """Tramos de correlativos que comparten factor, para informarlos al usuario."""
    out: list[dict] = []
    for row in rows:
        if out and out[-1]["factor"] == row.factor:
            out[-1]["to"] = row.correlative
        else:
            out.append({"factor": row.factor, "from": row.correlative, "to": row.correlative})
    return out
