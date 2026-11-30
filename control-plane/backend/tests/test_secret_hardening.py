"""
Pruebas de fallo cerrado ante secretos por defecto o débiles (ADR-015).
"""
from app.core.config import Settings


def test_defaults_are_flagged_as_insecure():
    s = Settings(_env_file=None)
    errors = s.get_insecure_secret_errors()
    keys = " ".join(errors)
    assert "APP_SECRET_KEY" in keys
    assert "INTERNAL_SERVICE_KEY" in keys
    assert "SOFIA_SUPERADMIN_PASSWORD" in keys


def test_example_values_are_rejected():
    s = Settings(
        _env_file=None,
        APP_SECRET_KEY="generate_with_openssl_rand_hex_32_change_in_production",
        INTERNAL_SERVICE_KEY="sofia_internal_mesh_key_change_in_prod_xxxxxxxxx",
        SOFIA_SUPERADMIN_PASSWORD="SofiaAdmin2026!xxxxx",
    )
    assert len(s.get_insecure_secret_errors()) == 3


def test_strong_values_pass():
    s = Settings(
        _env_file=None,
        APP_SECRET_KEY="9f1c2e7a4b8d0f3e6a5c1b9d2e7f4a8c3b6d0e1f",
        INTERNAL_SERVICE_KEY="M3z!tR6#yP8$kN2@wQ5&vD9*jH4^bF7%aa",
        SOFIA_SUPERADMIN_PASSWORD="Un1ca&Larga#Clave2026",
    )
    assert s.get_insecure_secret_errors() == []


def test_internal_key_has_no_public_default():
    assert Settings(_env_file=None).INTERNAL_SERVICE_KEY == ""
