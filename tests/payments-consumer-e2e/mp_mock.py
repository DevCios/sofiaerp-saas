"""Mercado Pago simulado para la prueba integral (solo biblioteca estándar).

Implementa lo que usa SOFIA PAYMENTS de la API real: preferencias de Checkout Pro, consulta y búsqueda de pagos,
reembolsos y webhooks firmados con x-signature (HMAC-SHA256 de "id:<id>;request-id:<rid>;ts:<ts>;").
El "comprador" se simula con GET /pagar/<preferencia>?estado=approved|rejected, que crea el pago y envía el webhook.
"""
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SECRET = os.environ["MP_WEBHOOK_SECRET"]
TOKEN = os.environ["MP_ACCESS_TOKEN"]
WEBHOOK_URL = os.environ["PAYMENTS_WEBHOOK_URL"]
PUBLIC = os.environ.get("MP_PUBLIC_URL", "http://mp-mock:8090")
lock = threading.Lock()
preferences: dict[str, dict] = {}
payments: dict[str, dict] = {}
counter = [1_000_000_000]


def send_webhook(payment_id: str, secret: str = SECRET) -> int:
    ts, rid = str(int(time.time())), str(uuid.uuid4())
    signature = hmac.new(secret.encode(), f"id:{payment_id};request-id:{rid};ts:{ts};".encode(),
                         hashlib.sha256).hexdigest()
    body = json.dumps({"action": "payment.created", "type": "payment", "data": {"id": payment_id}}).encode()
    query = urllib.parse.urlencode({"data.id": payment_id, "type": "payment"})
    req = urllib.request.Request(f"{WEBHOOK_URL}?{query}", data=body, method="POST", headers={
        "Content-Type": "application/json", "x-request-id": rid, "x-signature": f"ts={ts},v1={signature}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code: int, data) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json(401, {"message": "invalid access token"})
            return False
        return True

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self._authorized():
            return
        if path == "/checkout/preferences":
            pref_id = f"pref-{uuid.uuid4().hex[:12]}"
            item = body["items"][0]
            with lock:
                preferences[pref_id] = {"external_reference": body["external_reference"],
                                        "amount": item["unit_price"], "currency": item["currency_id"]}
            return self._json(201, {"id": pref_id, "init_point": f"{PUBLIC}/checkout/{pref_id}"})
        if path.startswith("/v1/payments/") and path.endswith("/refunds"):
            payment = payments.get(path.split("/")[3])
            if not payment:
                return self._json(404, {"message": "not found"})
            amount = body.get("amount") or payment["transaction_amount"] - payment["transaction_amount_refunded"]
            payment["transaction_amount_refunded"] = round(payment["transaction_amount_refunded"] + amount, 2)
            if payment["transaction_amount_refunded"] >= payment["transaction_amount"]:
                payment["status"] = "refunded"
            return self._json(201, {"id": int(time.time() * 1000), "status": "approved"})
        self._json(404, {"message": "not found"})

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        parts = url.path.strip("/").split("/")
        if parts[0] == "checkout":                                  # página de pago (la "abre" el comprador)
            return self._json(200, {"preference": parts[1], "pagar": f"{PUBLIC}/pagar/{parts[1]}?estado=approved"})
        if parts[0] == "pagar":
            pref = preferences.get(parts[1])
            if not pref:
                return self._json(404, {"message": "preferencia desconocida"})
            status = query.get("estado", "approved")
            with lock:
                counter[0] += 1
                payment_id = str(counter[0])
            now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            payments[payment_id] = {
                "id": int(payment_id), "status": status,
                "status_detail": "accredited" if status == "approved" else "cc_rejected_other_reason",
                "external_reference": pref["external_reference"], "transaction_amount": pref["amount"],
                "transaction_amount_refunded": 0.0, "currency_id": pref["currency"], "payment_method_id": "visa",
                "payment_type_id": "credit_card", "date_created": now,
                "date_approved": now if status == "approved" else None, "date_last_updated": now,
                "collector_id": 123456, "live_mode": False, "payer": {"email": "comprador@testuser.com"},
                "fee_details": [{"amount": round(pref["amount"] * 0.0399, 2)}],
                "transaction_details": {"net_received_amount": round(pref["amount"] * 0.9601, 2)}}
            return self._json(200, {"payment_id": payment_id, "webhook_status": send_webhook(payment_id)})
        if parts[0] == "reenviar":                                  # webhook duplicado, como hace Mercado Pago
            return self._json(200, {"webhook_status": send_webhook(parts[1])})
        if parts[0] == "falsificar":                                # webhook con firma de otro secreto
            return self._json(200, {"webhook_status": send_webhook(parts[1], secret="secreto-del-atacante")})
        if not self._authorized():
            return
        if url.path == "/v1/payments/search":
            ref = query.get("external_reference")
            results = [p for p in payments.values() if p["external_reference"] == ref]
            return self._json(200, {"results": sorted(results, key=lambda p: p["date_created"], reverse=True)})
        if parts[:2] == ["v1", "payments"] and len(parts) == 3:
            payment = payments.get(parts[2])
            return self._json(200, payment) if payment else self._json(404, {"message": "not found"})
        self._json(404, {"message": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
