"""Compra de un plan ERP en sofiaerp.com (Odoo 20 real) cobrada por SOFIA PAYMENTS real, con Mercado Pago y el
Control Plane simulados. Hace de comprador con un navegador (cookies) y de Mercado Pago. Solo biblioteca estándar."""
import hashlib
import hmac
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request

ODOO, MP, CP = "http://odoo:8069", "http://mp-mock:8090", "http://cp-mock:8000"
failures: list[str] = []


def check(ok: bool, message: str) -> None:
    print(("OK   " if ok else "FALLA") + " " + message, flush=True)
    if not ok:
        failures.append(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                                  NoRedirect)

    def get(self, path: str) -> tuple[int, str, str]:
        try:
            with self.opener.open(ODOO + path, timeout=60) as resp:
                return resp.status, resp.headers.get("Location", ""), resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Location", ""), exc.read().decode(errors="replace")

    def buy(self, subdomain: str, users: int = 1) -> dict:
        body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": {
            "plan": "pyme-pro", "billing": "mensual", "users": users, "impl_cost": 0, "client_name": "Ana Pérez",
            "email": f"admin@{subdomain}.pe", "phone": "999111222", "company_name": f"Empresa {subdomain}",
            "fiscal_id": "20100070970", "subdomain": subdomain, "address": "Jr. Puno 123", "city": "Huancayo",
            "region": "Junín", "amount_total": 0.01}}).encode()       # el total del navegador se ignora
        req = urllib.request.Request(ODOO + "/checkout/process_payment", data=body,
                                     headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=60) as resp:
            return json.loads(resp.read())["result"]


def get_json(url: str):
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read())


def wait(what: str, fn, seconds: int = 90):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            value = fn()
            if value:
                return value
        except (urllib.error.URLError, ValueError, KeyError):
            pass
        time.sleep(1)
    check(False, f"tiempo agotado esperando: {what}")
    return None


def tenants() -> list[dict]:
    return get_json(CP + "/tenants")


def signed_event(event: dict, secret: str) -> int:
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(ODOO + "/api/payments/events", data=body, method="POST", headers={
        "Content-Type": "application/json", "X-Sofia-Timestamp": ts, "X-Sofia-Signature": sig,
        "X-Sofia-Event-Id": event["event_id"]})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


wait("Odoo en línea", lambda: urllib.request.urlopen(ODOO + "/web/login", timeout=10).status == 200, 600)
secret = open("/shared/events_secret").read().strip()

print("== 1. Compra: Odoo crea la orden en SOFIA PAYMENTS y lleva a Mercado Pago", flush=True)
ana = Browser()
result = ana.buy("cafe-andino")
ref = result.get("reference", "")
check(result.get("status") == "success" and result.get("provider") == "sofia_payments"
      and result.get("redirect_url", "").startswith(MP + "/checkout/"),
      f"el checkout redirige al Mercado Pago de PAYMENTS ({result.get('provider')}, {ref})")
pref = result.get("redirect_url", "").rsplit("/", 1)[-1]
status, _, page = ana.get(f"/checkout/success?ref={ref}")
check(status == 200 and "Verificando tu pago" in page, "antes de pagar: 'Verificando tu pago…'")
check(not tenants(), "nada se aprovisiona sin pago")

print("== 2. Pago rechazado y luego aprobado", flush=True)
get_json(f"{MP}/pagar/{pref}?estado=rejected")
time.sleep(4)
status, _, page = ana.get(f"/checkout/success?ref={ref}")
check("Verificando tu pago" in page and not tenants(), "un pago rechazado no aprovisiona nada")
approved = get_json(f"{MP}/pagar/{pref}?estado=approved")
created = wait("ERP aprovisionado por el evento firmado", lambda: tenants())
check(bool(created) and created[0]["slug"] == "cafe-andino" and created[0]["users_count"] == 1,
      f"pago aprobado: el Control Plane recibió UN pedido ({created})")
status, _, page = ana.get(f"/checkout/success?ref={ref}")
check(status == 200 and "cafe-andino" in page and "Contraseña Temporal" in page,
      "el comprador ve su ERP y la contraseña temporal")
status, _, page = ana.get(f"/checkout/success?ref={ref}")
check("cafe-andino" in page and "Contraseña Temporal" not in page, "la contraseña se muestra una sola vez")
status, _, page = Browser().get(f"/checkout/success?ref={ref}")
check("Contraseña Temporal" not in page and "admin@cafe-andino.pe" not in page,
      "otro navegador con el mismo enlace no ve datos del comprador")

print("== 3. Seguridad de los eventos", flush=True)
get_json(f"{MP}/reenviar/{approved['payment_id']}")
time.sleep(4)
check(len(tenants()) == 1, "webhook de Mercado Pago repetido: sigue habiendo un solo ERP")
event = {"event_id": "evt_falso_1", "type": "payment.approved", "source": "sofia-payments",
         "data": {"consumer_order_ref": ref, "payment_order_id": "po_x", "amount": "16.90", "currency": "PEN"}}
check(signed_event(event, "secreto-del-atacante-0123456789abcdef0123") == 401, "evento con firma falsa → 401")

pedro = Browser()
second = pedro.buy("ferreteria-sur", users=2)
check(second.get("status") == "success", "segunda compra creada")
fake = {"event_id": "evt_importe_1", "type": "payment.approved", "source": "sofia-payments",
        "data": {"consumer_order_ref": second.get("reference"), "payment_order_id": "po_otro", "amount": "1.00",
                 "currency": "PEN"}}
check(signed_event(fake, secret) == 204 and len(tenants()) == 1,
      "evento firmado pero de otra orden de pago: no aprovisiona")
status, _, page = pedro.get(f"/checkout/success?ref={second.get('reference')}")
check("Verificando tu pago" in page, "esa compra sigue esperando su pago real")

print("== 4. Control Plane caído al cobrar: se reintenta sin volver a cobrar", flush=True)
get_json(CP + "/estado?falla=1")
get_json(f"{MP}/pagar/{second['redirect_url'].rsplit('/', 1)[-1]}?estado=approved")
time.sleep(5)
status, _, page = pedro.get(f"/checkout/success?ref={second.get('reference')}")
check("Pago confirmado" in page and len(tenants()) == 1, "pago confirmado, ERP aún pendiente (Control Plane caído)")
get_json(CP + "/estado?falla=0")
status, _, page = pedro.get(f"/checkout/success?ref={second.get('reference')}")
check("ferreteria-sur" in page and len(tenants()) == 2 and tenants()[1]["users_count"] == 2,
      "al volver el Control Plane, el ERP se aprovisiona una sola vez")

print("\n" + ("TODO OK" if not failures else f"{len(failures)} FALLAS"), flush=True)
sys.exit(1 if failures else 0)
