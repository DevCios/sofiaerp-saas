# -*- coding: utf-8 -*-
"""Orden de pago local de Odoo frente a SOFIA PAY (ADR-018).

El pedido es de Odoo; el pago es de SOFIA PAY. Odoo nunca habla con Mercado Pago ni guarda su token: crea la orden en
SOFIA PAY, redirige al checkout y solo da por pagado lo que llega en un **evento firmado** con el mismo importe y
moneda, o lo que SOFIA PAY confirma al consultarlo (respaldo). Lo que hay que hacer al cobrar (por ejemplo, aprovisionar
un ERP) lo implementa cada addon en `_sofia_on_paid`, con reintentos por cron y una sola ejecución exitosa.
"""
import logging
import secrets
import string
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from psycopg2 import OperationalError

from odoo import api, fields, models

from ..tools.payments_api import PaymentsApi, PaymentsError, settings_from_env

_logger = logging.getLogger(__name__)
MAX_PROCESS_ATTEMPTS = 8
SECRET_TTL_HOURS = 24


def _money(value):
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return None


class SofiaPaymentOrder(models.Model):
    _name = "sofia.payment.order"
    _description = "Orden de pago en SOFIA PAY"
    _order = "id desc"

    name = fields.Char("Referencia", required=True, readonly=True, copy=False, index=True)
    purpose = fields.Selection([("generic", "Genérico")], required=True, default="generic", readonly=True)
    state = fields.Selection([
        ("draft", "Borrador"), ("pending", "Pendiente de pago"), ("paid", "Pagada"),
        ("cancelled", "Cancelada o vencida"), ("refunded", "Reembolsada"), ("anomaly", "Anomalía (revisar)"),
    ], default="draft", required=True, readonly=True, index=True)
    amount = fields.Monetary("Importe", required=True, readonly=True, currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", required=True, readonly=True,
                                  default=lambda self: self.env.ref("base.PEN", raise_if_not_found=False))
    concept = fields.Char("Concepto", required=True, readonly=True)
    payer_email = fields.Char("Correo del pagador", readonly=True)
    partner_id = fields.Many2one("res.partner", readonly=True)
    sale_order_id = fields.Many2one("sale.order", readonly=True)
    payload = fields.Json("Datos del pedido", readonly=True)
    payment_order_id = fields.Char("Orden en SOFIA PAY (po_…)", readonly=True, copy=False, index=True)
    checkout_url = fields.Char(readonly=True, copy=False)
    provider_payment_id = fields.Char("Pago en Mercado Pago", readonly=True, copy=False)
    paid_at = fields.Datetime(readonly=True, copy=False)
    last_detail = fields.Char("Último detalle", readonly=True)
    # Lo que hay que hacer al cobrar: una sola vez, con reintentos
    process_state = fields.Selection([("none", "Nada pendiente"), ("pending", "Pendiente"), ("done", "Hecho"),
                                      ("error", "Error (revisar)")], default="none", readonly=True, index=True)
    process_attempts = fields.Integer(readonly=True)
    process_error = fields.Text(readonly=True)
    # Enlace de la página de resultado con el navegador que compró (nunca se envía a SOFIA PAY)
    access_token = fields.Char(readonly=True, copy=False, groups="base.group_system")
    # Dato que se muestra UNA sola vez al comprador (p. ej. contraseña temporal) y se borra al mostrarlo o a las 24 h
    secret_once = fields.Char(readonly=True, copy=False, groups="base.group_system")
    secret_set_at = fields.Datetime(readonly=True, copy=False)

    _name_unique = models.Constraint("unique(name)", "La referencia de la orden de pago debe ser única.")
    _payment_order_unique = models.Constraint("unique(payment_order_id)", "Esa orden de SOFIA PAY ya está vinculada.")

    # --- configuración --------------------------------------------------------------------------------------------
    @api.model
    def _sofia_settings(self):
        return settings_from_env()

    @api.model
    def _sofia_enabled(self):
        return self._sofia_settings()["enabled"]

    @api.model
    def _sofia_api(self):
        cfg = self._sofia_settings()
        return PaymentsApi(cfg["url"], cfg["api_key"])

    @api.model
    def _sofia_new_reference(self, prefix="ERP"):
        alphabet = string.ascii_uppercase + string.digits
        return "%s-%s-%s" % (prefix, fields.Date.today().strftime("%Y%m%d"),
                             "".join(secrets.choice(alphabet) for _ in range(8)))

    # --- creación -------------------------------------------------------------------------------------------------
    @api.model
    def sofia_create_and_start(self, values, return_url_base, product_code, organization_ref):
        """Crea la orden local y la orden en SOFIA PAY. Devuelve el registro (con `checkout_url`).

        `return_url_base` es la URL https pública de este sitio (SOFIA PAY solo acepta retornos a dominios autorizados).
        Lanza PaymentsError si SOFIA PAY no la crea: el comprador ve un error, nunca un "pago" falso.
        """
        order = self.sudo().create({**values, "name": self._sofia_new_reference(),
                                    "access_token": secrets.token_urlsafe(32), "state": "draft"})
        return_url = "%s/checkout/success?ref=%s" % (return_url_base.rstrip("/"), order.name)
        remote = self._sofia_api().create_order(
            ref=order.name, amount="%.2f" % order.amount, concept=order.concept, return_url=return_url,
            product_code=product_code, organization_ref=organization_ref, payer_email=order.payer_email,
            customer_ref=str(order.partner_id.id) if order.partner_id else None)
        order.write({"payment_order_id": remote["id"], "checkout_url": remote.get("checkout_url"), "state": "pending"})
        return order

    # --- eventos y consultas --------------------------------------------------------------------------------------
    def _sofia_apply(self, status, amount=None, currency=None, provider_payment_id=None, detail=None, source="evento"):
        """Aplica un estado confirmado por SOFIA PAY. Idempotente: repetir el mismo estado no cambia nada."""
        self.ensure_one()
        if status == "approved":
            if self.state == "paid":
                return "duplicado"
            if self.state not in ("pending", "draft"):
                _logger.warning("Orden %s: aprobación recibida en estado %s (se ignora)", self.name, self.state)
                return "ignorado"
            if _money(amount) != _money(self.amount) or (currency or "").upper() != (self.currency_id.name or "PEN"):
                self.write({"state": "anomaly", "last_detail": "Importe o moneda distintos: %s %s (esperado %s %s), %s"
                            % (amount, currency, self.amount, self.currency_id.name, source)})
                _logger.error("Orden %s: ANOMALÍA de importe o moneda (%s %s)", self.name, amount, currency)
                return "anomalia"
            self.write({"state": "paid", "paid_at": fields.Datetime.now(), "provider_payment_id": provider_payment_id,
                        "process_state": "pending", "last_detail": "Pago aprobado (%s)" % source})
            self._sofia_process()
            return "pagada"
        if status in ("cancelled", "expired") and self.state in ("pending", "draft"):
            self.write({"state": "cancelled", "last_detail": detail or status})
            return "cancelada"
        if status in ("refunded",) and self.state == "paid":
            self.write({"state": "refunded", "last_detail": detail or status})
            return "reembolsada"
        if status == "rejected" and self.state == "pending":
            self.write({"last_detail": "Intento rechazado: %s" % (detail or "-")})
            return "rechazado"
        return "sin cambios"

    @api.model
    def sofia_handle_event(self, event):
        """Evento ya verificado (firma y ventana). Devuelve un texto para el registro."""
        data = event.get("data") or {}
        order = self.sudo().search([("name", "=", data.get("consumer_order_ref"))], limit=1)
        if not order:
            return "orden desconocida"
        if order.payment_order_id and data.get("payment_order_id") != order.payment_order_id:
            _logger.error("Evento %s: payment_order_id no coincide con la orden %s", event.get("event_id"), order.name)
            return "orden de pago distinta"
        mapping = {"payment.approved": "approved", "payment.rejected": "rejected", "payment.cancelled": "cancelled",
                   "payment.refunded": "refunded"}
        status = mapping.get(event.get("type"))
        if not status:
            return "tipo sin acción"
        return order._sofia_apply(status, amount=data.get("amount"), currency=data.get("currency"),
                                  provider_payment_id=data.get("provider_payment_id"),
                                  detail=data.get("status_detail") or data.get("reason"))

    def sofia_refresh_from_payments(self):
        """Respaldo si el evento no llegó: SOFIA PAY es la fuente de verdad del pago."""
        for order in self.filtered(lambda o: o.state == "pending" and o.payment_order_id):
            try:
                remote = self._sofia_api().get_order(order.payment_order_id)
            except PaymentsError as exc:
                _logger.warning("Orden %s: no se pudo consultar SOFIA PAY (%s)", order.name, exc)
                continue
            if remote.get("consumer_order_ref") != order.name:
                _logger.error("Orden %s: SOFIA PAY devolvió otra referencia", order.name)
                continue
            approved = [t for t in remote.get("transactions") or [] if t.get("status") == "approved"]
            order._sofia_apply(remote.get("status"), amount=remote.get("amount"), currency=remote.get("currency"),
                               provider_payment_id=approved[0]["provider_payment_id"] if approved else None,
                               source="consulta")

    # --- lo que se hace al cobrar ---------------------------------------------------------------------------------
    def _sofia_on_paid(self):
        """Lo implementa cada addon según `purpose`. Debe ser idempotente; si lanza una excepción, se reintenta."""
        return None

    def _sofia_process(self):
        for order in self.filtered(lambda o: o.state == "paid" and o.process_state in ("pending", "error")):
            try:
                with self.env.cr.savepoint():
                    terminado = order._sofia_on_paid()
                if terminado is False:  # en curso: sigue pendiente y el cron vuelve a preguntar
                    continue
                order.write({"process_state": "done", "process_error": False})
            except OperationalError:
                # Dejar que Odoo reintente automáticamente ante SerializationFailure (concurrencia webhook + retorno)
                raise
            except Exception as exc:  # noqa: BLE001 — se registra y se reintenta por cron
                attempts = order.process_attempts + 1
                order.write({"process_attempts": attempts, "process_error": str(exc)[:2000],
                             "process_state": "error" if attempts >= MAX_PROCESS_ATTEMPTS else "pending"})
                _logger.exception("Orden %s: falló el proceso posterior al pago (intento %s)", order.name, attempts)

    def sofia_take_secret(self):
        """Devuelve el dato de un solo uso y lo borra."""
        self.ensure_one()
        value = self.sudo().secret_once
        if value:
            self.sudo().write({"secret_once": False})
        return value

    # --- tareas programadas ---------------------------------------------------------------------------------------
    @api.model
    def _cron_sofia_process(self):
        self.sudo().search([("state", "=", "paid"), ("process_state", "=", "pending")], limit=50)._sofia_process()

    @api.model
    def _cron_sofia_reconcile(self):
        if not self._sofia_enabled():
            return
        cutoff = fields.Datetime.now() - timedelta(minutes=5)
        self.sudo().search([("state", "=", "pending"), ("create_date", "<", cutoff)], limit=50).sofia_refresh_from_payments()
        stale = fields.Datetime.now() - timedelta(hours=SECRET_TTL_HOURS)
        self.sudo().search([("secret_set_at", "<", stale), ("secret_set_at", "!=", False)]).write(
            {"secret_once": False, "secret_set_at": False})


class SofiaPaymentEvent(models.Model):
    """Eventos ya procesados: idempotencia por event_id (SOFIA PAY entrega "al menos una vez")."""
    _name = "sofia.payment.event"
    _description = "Evento recibido de SOFIA PAY"
    _order = "id desc"

    event_id = fields.Char(required=True, readonly=True, index=True)
    event_type = fields.Char(readonly=True)
    order_ref = fields.Char(readonly=True)
    result = fields.Char(readonly=True)

    _event_unique = models.Constraint("unique(event_id)", "Evento ya procesado.")
