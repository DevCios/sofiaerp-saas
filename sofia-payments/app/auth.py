"""Autenticación de productos consumidores: Authorization: Bearer spk_<api_key_id>_<secreto>."""
import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConsumerApp


def new_api_key() -> tuple[str, str, str]:
    """Devuelve (clave completa para entregar UNA vez, api_key_id, hash del secreto)."""
    key_id = secrets.token_hex(6)
    raw = secrets.token_urlsafe(32)
    return f"spk_{key_id}_{raw}", key_id, hashlib.sha256(raw.encode()).hexdigest()


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Credencial inválida",
                         headers={"WWW-Authenticate": "Bearer"})


async def authenticate(request: Request, session: AsyncSession) -> ConsumerApp:
    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith("spk_"):
        raise _unauthorized()
    try:
        _, key_id, raw = token.split("_", 2)
    except ValueError:
        raise _unauthorized() from None
    consumer = (await session.execute(select(ConsumerApp).where(ConsumerApp.api_key_id == key_id))).scalar_one_or_none()
    candidate = hashlib.sha256(raw.encode()).hexdigest()
    # Comparación en tiempo constante también cuando la clave no existe
    if consumer is None:
        hmac.compare_digest(candidate, "0" * 64)
        raise _unauthorized()
    if not hmac.compare_digest(candidate, consumer.api_key_hash) or not consumer.is_active:
        raise _unauthorized()
    return consumer


def require_scope(consumer: ConsumerApp, scope: str) -> None:
    if scope not in (consumer.scopes or []):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"El producto no tiene el permiso {scope}")
