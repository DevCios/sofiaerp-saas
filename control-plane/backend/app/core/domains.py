"""
Fuente única de dominios de SOFIA Platform (ADR-017).

- PLATFORM_DOMAIN: servicios de la plataforma (api., auth., admin., gateway., tienda. ...).
- TENANT_DOMAIN: ERPs de clientes, uno por subdominio: https://<slug>.<TENANT_DOMAIN>.
- LEGACY_TENANT_DOMAINS: dominios de clientes anteriores que siguen resolviendo durante la transición.

Ningún módulo debe escribir un dominio a mano: se usa este archivo (o la variable de entorno
equivalente en Odoo, SOFIA_TENANT_DOMAIN). Cambiar de dominio = cambiar variables de entorno.
"""
import re
from typing import List, Optional

from app.core.config import settings

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SLUG_MIN_LEN = 3
SLUG_MAX_LEN = 63

# Subdominios que nunca puede tomar un cliente: servicios actuales, futuros y nombres sensibles.
# Un servicio nuevo de la plataforma se agrega aquí ANTES de publicarlo.
RESERVED_SLUGS = frozenset({
    # Servicios de la plataforma
    "admin", "api", "app", "auth", "gateway", "tienda", "docs", "mcp", "status", "portal",
    "control-plane", "billing", "pagos", "pay", "checkout", "cdn", "static", "assets", "media",
    "files", "ws", "websocket", "pos", "erp", "sso", "login", "oauth", "id", "accounts", "dashboard",
    # Correo y DNS (ADR-017: Stalwart, PowerDNS)
    "mail", "smtp", "imap", "pop", "pop3", "webmail", "mx", "autoconfig", "autodiscover",
    "ns", "ns1", "ns2", "ns3", "dns", "dkim", "mta-sts",
    # Marca, soporte y entornos
    "www", "sofia", "sofiaerp", "hazte", "root", "support", "soporte", "help", "ayuda", "blog",
    "dev", "test", "demo", "staging", "stage", "qa", "sandbox", "preview", "prod", "beta",
    "internal", "localhost", "postmaster", "abuse", "security", "noc",
})


def _clean_domain(value: str) -> str:
    return (value or "").strip().lower().strip(".")


def platform_domain() -> str:
    return _clean_domain(settings.PLATFORM_DOMAIN)


def tenant_domain() -> str:
    return _clean_domain(settings.TENANT_DOMAIN)


def legacy_tenant_domains() -> List[str]:
    return [d for d in (_clean_domain(x) for x in settings.LEGACY_TENANT_DOMAINS.split(",")) if d]


def tenant_base_domains() -> List[str]:
    """Dominios bajo los que un subdominio es un tenant, del más largo al más corto
    (así 'x.erp.sofiaerp.com' se evalúa con 'erp.sofiaerp.com' antes que con 'sofiaerp.com')."""
    domains = {tenant_domain(), *legacy_tenant_domains()}
    return sorted((d for d in domains if d), key=len, reverse=True)


def tenant_url(slug: str, path: str = "") -> str:
    return f"https://{slug}.{tenant_domain()}{path}"


def slug_error(slug: str) -> Optional[str]:
    """None si el slug es usable; 'RESERVED' o 'INVALID_FORMAT' si no."""
    clean = (slug or "").strip().lower()
    if clean in RESERVED_SLUGS:
        return "RESERVED"
    if not (SLUG_MIN_LEN <= len(clean) <= SLUG_MAX_LEN) or not SLUG_PATTERN.match(clean):
        return "INVALID_FORMAT"
    return None


def slug_from_host(host: str) -> Optional[str]:
    """Slug del tenant si `host` es <slug>.<dominio de tenants>; None en cualquier otro caso.

    Solo acepta una etiqueta antes del dominio base (nada de 'a.b.hazte.app') y nunca un nombre
    reservado, para que un Host manipulado no pueda apuntar a un servicio de la plataforma.
    """
    clean = (host or "").split(":")[0].strip().lower().rstrip(".")
    for base in tenant_base_domains():
        suffix = "." + base
        if clean.endswith(suffix):
            label = clean[: -len(suffix)]
            if "." in label or slug_error(label):
                return None
            return label
    return None
