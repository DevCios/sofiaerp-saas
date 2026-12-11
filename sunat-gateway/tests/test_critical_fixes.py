# -*- coding: utf-8 -*-
"""Pruebas de integración de los fallos graves (ADR-021). Requieren PostgreSQL y Redis:

    TEST_INTEGRATION=1 DATABASE_URL=... SYNC_DATABASE_URL=... REDIS_URL=... python -m pytest tests/test_critical_fixes.py
"""
import base64
import hashlib
import hmac
import json
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.net import resolves_to_public_host

integration = pytest.mark.skipif(not os.getenv("TEST_INTEGRATION"), reason="requiere PostgreSQL y Redis")


def test_webhooks_only_reach_public_hosts():
    assert not resolves_to_public_host("localhost")
    assert not resolves_to_public_host("127.0.0.1")
    assert not resolves_to_public_host("10.0.0.5")
    assert not resolves_to_public_host("no-existe.invalid")
    assert resolves_to_public_host("8.8.8.8")


@pytest.fixture(scope="module")
def client():
    os.environ.update(SOFIA_PAY_URL="http://pay.invalid", SOFIA_PAY_API_KEY="k", SOFIA_PAY_EVENTS_SECRET="s" * 40)
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _ok(response):
    assert response.status_code < 300, (str(response.url), response.status_code, response.text[:300])
    return response.json()


def _account(client):
    data = _ok(client.post("/api/v1/auth/register", json={
        "full_name": "Prueba", "email": f"{uuid.uuid4().hex[:10]}@x.pe", "password": "clave-de-prueba-123"}))
    return {"Authorization": "Bearer " + data["access_token"]}, data["workspace"]["id"]


def _issuer(client, headers, is_beta):
    ruc = "20" + str(uuid.uuid4().int)[:9]
    body = {"ruc": ruc, "business_name": "Demo", "is_beta": is_beta, "tenant_local_signing": True,
            "sol_username": "U", "sol_password": "P"}
    _ok(client.post("/api/v1/issuers", json=body, headers=headers))
    return body


def _emit(client, headers, ruc, number):
    return _ok(client.post("/api/v1/documents/emit", headers=headers, json={
        "issuer_ruc": ruc, "doc_type": "01", "serie": "F001", "correlativo": str(number),
        "issue_date": time.strftime("%Y-%m-%d"), "already_signed": True,
        "raw_xml_base64": base64.b64encode(b"<Invoice/>").decode()}))


@integration
def test_production_documents_survive_switching_to_beta(client):
    headers, _ = _account(client)
    issuer = _issuer(client, headers, is_beta=False)
    production = _emit(client, headers, issuer["ruc"], 1)["document_id"]
    _ok(client.post("/api/v1/issuers", json={**issuer, "is_beta": True}, headers=headers))
    _emit(client, headers, issuer["ruc"], 2)
    result = _ok(client.delete(f"/api/v1/issuers/{issuer['ruc']}/beta-documents", headers=headers))
    assert result["deleted_documents"] == 1
    assert client.get(f"/api/v1/documents/{production}/xml", headers=headers).status_code == 200


def _connect_ai(client, **credentials):
    verifier = "v" * 50
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    app_id = _ok(client.post("/oauth/register", json={"redirect_uris": ["https://example.com/cb"]}))["client_id"]
    response = client.post("/oauth/authorize", follow_redirects=False, data={
        "client_id": app_id, "redirect_uri": "https://example.com/cb", "code_challenge": challenge, **credentials})
    assert response.status_code == 302, response.text[:300]
    code = response.headers["location"].split("code=")[1]
    token = _ok(client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "code_verifier": verifier}))["access_token"]
    return {"Authorization": "Bearer " + token}


@integration
def test_revoking_the_key_cuts_ai_access(client):
    headers, _ = _account(client)
    _issuer(client, headers, is_beta=True)
    key = _ok(client.post("/api/v1/clients", json={"name": "app"}, headers=headers))
    ai = _connect_ai(client, api_key=key["api_key"])
    assert client.get("/api/v1/documents", headers=ai).status_code == 200
    _ok(client.delete(f"/api/v1/clients/{key['id']}", headers=headers))
    assert client.get("/api/v1/documents", headers=ai).status_code == 401


@integration
def test_ai_access_by_password_is_listed_and_revocable(client):
    data = {"full_name": "Prueba", "email": f"{uuid.uuid4().hex[:10]}@x.pe", "password": "clave-de-prueba-123"}
    account = _ok(client.post("/api/v1/auth/register", json=data))
    headers = {"Authorization": "Bearer " + account["access_token"]}
    issuer = _issuer(client, headers, is_beta=True)
    ai = _connect_ai(client, email=data["email"], password=data["password"])
    assert client.get("/api/v1/documents", headers=ai).status_code == 200
    assert client.get(f"/api/v1/documents?ruc=20999999999", headers=ai).status_code == 403
    connector = [c for c in _ok(client.get("/api/v1/connectors/connections", headers=headers))
                 if c["auth_type"].startswith("OAuth")]
    assert len(connector) == 1 and issuer["ruc"]
    _ok(client.delete(f"/api/v1/clients/{connector[0]['id']}", headers=headers))
    assert client.get("/api/v1/documents", headers=ai).status_code == 401


@integration
def test_webhook_url_can_be_registered_and_private_ones_are_rejected(client):
    headers, _ = _account(client)
    assert client.post("/api/v1/clients", json={"name": "ok", "webhook_url": "https://8.8.8.8/h"}, headers=headers).status_code == 201
    assert client.post("/api/v1/clients", json={"name": "no", "webhook_url": "https://127.0.0.1/h"}, headers=headers).status_code == 400


@integration
def test_refund_downgrades_and_cannot_be_replayed(client):
    from app.core.database import AsyncSessionLocal
    from app.models import BillingOrder

    headers, workspace_id = _account(client)
    order_id = str(uuid.uuid4())

    async def create_order():
        async with AsyncSessionLocal() as session:
            session.add(BillingOrder(id=order_id, workspace_id=workspace_id, plan_code="PRO",
                                     quota_granted=100000, amount_pen=9.9, status="PENDING"))
            await session.commit()

    client.portal.call(create_order)

    def event(kind):
        body = json.dumps({"event_id": uuid.uuid4().hex, "source": "sofia-pay", "type": kind,
                           "data": {"consumer_order_ref": "GW-" + order_id, "amount": "9.90"}}).encode()
        stamp = str(int(time.time()))
        signature = "sha256=" + hmac.new(os.environ["SOFIA_PAY_EVENTS_SECRET"].encode(),
                                         f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
        return client.post("/api/v1/billing/sofia-pay-events", content=body,
                           headers={"X-Sofia-Timestamp": stamp, "X-Sofia-Signature": signature}).status_code

    def plan():
        return _ok(client.get("/api/v1/auth/me", headers=headers))["workspace"]["plan_name"]

    assert event("payment.approved") == 204 and plan() == "PRO"
    assert event("payment.refunded") == 204 and plan() == "FREE"
    assert event("payment.approved") == 204 and plan() == "FREE"
