"""Receptor de eventos que simula a un producto consumidor en el sandbox: verifica la firma y muestra cada evento."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from sofia_common.signing import SIGNATURE_HEADER, TIMESTAMP_HEADER, verify

SECRET = os.environ.get("ERP_EVENTS_SECRET", "")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        ok = verify(SECRET, body, self.headers.get(TIMESTAMP_HEADER), self.headers.get(SIGNATURE_HEADER))
        try:
            event = json.loads(body)
        except ValueError:
            event = {}
        mark = "FIRMA OK " if ok else "FIRMA INVÁLIDA"
        print(f"[consumidor simulado] {mark} {event.get('type')} → {json.dumps(event.get('data'), ensure_ascii=False)}",
              flush=True)
        self.send_response(204 if ok else 401)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("[consumidor simulado] escuchando eventos en :9000", flush=True)
    HTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
