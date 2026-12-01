"""Firma HMAC de eventos entre servicios SOFIA (docs/api/events.md, mismo esquema que ADR-016).

    X-Sofia-Timestamp: <unix>
    X-Sofia-Signature: sha256=<HMAC-SHA256(secreto, "<timestamp>.<cuerpo>")>

El secreto es propio de cada receptor; nunca viaja. Una firma solo vale para ese cuerpo y durante la ventana.
"""
import hashlib
import hmac
import time

TIMESTAMP_HEADER = "X-Sofia-Timestamp"
SIGNATURE_HEADER = "X-Sofia-Signature"
EVENT_ID_HEADER = "X-Sofia-Event-Id"
DEFAULT_MAX_SKEW_SECONDS = 300


def _digest(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), timestamp.encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, timestamp: int | None = None) -> dict[str, str]:
    """Cabeceras firmadas para enviar `body` (bytes exactos que se transmitirán)."""
    if not secret:
        raise ValueError("Secreto de firma vacío")
    ts = str(int(timestamp if timestamp is not None else time.time()))
    return {TIMESTAMP_HEADER: ts, SIGNATURE_HEADER: f"sha256={_digest(secret, ts, body)}"}


def verify(secret: str, body: bytes, timestamp: str | None, signature: str | None,
           now: float | None = None, max_skew: int = DEFAULT_MAX_SKEW_SECONDS) -> bool:
    """True solo si la firma corresponde a este cuerpo y el timestamp está dentro de la ventana."""
    if not secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > max_skew:
        return False
    expected = f"sha256={_digest(secret, str(ts), body)}"
    return hmac.compare_digest(expected, signature.strip())
