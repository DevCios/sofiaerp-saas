"""Identificadores públicos con prefijo y orden temporal: po_…, evt_…, site_…, job_….

Formato: <prefijo>_<10 caracteres de tiempo en base 62><14 aleatorios en base 62> = 24 caracteres tras el prefijo.
Ordenables por creación, sin información sensible y difíciles de adivinar (~83 bits aleatorios).
"""
import secrets
import time

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _base62(value: int, width: int) -> str:
    chars = []
    for _ in range(width):
        value, rem = divmod(value, 62)
        chars.append(_ALPHABET[rem])
    return "".join(reversed(chars))


def new_id(prefix: str) -> str:
    if not prefix.isalnum():
        raise ValueError("El prefijo debe ser alfanumérico")
    millis = int(time.time() * 1000)
    rand = "".join(secrets.choice(_ALPHABET) for _ in range(14))
    return f"{prefix}_{_base62(millis, 10)}{rand}"
