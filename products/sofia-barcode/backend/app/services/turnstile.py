"""Comprobación anti-bots de Cloudflare Turnstile."""
import json
import logging
import urllib.parse
import urllib.request

from app.core.config import get_settings
from app.core.errors import AppError

URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
log = logging.getLogger(__name__)


def _ask(secret: str, token: str, ip: str) -> dict:
    data = urllib.parse.urlencode({"secret": secret, "response": token, "remoteip": ip}).encode()
    with urllib.request.urlopen(URL, data=data, timeout=8) as response:  # noqa: S310 (URL fija)
        return json.load(response)


def verify(token: str, ip: str) -> None:
    """Sin claves configuradas no hace nada. Con claves, ante cualquier duda rechaza."""
    settings = get_settings()
    if not settings.turnstile_enabled:
        return
    if not token:
        raise AppError("Completa la comprobación de seguridad.", 400, "captcha")
    try:
        result = _ask(settings.turnstile_secret_key, token, ip)
    except (OSError, ValueError) as error:
        log.warning("Turnstile no responde: %s", error)
        raise AppError("No pudimos comprobar que no eres un robot. Inténtalo en un momento.",
                       503, "captcha_no_disponible") from error
    if not result.get("success"):
        log.info("Turnstile rechazó un registro: %s", result.get("error-codes"))
        raise AppError("La comprobación de seguridad no fue válida. Inténtalo otra vez.", 400, "captcha")
