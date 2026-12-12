"""Límite de solicitudes en memoria (un proceso). NGINX añade otro límite por IP."""
import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError

_hits: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def client_ip(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def check(key: str, limit: int, window: float = 60.0) -> None:
    if get_settings().environment == "test":
        return
    now = time.monotonic()
    with _lock:
        bucket = _hits[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            raise AppError("Demasiadas solicitudes. Espera un momento.", 429, "demasiadas_solicitudes")
        bucket.append(now)
