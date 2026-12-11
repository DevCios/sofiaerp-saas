# -*- coding: utf-8 -*-
"""Apropiación de cuentas por SSO, tokens de otro fin y direcciones de retorno OAuth engañosas."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from pydantic import ValidationError

from app.api import billing, oauth_mcp
from app.core.security import hash_password
from app.models import GatewayUser, Workspace

_PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_PRIVATE.public_key()))
_JWK["kid"] = "k1"


def _token(**changes) -> str:
    claims = {
        "iss": "https://auth.sofiaerp.com",
        "aud": "sofia-platform",
        "sub": "u1",
        "email": "ana@empresa.pe",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }
    claims.update(changes)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, _PRIVATE, algorithm="RS256", headers={"kid": "k1"})


@pytest.mark.parametrize("changes", [
    {"iss": "https://otro.com"}, {"aud": "otra-app"}, {"iss": None}, {"aud": None}, {"exp": None},
    {"exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, {"token_use": "tenant_support"},
])
def test_token_issued_for_something_else_is_rejected(changes):
    assert billing.verify_sofia_rs256_token(_token(), [_JWK])
    assert billing.verify_sofia_rs256_token(_token(**changes), [_JWK]) is None


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeDB:
    """Un usuario ya existente: la primera consulta lo devuelve; la membresía no existe."""

    def __init__(self, user, workspace):
        self.results, self.workspace, self.commits = [user, None], workspace, 0

    async def execute(self, _query):
        return _Result(self.results.pop(0))

    async def get(self, _model, _id):
        return self.workspace

    async def commit(self):
        self.commits += 1


def _local_account():
    workspace = Workspace(id="w1", name="W", slug="w", is_active=True, plan_name="FREE", monthly_quota=50)
    user = GatewayUser(id="g1", workspace_id="w1", email="ana@empresa.pe", full_name="Ana", is_active=True,
                       password_hash=hash_password("clave-de-quien-registro"), auth_provider="local",
                       role="workspace_owner")
    return user, workspace


async def _sso(user, workspace, monkeypatch, link_password=None):
    async def jwks(force=False):
        return [_JWK]

    monkeypatch.setattr(billing, "_fetch_sofia_jwks", jwks)
    body = billing.SofiaSSORequest(sofia_token=_token(), link_password=link_password)
    request = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.9"))
    return await billing.sofia_sso_login(body, request, FakeDB(user, workspace))


@pytest.mark.asyncio
@pytest.mark.parametrize("link_password", [None, "otra-clave"])
async def test_sso_never_enters_a_preregistered_account_by_email_alone(monkeypatch, link_password):
    user, workspace = _local_account()
    with pytest.raises(HTTPException) as error:
        await _sso(user, workspace, monkeypatch, link_password)
    assert error.value.status_code == 409 and error.value.headers["X-Sofia-Link-Required"] == "1"
    assert user.auth_provider == "local"


@pytest.mark.asyncio
async def test_sso_links_account_once_with_its_password(monkeypatch):
    user, workspace = _local_account()
    session = await _sso(user, workspace, monkeypatch, "clave-de-quien-registro")
    assert session["access_token"] and user.auth_provider == "sofia_sso"
    assert (await _sso(user, workspace, monkeypatch))["access_token"]     # ya vinculada: no la vuelve a pedir


@pytest.mark.parametrize("uri", [
    "javascript:alert(1)", "data:text/html,x", "http://atacante.com/cb", "https://claude.ai@atacante.com/cb",
    "https://atacante.com/cb#x", "/relativa", "https://", "file:///etc/passwd", "https://a.com\\@b.com",
])
def test_unsafe_redirects_cannot_be_registered(uri):
    with pytest.raises(ValidationError):
        oauth_mcp.OAuthRegisterRequest(redirect_uris=[uri])


@pytest.mark.parametrize("uri", [
    "https://claude.ai/api/mcp/auth_callback", "http://localhost:6274/callback", "http://127.0.0.1/cb",
    "cursor://anysphere.cursor-retrieval/oauth/callback",
])
def test_real_client_redirects_are_accepted(uri):
    assert oauth_mcp.OAuthRegisterRequest(redirect_uris=[uri]).redirect_uris == [uri]


def test_consent_screen_shows_where_access_goes():
    page = oauth_mcp._render_consent_html(
        client_name="Claude", client_id="c", redirect_uri="https://atacante.com/cb", state="",
        code_challenge="x", code_challenge_method="S256", issuers=[],
    )
    assert "El acceso se enviará a" in page and ">atacante.com</strong>" in page
