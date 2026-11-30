"""
Protección contra fuerza bruta en los inicios de sesión (ADR-016, copia en control-plane y sunat-gateway).

- Máximo 5 intentos fallidos por cuenta y 30 por IP en 15 minutos; después, HTTP 429 hasta que venza la ventana.
- Los contadores viven en Redis (compartidos entre workers y réplicas). Si Redis no responde se usa
  un contador en memoria del proceso: nunca se deja el login sin protección.
- Un inicio de sesión correcto limpia el contador de la cuenta (no el de la IP).
"""
import hashlib
import logging
import time
from typing import Dict, Optional, Tuple

from fastapi import HTTPException, Request, status

_logger = logging.getLogger("sofia.login_guard")

MAX_FAILS_PER_ACCOUNT = 5
MAX_FAILS_PER_IP = 30
WINDOW_SECONDS = 15 * 60


def client_ip(request: Optional[Request]) -> str:
    """IP real del cliente: nginx (edge-router) fija X-Real-IP con $remote_addr."""
    if request is None:
        return "unknown"
    return (
        request.headers.get("x-real-ip")
        or (request.client.host if request.client else "")
        or "unknown"
    )


class LoginGuard:
    def __init__(self, redis_url: Optional[str], namespace: str):
        self._redis_url = redis_url
        self._namespace = namespace
        self._redis = None
        self._redis_down_until = 0.0
        self._memory: Dict[str, Tuple[int, float]] = {}

    def _key(self, kind: str, value: str) -> str:
        digest = hashlib.sha256((value or "").strip().lower().encode("utf-8")).hexdigest()[:32]
        return f"{self._namespace}:login_fail:{kind}:{digest}"

    def _mark_down(self, exc) -> None:
        """Tras un fallo de Redis se usa memoria 60 s (no se espera el timeout en cada intento)."""
        _logger.warning("LoginGuard: Redis no responde (%s); se usa memoria local 60 s.", exc)
        self._redis_down_until = time.time() + 60

    async def _client(self):
        if time.time() < self._redis_down_until:
            return None
        if self._redis is None and self._redis_url:
            try:
                import redis.asyncio as aioredis
                self._redis = aioredis.from_url(self._redis_url, socket_timeout=1, socket_connect_timeout=1)
            except Exception as exc:  # pragma: no cover - depende del entorno
                _logger.warning("LoginGuard: Redis no disponible (%s); se usa memoria local.", exc)
                self._redis_url = None
        return self._redis

    async def _get(self, key: str) -> int:
        client = await self._client()
        if client is not None:
            try:
                value = await client.get(key)
                return int(value or 0)
            except Exception as exc:
                self._mark_down(exc)
        count, expires = self._memory.get(key, (0, 0.0))
        return count if expires > time.time() else 0

    async def _incr(self, key: str) -> None:
        client = await self._client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(key)
                pipe.expire(key, WINDOW_SECONDS, nx=True)
                await pipe.execute()
                return
            except Exception as exc:
                self._mark_down(exc)
        now = time.time()
        count, expires = self._memory.get(key, (0, 0.0))
        if expires <= now:
            count, expires = 0, now + WINDOW_SECONDS
        self._memory[key] = (count + 1, expires)
        if len(self._memory) > 10000:  # evita crecimiento sin límite
            self._memory = {k: v for k, v in self._memory.items() if v[1] > now}

    async def _delete(self, key: str) -> None:
        client = await self._client()
        if client is not None:
            try:
                await client.delete(key)
            except Exception:
                pass
        self._memory.pop(key, None)

    async def check(self, account: str, ip: str) -> None:
        """Lanza HTTP 429 si la cuenta o la IP superaron el máximo de intentos fallidos."""
        if (await self._get(self._key("acct", account)) >= MAX_FAILS_PER_ACCOUNT
                or await self._get(self._key("ip", ip)) >= MAX_FAILS_PER_IP):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Demasiados intentos fallidos. Espera 15 minutos e intenta nuevamente.",
                headers={"Retry-After": str(WINDOW_SECONDS)},
            )

    async def register_failure(self, account: str, ip: str) -> None:
        await self._incr(self._key("acct", account))
        await self._incr(self._key("ip", ip))
        _logger.warning("Inicio de sesión fallido (ip=%s)", ip)

    async def register_success(self, account: str) -> None:
        await self._delete(self._key("acct", account))
