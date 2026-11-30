# -*- coding: utf-8 -*-
"""Firma HMAC de los pedidos Mercado Wanka -> ERP del vendedor (ADR-016).

La clave maestra INTERNAL_SERVICE_KEY nunca viaja por la red. Cada destino recibe una firma con una
clave derivada de su propio host, sobre "timestamp.cuerpo":

    clave_host = HMAC-SHA256(INTERNAL_SERVICE_KEY, "mw-order:" + host)
    X-Sofia-Signature = "sha256=" + HMAC-SHA256(clave_host, f"{X-Sofia-Timestamp}.{cuerpo}")

Una firma capturada solo sirve para ese host, ese cuerpo y 5 minutos; el pedido además es idempotente.
Este archivo se usa igual en el emisor (wango_marketplace) y en el receptor (sofia_marketplace_connector).
"""
import hashlib
import hmac
import os
import time

MAX_SKEW_SECONDS = 300


def _normalize_host(host):
    return (host or '').strip().lower().split(':')[0].rstrip('.')


def _host_key(host):
    master = os.getenv('INTERNAL_SERVICE_KEY', '')
    if not master:
        return b''
    return hmac.new(master.encode('utf-8'), f'mw-order:{_normalize_host(host)}'.encode('utf-8'),
                    hashlib.sha256).digest()


def sign(host, body, timestamp=None):
    """Devuelve las cabeceras firmadas para enviar `body` (bytes) al `host` destino."""
    key = _host_key(host)
    if not key:
        raise ValueError('INTERNAL_SERVICE_KEY no está configurada.')
    ts = str(int(timestamp if timestamp is not None else time.time()))
    digest = hmac.new(key, ts.encode('utf-8') + b'.' + (body or b''), hashlib.sha256).hexdigest()
    return {'X-Sofia-Timestamp': ts, 'X-Sofia-Signature': f'sha256={digest}'}


def verify(host, body, timestamp, signature, now=None):
    """True si la firma es válida para este host y no está vencida."""
    key = _host_key(host)
    if not key or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > MAX_SKEW_SECONDS:
        return False
    expected = 'sha256=' + hmac.new(key, str(ts).encode('utf-8') + b'.' + (body or b''), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())
