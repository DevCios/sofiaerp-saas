"""Cifrado simétrico autenticado (Fernet AES-128-CBC + HMAC-SHA256) para tokens OAuth y secretos en BD."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(RuntimeError):
    """Error de cifrado/descifrado (clave maestra ausente o token alterado)."""


def _fernet(master_key: str) -> Fernet:
    raw = (master_key or "").strip()
    if len(raw) < 16:
        raise CryptoError("SOFIA_PAY_MASTER_KEY debe tener al menos 16 caracteres")
    # Deriva una clave Fernet válida de 32 bytes determinísticamente desde el secreto maestro
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str, master_key: str) -> str:
    if not plaintext:
        return ""
    return _fernet(master_key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str | None, master_key: str) -> str:
    if not ciphertext:
        return ""
    try:
        return _fernet(master_key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise CryptoError("No se pudo descifrar el secreto almacenado") from exc
