# -*- coding: utf-8 -*-
"""Pruebas y producción de una empresa (ADR-023). Requieren PostgreSQL y Redis (TEST_INTEGRATION=1)."""
import time
import uuid

from tests.test_critical_fixes import _account, _ok, client, integration  # noqa: F401


def _ruc():
    return "20" + str(uuid.uuid4().int)[:9]


def _emit(client, headers, ruc):
    return client.post("/api/v1/documents/emit", headers=headers, json={
        "issuer_ruc": ruc, "doc_type": "01", "serie": "F001", "correlativo": "7",
        "issue_date": time.strftime("%Y-%m-%d"),
        "customer": {"doc_type": "6", "doc_number": "20100047218", "name": "Cliente Demo S.A.C."},
        "items": [{"description": "Servicio", "quantity": 1, "unit_price_without_tax": 100}]})


@integration
def test_beta_needs_neither_sol_nor_certificate(client):
    headers, _ = _account(client)
    ruc = _ruc()
    _ok(client.post("/api/v1/issuers", headers=headers, json={
        "ruc": ruc, "business_name": "Demo", "is_beta": True, "tenant_local_signing": True}))
    _ok(_emit(client, headers, ruc))
    series = _ok(client.get(f"/api/v1/issuers/{ruc}/series", headers=headers))
    assert series == [{"doc_type": "01", "serie": "F001", "is_beta": True, "last_number": 7}]


@integration
def test_production_requires_secondary_sol_and_own_signature(client):
    headers, _ = _account(client)
    body = {"ruc": _ruc(), "business_name": "Demo", "is_beta": True, "generate_demo_cert": True}
    _ok(client.post("/api/v1/issuers", headers=headers, json=body))
    prod = {**body, "is_beta": False, "generate_demo_cert": False}

    def post(**extra):
        return client.post("/api/v1/issuers", headers=headers, json={**prod, **extra}).status_code

    assert post(tenant_local_signing=True) == 400  # sin usuario SOL propio
    assert post(sol_username="USUARIO1", sol_password="x") == 400  # el certificado de prueba no sirve
    assert post(sol_username="USUARIO1", sol_password="x", tenant_local_signing=True) == 201
    issuer = [i for i in _ok(client.get("/api/v1/issuers", headers=headers)) if i["ruc"] == body["ruc"]][0]
    assert not issuer["is_beta"] and not issuer["has_certificate"]
    assert _emit(client, headers, body["ruc"]).status_code == 422  # sin certificado no se puede firmar aquí


@integration
def test_issuer_without_documents_can_be_removed(client):
    headers, _ = _account(client)
    ruc = _ruc()
    created = _ok(client.post("/api/v1/issuers", headers=headers, json={"ruc": ruc, "business_name": "Demo"}))
    _ok(client.delete(f"/api/v1/issuers/{created['id']}/permanent", headers=headers))
    assert not _ok(client.get("/api/v1/issuers", headers=headers))


@integration
def test_console_shows_each_environment_apart(client):
    headers, _ = _account(client)
    ruc = _ruc()
    _ok(client.post("/api/v1/issuers", headers=headers, json={
        "ruc": ruc, "business_name": "Demo", "is_beta": True, "tenant_local_signing": True}))
    _ok(_emit(client, headers, ruc))

    def get(path):
        return _ok(client.get("/api/v1/" + path, headers=headers))

    assert len(get("documents?env=beta")) == 1 and get("documents?env=prod") == []
    assert get("stats?env=beta")["total_documents"] == 1 and get("stats?env=prod")["total_documents"] == 0
    assert len(get("documents")) == 1  # sin filtro la API sigue devolviendo todo
