import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()
# Hash de relleno: verificar tarda lo mismo exista o no la cuenta
_DUMMY = _hasher.hash("sin-cuenta")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        ok = _hasher.verify(hashed or _DUMMY, password)
    except (VerificationError, InvalidHashError):
        return False
    return ok and hashed is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
