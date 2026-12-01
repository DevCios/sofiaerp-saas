"""
Configuración centralizada de SOFIA Platform mediante Pydantic Settings.
Garantiza validación estricta de tipos y variables de entorno.
"""
from typing import List
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Fragmentos de valores de ejemplo/por defecto que nunca deben llegar a producción
INSECURE_SECRET_MARKERS = (
    "change_me", "change_in_prod", "change_this", "changeme", "sofia_change_",
    "insecure", "generate_", "sofiaadmin2026", "sofiagateway2026",
)


class Settings(BaseSettings):
    # Identidad y entorno
    PROJECT_NAME: str = "SOFIA Platform"
    VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"
    APP_SECRET_KEY: str = "temporary_insecure_key_must_be_overridden_in_production"
    INTERNAL_SERVICE_KEY: str = ""  # Obligatorio; vacío = acceso interno deshabilitado (falla cerrado)
    
    # Dominios y CORS
    ALLOWED_HOSTS: str = "*"

    # Dominios de la plataforma (ADR-017; usar siempre app.core.domains, nunca escribirlos a mano)
    PLATFORM_DOMAIN: str = "sofiaerp.com"           # servicios: api., auth., admin., gateway., pay. ...
    TENANT_DOMAIN: str = "sofiaerp.com"             # ERPs de clientes: <slug>.sofiaerp.com
    LEGACY_TENANT_DOMAINS: str = "erp.sofiaerp.com"  # siguen resolviendo si existiera algún tenant legacy

    SOFIA_SUPERADMIN_EMAIL: str = "admin@sofiaerp.com"
    SOFIA_SUPERADMIN_PASSWORD: str = ""

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    def get_insecure_secret_errors(self) -> List[str]:
        """Secretos vacíos, cortos o con valores de ejemplo. En producción impiden el arranque."""
        errors: List[str] = []
        checks = {
            "APP_SECRET_KEY": (self.APP_SECRET_KEY, 32),
            "INTERNAL_SERVICE_KEY": (self.INTERNAL_SERVICE_KEY, 32),
            "SOFIA_SUPERADMIN_PASSWORD": (self.SOFIA_SUPERADMIN_PASSWORD, 16),
        }
        for key, (val, min_len) in checks.items():
            low = (val or "").lower()
            if not val or len(val) < min_len or any(m in low for m in INSECURE_SECRET_MARKERS):
                errors.append(f"{key} está vacío, es demasiado corto (<{min_len}) o es un valor de ejemplo")
        return errors

    @property
    def allowed_hosts_list(self) -> List[str]:
        return [h.strip() for h in self.ALLOWED_HOSTS.split(",")]

    # Base de Datos PostgreSQL Central
    DATABASE_URL: str = "postgresql+asyncpg://sofia_admin:sofia_pass@localhost:5432/sofia_central_db"
    
    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # Celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # Autenticación y Criptografía (JWT RS256)
    JWT_ALGORITHM: str = "RS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 480  # 8 horas
    JWT_PRIVATE_KEY_PATH: str = "/etc/sofia/keys/jwt_private.pem"
    JWT_PUBLIC_KEY_PATH: str = "/etc/sofia/keys/jwt_public.pem"

    # Almacenamiento y Rutas del Sistema
    SOFIA_FILESTORES_DIR: str = "/var/lib/sofia/filestores"
    SOFIA_BACKUPS_DIR: str = "/var/lib/sofia/backups"
    BACKUP_STORAGE_DRIVER: str = "google_drive"
    GOOGLE_DRIVE_FOLDER_ID: str = ""

    # Control de Capacidad y Concurrencia
    SESSION_INACTIVITY_TIMEOUT_MINUTES: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


settings = Settings()
