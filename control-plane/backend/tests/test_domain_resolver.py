"""
Pruebas del resolvedor de dominios (ADR-017): <slug>.sofiaerp.com para clientes, dominios legacy en
transición y nombres reservados que nunca puede tomar un tenant.
"""
import pytest

from app.core import domains
from app.services.domain_service import DomainService


@pytest.fixture(autouse=True)
def _domains(monkeypatch):
    monkeypatch.setattr(domains.settings, "PLATFORM_DOMAIN", "sofiaerp.com")
    monkeypatch.setattr(domains.settings, "TENANT_DOMAIN", "sofiaerp.com")
    monkeypatch.setattr(domains.settings, "LEGACY_TENANT_DOMAINS", "erp.sofiaerp.com")


def test_tenant_subdomain_on_primary_domain():
    assert domains.slug_from_host("avantgarde.sofiaerp.com") == "avantgarde"
    assert domains.slug_from_host("Minera-Andina.SOFIAERP.com:443") == "minera-andina"
    assert domains.tenant_url("avantgarde") == "https://avantgarde.sofiaerp.com"
    assert domains.tenant_url("avantgarde", "/web") == "https://avantgarde.sofiaerp.com/web"


def test_legacy_domains_keep_resolving():
    assert domains.slug_from_host("constructora.erp.sofiaerp.com") == "constructora"
    assert domains.slug_from_host("minera-andina.sofiaerp.com") == "minera-andina"


def test_services_and_foreign_hosts_are_never_tenants():
    for host in ("api.sofiaerp.com", "gateway.sofiaerp.com", "admin.sofiaerp.com", "mail.sofiaerp.com",
                 "pay.sofiaerp.com", "sofiaerp.com", "avantgarde.hazte.app", "erp.empresa.pe",
                 "malicious-site.com", "avantgarde.sofiaerp.com.evil.com",
                 "a.b.sofiaerp.com", "evilsofiaerp.com", ""):
        assert domains.slug_from_host(host) is None, host


def test_changing_tenant_domain_is_only_configuration(monkeypatch):
    monkeypatch.setattr(domains.settings, "TENANT_DOMAIN", "nuevo-dominio.pe")
    monkeypatch.setattr(domains.settings, "LEGACY_TENANT_DOMAINS", "sofiaerp.com")
    assert domains.slug_from_host("avantgarde.nuevo-dominio.pe") == "avantgarde"
    assert domains.slug_from_host("avantgarde.sofiaerp.com") == "avantgarde"
    assert domains.tenant_url("avantgarde") == "https://avantgarde.nuevo-dominio.pe"


def test_slug_rules():
    assert domains.slug_error("avantgarde") is None
    for reserved in ("api", "gateway", "tienda", "mail", "admin", "www", "ns1"):
        assert domains.slug_error(reserved) == "RESERVED"
    for bad in ("ab", "-x-y", "a_b", "con espacio", "x" * 64, "doble--guion"):
        assert domains.slug_error(bad) == "INVALID_FORMAT", bad


def test_verification_token_generation():
    token = DomainService.generate_verification_token()
    assert token.startswith("sofia-verification-")
    assert len(token) > 30
