import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.core.config import get_settings
from app.core.db import Base, SessionLocal, engine
from app.main import app
from app.seed import seed
from app.services import turnstile

HEADERS = {"X-Requested-With": "sofia-barcode"}
PASSWORD = "clave-segura-123"


@pytest.fixture(autouse=True)
def database():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    s = get_settings()
    s.admin_email, s.admin_password = "admin@ejemplo.pe", "administrador-123"
    s.payments_sandbox, s.payments_sandbox_secret = True, "secreto-de-pruebas-123456"
    s.require_email_verification = False
    with SessionLocal() as db:
        seed(db)
    yield


def client(email="uno@ejemplo.pe", register=True) -> TestClient:
    c = TestClient(app, headers=HEADERS)
    if register:
        r = c.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "full_name": "Prueba"})
        assert r.status_code == 201, r.text
    return c


def admin() -> TestClient:
    c = client(register=False)
    assert c.post("/api/v1/auth/login",
                  json={"email": "admin@ejemplo.pe", "password": "administrador-123"}).status_code == 200
    return c


def upgrade(c: TestClient, plan="emprendedor"):
    payment = c.post("/api/v1/subscriptions", json={"plan": plan}).json()
    assert c.post(f"/api/v1/subscriptions/sandbox/{payment['id']}", json={"result": "paid"}).json()["status"] == "paid"
    return payment


def used(c):
    return c.get("/api/v1/usage").json()["used"]


def test_auth_session_and_csrf():
    c = client()
    assert c.get("/api/v1/users/me").json()["role"] == "user"
    assert TestClient(app).get("/api/v1/users/me").status_code == 401
    no_header = c.post("/api/v1/barcodes", json={"format": "ean13", "value": "400638133393"},
                       headers={"X-Requested-With": "otro"})
    assert no_header.status_code == 403
    evil = c.post("/api/v1/barcodes", json={"format": "ean13", "value": "400638133393"},
                  headers={"Origin": "https://malo.example"})
    assert evil.status_code == 403
    assert c.post("/api/v1/auth/logout").status_code == 200
    assert c.get("/api/v1/users/me").status_code == 401
    assert client(register=False).post("/api/v1/auth/login", json={"email": "uno@ejemplo.pe", "password": "mala"}
                                       ).json()["error"]["code"] == "credenciales"


def test_password_change_closes_other_sessions():
    a = client()
    b = client(register=False)
    b.post("/api/v1/auth/login", json={"email": "uno@ejemplo.pe", "password": PASSWORD})
    assert len(a.get("/api/v1/users/me/sessions").json()) == 2
    assert a.post("/api/v1/users/me/password", json={"current": PASSWORD, "new": "otra-clave-larga"}).status_code == 200
    assert b.get("/api/v1/users/me").status_code == 401
    assert a.get("/api/v1/users/me").status_code == 200


def test_reset_password_link(caplog):
    client()
    anon = client(register=False)
    assert anon.post("/api/v1/auth/forgot", json={"email": "uno@ejemplo.pe"}).status_code == 200
    token = caplog.text.split("restablecer?token=")[1].split()[0]
    body = {"token": token, "password": "nueva-clave-segura"}
    assert anon.post("/api/v1/auth/reset", json=body).status_code == 200
    assert anon.post("/api/v1/auth/reset", json=body).status_code == 400  # un solo uso
    assert anon.post("/api/v1/auth/login",
                     json={"email": "uno@ejemplo.pe", "password": "nueva-clave-segura"}).status_code == 200


def test_each_unique_code_consumes_one_unit_and_downloads_do_not():
    c = client()
    first = c.post("/api/v1/barcodes", json={"format": "ean13", "value": "400638133393"}).json()
    assert first["new"] == 1 and first["items"][0]["code"] == "4006381333931"
    again = c.post("/api/v1/barcodes", json={"format": "ean13", "value": "4006381333931"}).json()
    assert again["new"] == 0 and again["already_owned"] == 1
    item = first["items"][0]["id"]
    for _ in range(3):
        assert c.get(f"/api/v1/barcodes/{item}/download?type=png").status_code == 200
    assert used(c) == 1


def test_free_limit_is_enforced_in_the_backend():
    c = client()
    preview = c.post("/api/v1/barcodes/bulk", json={"method": "formula", "factor": 300002222222, "quantity": 100,
                                                     "dry_run": True}).json()
    assert preview["new"] == 100 and len(preview["sample"]) == 5 and used(c) == 0
    assert c.post("/api/v1/barcodes/bulk",
                  json={"method": "formula", "factor": 300002222222, "quantity": 100}).json()["remaining"] == 0
    r = c.post("/api/v1/barcodes", json={"format": "ean13", "value": "400638133393"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "limite_alcanzado"
    big = c.post("/api/v1/barcodes/bulk", json={"method": "range", "format": "code128", "quantity": 101})
    assert big.json()["error"]["code"] == "lote_grande"


def test_free_plan_has_no_pdf_excel_history_or_api():
    c = client()
    item = c.post("/api/v1/barcodes", json={"format": "code128", "value": "ABC"}).json()["items"][0]["id"]
    assert c.get(f"/api/v1/barcodes/{item}/download?type=svg").status_code == 200
    for request in (c.get(f"/api/v1/barcodes/{item}/download?type=pdf"),
                    c.post("/api/v1/barcodes/export", json={"type": "xlsx"}),
                    c.get("/api/v1/barcodes/history"), c.get("/api/v1/templates"),
                    c.post("/api/v1/users/me/api-keys", json={"name": "erp"})):
        assert request.status_code == 403, request.url


def test_users_cannot_see_each_other():
    a, b = client(), client("dos@ejemplo.pe")
    made = a.post("/api/v1/barcodes", json={"format": "ean8", "value": "9638507"}).json()
    item = made["items"][0]["id"]
    assert b.get(f"/api/v1/barcodes/{item}/image").status_code == 404
    assert b.get("/api/v1/barcodes").json()["total"] == 0
    r = b.post("/api/v1/barcodes/export", json={"type": "zip", "ids": [item]})
    assert r.json()["error"]["code"] == "sin_datos"


def test_exports_pdf_zip_excel_and_import():
    c = client()
    upgrade(c)
    made = c.post("/api/v1/barcodes/bulk", json={"method": "range", "format": "ean13", "start": 1, "quantity": 30,
                                                  "prefix": "7750000", "pad": 5}).json()
    assert made["new"] == 30
    gen = made["generation_id"]
    pdf = c.post("/api/v1/barcodes/export", json={"type": "pdf", "generation_id": gen})
    assert pdf.content.startswith(b"%PDF") and pdf.content.count(b"/Type /Page\n") == 2
    z = c.post("/api/v1/barcodes/export", json={"type": "zip", "generation_id": gen, "image": "svg"})
    assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 30
    x = c.post("/api/v1/barcodes/export", json={"type": "xlsx", "generation_id": gen})
    rows = list(load_workbook(io.BytesIO(x.content)).active.iter_rows(values_only=True))
    assert len(rows) == 31 and rows[1][1].startswith("775000000001")

    book = Workbook()
    for row in (["Código", "Producto"], ["750103131130", "Arroz"], ["750103131130", "Repetido"], ["abc", "Malo"]):
        book.active.append(row)
    data = io.BytesIO()
    book.save(data)
    upload = {"file": ("lista.xlsx", data.getvalue())}
    preview = c.post("/api/v1/barcodes/bulk/import", files=upload, data={"format": "ean13", "dry_run": "true"}).json()
    assert preview["new"] == 1 and preview["repeated_in_batch"] == 1 and preview["error_count"] == 1
    assert c.post("/api/v1/barcodes/bulk/import", files=upload, data={"format": "ean13"}).status_code == 422
    assert c.get("/api/v1/barcodes/history").json()["total"] == 1


def test_formula_strict_mode_reports_the_overflow():
    c = client()
    r = c.post("/api/v1/barcodes/bulk",
               json={"method": "formula", "factor": 300002222222, "quantity": 10, "auto_adjust": False})
    assert r.status_code == 422 and "supera" in r.json()["error"]["message"]


def test_subscription_only_changes_with_a_signed_notification():
    c = client()
    payment = c.post("/api/v1/subscriptions", json={"plan": "emprendedor"}).json()
    assert c.get("/api/v1/usage").json()["plan"]["code"] == "free"
    from app.models import Payment
    from app.services.payments import SandboxProvider
    with SessionLocal() as db:
        ref = db.get(Payment, payment["id"]).provider_ref
    body = json.dumps({"provider_ref": ref, "status": "paid", "amount_cents": 490, "currency": "PEN"}).encode()
    hook = client(register=False)
    assert hook.post("/api/v1/payments/webhook/sandbox", content=body,
                     headers={"x-signature": "falsa"}).status_code == 401
    cheap = body.replace(b"490", b"100")
    assert hook.post("/api/v1/payments/webhook/sandbox", content=cheap,
                     headers={"x-signature": SandboxProvider.sign(cheap)}).status_code == 409
    for _ in range(2):  # repetir la notificación no alarga el periodo
        assert hook.post("/api/v1/payments/webhook/sandbox", content=body,
                         headers={"x-signature": SandboxProvider.sign(body)}).status_code == 200
    info = c.get("/api/v1/subscriptions").json()
    assert info["plan"]["code"] == "emprendedor"
    first_end = info["subscription"]["period_end"]
    upgrade(c)  # renovación
    assert c.get("/api/v1/subscriptions").json()["subscription"]["period_end"] > first_end
    assert c.post("/api/v1/subscriptions/cancel").status_code == 200


def test_sandbox_is_never_available_in_production():
    s = get_settings()
    s.environment = "production"
    try:
        assert not s.sandbox_enabled
    finally:
        s.environment = "test"


def test_api_key_on_advanced_plan():
    c = client()
    upgrade(c, "avanzado")
    key = c.post("/api/v1/users/me/api-keys", json={"name": "erp"}).json()["key"]
    machine = TestClient(app, headers={"X-API-Key": key})
    assert machine.post("/api/v1/barcodes", json={"format": "upca", "value": "03600029145"}).status_code == 201
    assert machine.get("/api/v1/users/me").status_code == 401  # la clave no abre la cuenta
    saved = c.post("/api/v1/templates", json={"name": "Mía", "sheet": {"columns": 2, "rows": 4}})
    assert saved.status_code == 201


def test_admin_controls_plans_formats_and_is_protected():
    user = client()
    assert user.get("/api/v1/admin/stats").status_code == 403
    a = admin()
    assert a.get("/api/v1/admin/stats").json()["users"] == 2
    plan = next(p for p in a.get("/api/v1/admin/plans").json()["plans"] if p["code"] == "free")
    plan["code_limit"] = 1
    assert a.put("/api/v1/admin/plans/free", json=plan).status_code == 200
    assert user.post("/api/v1/barcodes", json={"format": "code39", "value": "A"}).status_code == 201
    assert user.post("/api/v1/barcodes", json={"format": "code39", "value": "B"}).status_code == 403
    a.put("/api/v1/admin/settings", json={"disabled_formats": ["code39"], "fair_use_daily": 1000,
                                          "warn_percent": 80, "payment_instructions": "x"})
    r = user.post("/api/v1/barcodes", json={"format": "code39", "value": "C"})
    assert r.json()["error"]["code"] == "formato_deshabilitado"
    uid = user.get("/api/v1/users/me").json()["id"]
    assert a.post(f"/api/v1/admin/users/{uid}/grant", json={"plan": "avanzado"}).status_code == 200
    assert user.get("/api/v1/usage").json()["remaining"] is None
    a.patch(f"/api/v1/admin/users/{uid}", json={"is_active": False})
    assert user.get("/api/v1/users/me").status_code == 401
    assert a.get("/api/v1/admin/audit").json()["total"] > 0


def test_limit_resets_every_period_even_after_renewing():
    from datetime import timedelta

    from sqlalchemy import select

    from app.models import Subscription, UsageRecord

    c = client()
    upgrade(c)
    upgrade(c)  # dos meses pagados
    c.post("/api/v1/barcodes", json={"format": "code128", "value": "A", "label": "con\u0001control"})
    assert used(c) == 1
    with SessionLocal() as db:
        for row in db.scalars(select(UsageRecord)):
            row.created_at -= timedelta(days=40)
        for sub in db.scalars(select(Subscription).where(Subscription.status == "active")):
            sub.current_period_start -= timedelta(days=40)
        db.commit()
    assert used(c) == 0
    assert c.post("/api/v1/barcodes/export", json={"type": "xlsx"}).status_code == 200


def test_preview_cannot_replace_a_real_code():
    import base64

    from PIL import Image

    pyzbar = pytest.importorskip("pyzbar.pyzbar")
    c = client()
    for fmt, value in (("ean13", "400638133393"), ("code128", "SOFIA-2026"), ("ean8", "9638507")):
        data = c.post("/api/v1/barcodes/preview", json={"format": fmt, "value": value}).json()["image"]
        picture = Image.open(io.BytesIO(base64.b64decode(data.split(",")[1])))
        assert not pyzbar.decode(picture), fmt
    assert used(c) == 0


def test_formula_rows_and_excel_with_formulas():
    c = client()
    upgrade(c)
    made = c.post("/api/v1/barcodes/bulk", json={"method": "formula", "factor": 300002222222, "quantity": 5}).json()
    gen = made["generation_id"]
    rows = c.get(f"/api/v1/barcodes/generations/{gen}/rows").json()["rows"]
    assert rows[0] == {"f1": 1, "f2": 300002222222, "p": "300002222222", "n": 7, "code": "3000022222227"}
    assert rows[3]["f2"] == 30000222222 and rows[3]["code"] == "1200008888887"
    data = c.post("/api/v1/barcodes/export", json={"type": "xlsx", "generation_id": gen}).content
    sheet = load_workbook(io.BytesIO(data)).worksheets[0]
    assert [x.value for x in sheet[1]] == ["F1", "F2", "P", "N", "CODIGOS"]
    assert sheet["C2"].value == "=A2*B2" and sheet["E2"].value == "=CONCATENATE(C2,D2)"
    assert sheet["D2"].value.startswith("=CEILING((MID(C2,1,1)*1+MID(C2,2,1)*3+")
    assert client("dos@ejemplo.pe").get(f"/api/v1/barcodes/generations/{gen}/rows").status_code == 404


def test_register_requires_turnstile_when_configured(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "turnstile_site_key", "sitio")
    monkeypatch.setattr(s, "turnstile_secret_key", "secreto")

    def ask(secret, token, ip):
        if token == "caido":
            raise OSError("sin red")
        return {"success": token == "bueno"}

    monkeypatch.setattr(turnstile, "_ask", ask)
    c = TestClient(app, headers=HEADERS)
    assert c.get("/api/v1/auth/config").json() == {"turnstile_site_key": "sitio"}
    body = {"email": "nuevo@ejemplo.pe", "password": PASSWORD, "full_name": "Nuevo"}
    for token, status in (("", 400), ("falso", 400), ("caido", 503), ("bueno", 201)):
        assert c.post("/api/v1/auth/register", json={**body, "captcha": token}).status_code == status, token


def test_register_without_turnstile_keys():
    assert TestClient(app).get("/api/v1/auth/config").json() == {"turnstile_site_key": None}
