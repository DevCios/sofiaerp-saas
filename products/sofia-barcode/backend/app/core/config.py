"""Configuración por variables de entorno (ver .env.example)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # development | test | production
    database_url: str = "postgresql+psycopg://barcode:barcode@db:5432/barcode"
    public_url: str = "http://localhost:8080"
    allowed_origins: str = ""  # separados por coma; vacío = solo public_url
    session_days: int = 14
    admin_email: str = ""
    admin_password: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "SOFIA BARCODE <no-reply@sofiaerp.com>"
    require_email_verification: bool | None = None  # por defecto: solo si hay SMTP
    turnstile_site_key: str = ""
    turnstile_secret_key: str = ""
    payments_sandbox: bool = False
    payments_sandbox_secret: str = ""

    @property
    def production(self) -> bool:
        return self.environment == "production"

    @property
    def origins(self) -> list[str]:
        raw = self.allowed_origins or self.public_url
        return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]

    @property
    def verification_required(self) -> bool:
        if self.require_email_verification is None:
            return bool(self.smtp_host)
        return self.require_email_verification

    @property
    def turnstile_enabled(self) -> bool:
        return bool(self.turnstile_site_key and self.turnstile_secret_key)

    @property
    def sandbox_enabled(self) -> bool:
        # El entorno de pruebas de pagos nunca se activa en producción
        return self.payments_sandbox and not self.production and len(self.payments_sandbox_secret) >= 16


@lru_cache
def get_settings() -> Settings:
    return Settings()
