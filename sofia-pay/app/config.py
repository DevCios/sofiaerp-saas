"""Configuración por variables de entorno (/etc/sofia/pay.env en core-01). Falla cerrado en producción."""
import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    ENVIRONMENT: str = "development"          # development | test | production
    LOG_LEVEL: str = "INFO"
    DATABASE_URL: str = "postgresql+asyncpg://pay_app@127.0.0.1:5432/sofia_pay"

    # URL pública del servicio: notification_url y páginas de retorno de Mercado Pago
    PUBLIC_BASE_URL: str = "https://sofiapay.app"

    # Mercado Pago. Las credenciales se leen por referencia: payment_accounts.credentials_ref = "MP_PROD"
    # → variables MP_PROD_ACCESS_TOKEN y MP_PROD_WEBHOOK_SECRET.
    MP_API_BASE: str = "https://api.mercadopago.com"
    MP_ENVIRONMENT: str = "test"              # test | prod: qué cuenta por defecto se usa
    MP_COLLECTOR_ID: str = ""                 # user id de la cuenta receptora; si se define, se exige en cada pago
    WEBHOOK_MAX_SKEW_SECONDS: int = 300

    # Outbox (ADR-019)
    OUTBOX_ENABLED: bool = True
    OUTBOX_POLL_SECONDS: float = 2.0
    OUTBOX_BATCH: int = 20
    OUTBOX_MAX_ATTEMPTS: int = 12
    PENDING_POLL_AFTER_SECONDS: int = 600     # consultar a Mercado Pago órdenes pendientes sin webhook
    HTTP_TIMEOUT_SECONDS: float = 15.0

    # OAuth multi-negocio de Mercado Pago y Consola Admin (opcionales: si están vacíos, se mantienen cerrados)
    SOFIA_PAY_MASTER_KEY: str = ""
    MP_OAUTH_CLIENT_ID: str = ""
    MP_OAUTH_CLIENT_SECRET: str = ""
    ADMIN_PASSWORD: str = ""

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def secret(ref: str, suffix: str) -> str:
    """Lee un secreto por referencia (p. ej. ref='MP_PROD', suffix='ACCESS_TOKEN'). Nunca se guarda en la base."""
    return (os.environ.get(f"{ref}_{suffix}") or "").strip()


def startup_problems(settings: Settings, refs: list[str], consumer_refs: list[str]) -> list[str]:
    """Secretos ausentes o demasiado cortos. En producción impiden arrancar."""
    problems = []
    for ref in refs:
        for suffix in ("ACCESS_TOKEN", "WEBHOOK_SECRET"):
            if len(secret(ref, suffix)) < 16:
                problems.append(f"{ref}_{suffix} vacío o demasiado corto")
    for ref in consumer_refs:
        if len((os.environ.get(ref) or "").strip()) < 32:
            problems.append(f"{ref} (secreto de notificación de un consumidor) vacío o < 32 caracteres")
    if settings.is_production and not settings.PUBLIC_BASE_URL.startswith("https://"):
        problems.append("PUBLIC_BASE_URL debe usar https en producción")
    return problems
