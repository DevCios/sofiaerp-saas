"""
Pruebas de ADR-016: bloqueo por intentos fallidos, JWT RS256 obligatorio en producción y firma HMAC
del webhook de pedidos Mercado Wanka.
"""
import importlib.util
import pathlib

import pytest
from fastapi import HTTPException

from app.core import login_guard as lg
from app.core import security


@pytest.mark.asyncio
async def test_account_locked_after_max_failures():
    guard = lg.LoginGuard(None, "test")
    for _ in range(lg.MAX_FAILS_PER_ACCOUNT):
        await guard.check("user@example.com", "10.0.0.1")
        await guard.register_failure("user@example.com", "10.0.0.1")
    with pytest.raises(HTTPException) as exc:
        await guard.check("user@example.com", "10.0.0.2")
    assert exc.value.status_code == 429
    # Otra cuenta desde otra IP no queda afectada
    await guard.check("other@example.com", "10.0.0.3")


@pytest.mark.asyncio
async def test_success_resets_account_counter():
    guard = lg.LoginGuard(None, "test")
    for _ in range(lg.MAX_FAILS_PER_ACCOUNT - 1):
        await guard.register_failure("ok@example.com", "10.0.0.9")
    await guard.register_success("ok@example.com")
    await guard.register_failure("ok@example.com", "10.0.0.9")
    await guard.check("ok@example.com", "10.0.0.9")


@pytest.mark.asyncio
async def test_ip_locked_after_many_accounts():
    guard = lg.LoginGuard(None, "test")
    for i in range(lg.MAX_FAILS_PER_IP):
        await guard.register_failure(f"u{i}@example.com", "10.9.9.9")
    with pytest.raises(HTTPException):
        await guard.check("new@example.com", "10.9.9.9")


def test_jwt_never_falls_back_to_hs256_in_production(monkeypatch, tmp_path):
    monkeypatch.setattr(security.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(security.settings, "JWT_PRIVATE_KEY_PATH", str(tmp_path / "missing_private.pem"))
    monkeypatch.setattr(security.settings, "JWT_PUBLIC_KEY_PATH", str(tmp_path / "missing_public.pem"))
    with pytest.raises(security.JWTKeysMissingError):
        security.create_access_token(subject="x")
    with pytest.raises(security.JWTKeysMissingError):
        security.decode_token("a.b.c")
    assert security.jwt_keys_present() is False


def test_jwt_dev_fallback_still_works(monkeypatch, tmp_path):
    monkeypatch.setattr(security.settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(security.settings, "JWT_PRIVATE_KEY_PATH", str(tmp_path / "missing_private.pem"))
    monkeypatch.setattr(security.settings, "JWT_PUBLIC_KEY_PATH", str(tmp_path / "missing_public.pem"))
    token = security.create_access_token(subject="dev-user")
    assert security.decode_token(token)["sub"] == "dev-user"


def _load_signature_module():
    root = pathlib.Path(__file__).resolve().parents[3]
    path = root / "products" / "sofia-erp" / "addons" / "sofia_marketplace_connector" / "webhook_signature.py"
    spec = importlib.util.spec_from_file_location("webhook_signature", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_webhook_signature_bound_to_host_body_and_time(monkeypatch):
    sig = _load_signature_module()
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "k" * 40)
    body = b'{"marketplace_order_ref": "MW001"}'
    headers = sig.sign("alpha.sofiaerp.com", body, timestamp=1_000_000)
    ts, signature = headers["X-Sofia-Timestamp"], headers["X-Sofia-Signature"]
    assert "k" * 40 not in signature  # la clave maestra nunca viaja
    assert sig.verify("alpha.sofiaerp.com:443", body, ts, signature, now=1_000_010)
    assert not sig.verify("beta.sofiaerp.com", body, ts, signature, now=1_000_010)  # otro host
    assert not sig.verify("alpha.sofiaerp.com", body + b" ", ts, signature, now=1_000_010)  # cuerpo alterado
    assert not sig.verify("alpha.sofiaerp.com", body, ts, signature, now=1_000_000 + 301)  # vencida
    assert not sig.verify("alpha.sofiaerp.com", body, ts, "", now=1_000_010)
