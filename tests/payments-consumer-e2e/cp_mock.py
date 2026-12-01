"""Control Plane simulado: registra cada pedido de aprovisionamiento (POST /api/v1/tenants).

GET /estado?falla=1 lo pone a responder 500 (para probar los reintentos); ?falla=0 lo vuelve a la normalidad.
GET /tenants devuelve los pedidos recibidos.
"""
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

tenants: list[dict] = []
state = {"fail": False}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/estado":
            state["fail"] = dict(urllib.parse.parse_qsl(url.query)).get("falla") == "1"
            return self._json(200, state)
        if url.path == "/tenants":
            return self._json(200, tenants)
        if url.path.startswith("/api/v1/tenants/check-availability/"):
            return self._json(200, {"available": True, "message": "disponible"})
        self._json(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path != "/api/v1/tenants":
            return self._json(404, {})
        if self.headers.get("X-Internal-Service-Key") != "e2e-internal-key":
            return self._json(401, {"detail": "clave interna inválida"})
        if state["fail"]:
            return self._json(500, {"detail": "Control Plane caído (simulado)"})
        if any(t["slug"] == body["slug"] for t in tenants):
            return self._json(400, {"detail": "El subdominio ya se encuentra en uso"})
        tenants.append({k: body.get(k) for k in ("slug", "admin_email", "plan_code", "billing_cycle", "users_count")})
        self._json(201, {"id": f"tenant-{len(tenants)}", "slug": body["slug"]})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
