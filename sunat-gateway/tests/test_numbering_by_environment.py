# -*- coding: utf-8 -*-
"""Un número usado en pruebas no impide emitirlo en producción (ADR-024). Requiere TEST_INTEGRATION=1."""
import time
from pathlib import Path

from tests.test_critical_fixes import _account, _emit, _issuer, _ok, client, integration  # noqa: F401


@integration
def test_same_number_in_beta_and_production_are_different_documents(client):
    headers, _ = _account(client)
    issuer = _issuer(client, headers, is_beta=True)
    test_doc = _emit(client, headers, issuer["ruc"], 1)
    _ok(client.post("/api/v1/issuers", json={**issuer, "is_beta": False}, headers=headers))
    real = _emit(client, headers, issuer["ruc"], 1)
    assert not real["idempotent_replay"] and real["document_id"] != test_doc["document_id"]
    assert _emit(client, headers, issuer["ruc"], 1)["document_id"] == real["document_id"]

    found = _ok(client.get(
        f"/api/v1/documents/lookup?issuer_ruc={issuer['ruc']}&doc_type=01&serie=F001&correlativo=1", headers=headers))
    assert found["document_id"] == real["document_id"]

    # Borrar las pruebas (volviendo a beta) no toca el comprobante real ni su XML
    _ok(client.post("/api/v1/issuers", json=issuer, headers=headers))
    assert _ok(client.delete(f"/api/v1/issuers/{issuer['ruc']}/beta-documents", headers=headers))["deleted_documents"] == 1
    assert client.get(f"/api/v1/documents/{real['document_id']}/xml", headers=headers).status_code == 200
