# -*- coding: utf-8 -*-
"""Cliente de SOFIA PAYMENTS (pay-01, ADR-018) y verificación de sus eventos firmados. Sin dependencias de Odoo.

Configuración por variables de entorno del contenedor de Odoo (nunca en la base ni en Git):
    SOFIA_PAYMENTS_URL            https://pagos.sofiaerp.com
    SOFIA_PAYMENTS_API_KEY        clave del consumidor (add-consumer.sh en pay-01 → /root/consumers/<código>.api-key)
    SOFIA_PAYMENTS_EVENTS_SECRET  secreto de los eventos (→ /root/consumers/<código>.events-secret)
Si falta cualquiera, la integración está apagada y el checkout sigue con su flujo anterior.
"""
import hashlib
import hmac
import os
import time

import requests

TIMESTAMP_HEADER = "X-Sofia-Timestamp"
SIGNATURE_HEADER = "X-Sofia-Signature"
EVENT_ID_HEADER = "X-Sofia-Event-Id"
MAX_SKEW_SECONDS = 300


class PaymentsError(Exception):
    """PAYMENTS no respondió o rechazó la petición. `retryable` indica si tiene sentido reintentar."""

    def __init__(self, message, status_code=None, retryable=True):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def settings_from_env(environ=None):
    env = os.environ if environ is None else environ
    url = (env.get("SOFIA_PAYMENTS_URL") or "").strip().rstrip("/")
    key = (env.get("SOFIA_PAYMENTS_API_KEY") or "").strip()
    secret = (env.get("SOFIA_PAYMENTS_EVENTS_SECRET") or "").strip()
    return {"url": url, "api_key": key, "events_secret": secret, "enabled": bool(url and key and len(secret) >= 32)}


def verify_signature(secret, body, timestamp, signature, now=None, max_skew=MAX_SKEW_SECONDS):
    """Mismo esquema que sofia_common.signing (ADR-016): sha256=HMAC(secreto, "<timestamp>.<cuerpo>").

    True solo si la firma corresponde a estos bytes exactos y el timestamp está dentro de la ventana.
    """
    if not secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > max_skew:
        return False
    digest = hmac.new(secret.encode("utf-8"), str(ts).encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest("sha256=" + digest, (signature or "").strip())


class PaymentsApi:
    def __init__(self, url, api_key, timeout=15, session=None):
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.http = session or requests.Session()

    def _call(self, method, path, idempotency_key=None, json=None):
        headers = {"Authorization": "Bearer " + self.api_key, "Accept": "application/json"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            resp = self.http.request(method, self.url + path, json=json, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise PaymentsError("SOFIA PAYMENTS no respondió: %s" % type(exc).__name__) from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise PaymentsError("SOFIA PAYMENTS respondió HTTP %s" % resp.status_code, resp.status_code)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail") or resp.json().get("title") or resp.text
            except ValueError:
                detail = resp.text
            raise PaymentsError("SOFIA PAYMENTS rechazó la petición (HTTP %s): %s" % (resp.status_code, str(detail)[:300]),
                                resp.status_code, retryable=False)
        return resp.json()

    def create_order(self, ref, amount, concept, return_url, product_code, organization_ref, payer_email=None,
                     customer_ref=None, expires_in_minutes=1440):
        """Crea (o devuelve, misma Idempotency-Key) la orden de pago. `amount` es un str con dos decimales."""
        body = {"consumer_order_ref": ref, "product_code": product_code, "organization_ref": organization_ref,
                "concept": concept[:120], "currency": "PEN", "amount": amount, "return_url": return_url,
                "expires_in_minutes": expires_in_minutes}
        if payer_email:
            body["payer_email"] = payer_email
        if customer_ref:
            body["customer_ref"] = customer_ref
        return self._call("POST", "/v1/payment-orders", idempotency_key="order-" + ref, json=body)

    def get_order(self, payment_order_id):
        return self._call("GET", "/v1/payment-orders/" + payment_order_id)
