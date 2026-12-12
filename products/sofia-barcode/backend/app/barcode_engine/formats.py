"""Formatos soportados: validación, dígito verificador y patrón de barras."""
import re
from dataclasses import dataclass

import barcode


class BarcodeError(ValueError):
    """Entrada que no se puede convertir en un código válido."""


def gtin_check_digit(body: str) -> str:
    """Dígito verificador GS1 (EAN-8, EAN-13, UPC-A, ITF-14): pesos 3 y 1 desde la derecha."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return str((10 - total % 10) % 10)


@dataclass(frozen=True)
class Format:
    key: str
    name: str
    body_len: int | None  # dígitos sin verificador (None: longitud libre)
    pattern: str
    hint: str
    lib: str
    quiet_modules: int  # zona de silencio mínima a cada lado
    gs1: bool = False  # su uso comercial requiere un número asignado por GS1
    max_len: int = 48


FORMATS: dict[str, Format] = {
    f.key: f
    for f in (
        Format("ean13", "EAN-13", 12, r"\d+", "12 dígitos (o 13 con verificador)", "ean13", 11, True),
        Format("ean8", "EAN-8", 7, r"\d+", "7 dígitos (u 8 con verificador)", "ean8", 7, True),
        Format("upca", "UPC-A", 11, r"\d+", "11 dígitos (o 12 con verificador)", "upca", 9, True),
        Format("itf14", "ITF-14", 13, r"\d+", "13 dígitos (o 14 con verificador)", "itf", 10, True),
        Format("code128", "Code 128", None, r"[\x20-\x7e]+", "Texto ASCII", "code128", 10),
        Format("code39", "Code 39", None, r"[0-9A-Z\-. $/+%]+", "Mayúsculas, números y - . $ / + % espacio", "code39", 10, max_len=32),
        Format("codabar", "Codabar", None, r"([A-D])?[0-9\-$:/.+]+([A-D])?", "Números y - $ : / . +, inicio y fin A-D", "codabar", 10, max_len=32),
    )
}


def get_format(key: str) -> Format:
    try:
        return FORMATS[key]
    except KeyError:
        raise BarcodeError(f"Formato no soportado: {key}") from None


def normalize(key: str, value: str) -> str:
    """Valida la entrada y devuelve el código final (con verificador si corresponde)."""
    fmt = get_format(key)
    value = (value or "").strip(" \t\r\n")
    if key == "code39":
        value = value.upper()
    if not value:
        raise BarcodeError("El código está vacío.")
    if len(value) > fmt.max_len:
        raise BarcodeError(f"{fmt.name} admite como máximo {fmt.max_len} caracteres.")
    if not re.fullmatch(fmt.pattern, value):
        raise BarcodeError(f"Caracteres no válidos para {fmt.name}. Esperado: {fmt.hint}.")
    if fmt.body_len:
        if len(value) == fmt.body_len:
            return value + gtin_check_digit(value)
        if len(value) == fmt.body_len + 1:
            expected = gtin_check_digit(value[:-1])
            if value[-1] != expected:
                raise BarcodeError(f"Dígito verificador incorrecto: debería ser {expected}.")
            return value
        raise BarcodeError(f"{fmt.name} necesita {fmt.hint}; llegaron {len(value)}.")
    if key == "codabar":
        start = value[0] if value[0] in "ABCD" else "A"
        stop = value[-1] if value[-1] in "ABCD" else "A"
        middle = value.strip("ABCD")
        return f"{start}{middle}{stop}"
    return value


def modules(key: str, code: str) -> str:
    """Patrón de módulos ('1' barra, '0' espacio) sin zonas de silencio."""
    fmt = get_format(key)
    cls = barcode.get_barcode_class(fmt.lib)
    if key in ("ean13", "ean8", "upca"):
        symbol = cls(code[:-1])
    elif key == "code39":
        symbol = cls(code, add_checksum=False)
    else:
        symbol = cls(code)
    built = symbol.build()[0]
    # python-barcode marca las barras de guarda con 'G'
    return built.replace("G", "1")
