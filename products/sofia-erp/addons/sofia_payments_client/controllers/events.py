# -*- coding: utf-8 -*-
"""Receptor de eventos firmados de SOFIA PAYMENTS (docs/api/events.md).

POST /api/payments/events — firma HMAC con ventana de 5 minutos, idempotencia por event_id y verificación de importe
y moneda en el modelo. Responde 204 cuando el evento quedó registrado (aunque no cambie nada) para que PAYMENTS no
reintente; 401 si la firma no es válida; 503 si la integración está apagada (PAYMENTS reintentará).
"""
import json
import logging

from odoo import http
from odoo.http import Response, request

from ..tools.payments_api import EVENT_ID_HEADER, SIGNATURE_HEADER, TIMESTAMP_HEADER, settings_from_env, verify_signature

_logger = logging.getLogger(__name__)


class SofiaPaymentsEvents(http.Controller):

    @http.route("/api/payments/events", type="http", auth="public", methods=["POST"], csrf=False, save_session=False)
    def sofia_payments_events(self, **_kwargs):
        cfg = settings_from_env()
        if not cfg["enabled"]:
            return Response(status=503)
        body = request.httprequest.get_data(cache=False)
        headers = request.httprequest.headers
        if len(body) > 64 * 1024 or not verify_signature(cfg["events_secret"], body, headers.get(TIMESTAMP_HEADER),
                                                         headers.get(SIGNATURE_HEADER)):
            _logger.warning("SOFIA PAYMENTS: evento con firma inválida o vencida rechazado")
            return Response(status=401)
        try:
            event = json.loads(body)
        except ValueError:
            return Response(status=400)
        event_id = event.get("event_id") or headers.get(EVENT_ID_HEADER)
        if not event_id or event.get("source") != "sofia-payments":
            return Response(status=400)

        Events = request.env["sofia.payment.event"].sudo()
        if Events.search_count([("event_id", "=", event_id)]):
            return Response(status=204)                     # repetido: ya se procesó
        result = request.env["sofia.payment.order"].sudo().sofia_handle_event(event)
        Events.create({"event_id": event_id, "event_type": event.get("type"),
                       "order_ref": (event.get("data") or {}).get("consumer_order_ref"), "result": result})
        _logger.info("SOFIA PAYMENTS: evento %s (%s) → %s", event_id, event.get("type"), result)
        return Response(status=204)
