# -*- coding: utf-8 -*-
"""Suscripciones de sofiaerp.com cobradas por SOFIA PAY (primer consumidor, ADR-018).

Al cobrar se aprovisiona el ERP en el Control Plane UNA sola vez (con reintentos por cron si falla). La contraseña
temporal se guarda solo hasta mostrarla una vez al navegador que compró (máximo 24 h).
"""
from datetime import timedelta

from odoo import fields, models


class SofiaPaymentOrder(models.Model):
    _inherit = "sofia.payment.order"

    purpose = fields.Selection(selection_add=[("erp_subscription", "Suscripción SOFIA ERP")],
                               ondelete={"erp_subscription": "cascade"})

    def _sofia_on_paid(self):
        res = super()._sofia_on_paid()
        if self.purpose != "erp_subscription":
            return res
        # Importación diferida: el controlador importa el modelo y no al revés
        from ..controllers.checkout import PLAN_CODES, trigger_control_plane_provisioning
        data = self.payload or {}
        result = trigger_control_plane_provisioning(
            subdomain=data["subdomain"], company_name=data.get("company_name"), admin_email=data["email"],
            payment_reference=self.name, plan_code=PLAN_CODES.get(data.get("plan"), "SOFIA-PLAN-PRO"),
            billing_cycle=data.get("billing", "anual"), users_count=data.get("users", 1))
        if not result.get("success"):
            # Se reintenta por cron (sofia_pay_client); el pago ya está registrado y no se pierde
            raise RuntimeError("El Control Plane no aprovisionó el ERP: %s" % (result.get("error") or "sin detalle")[:500])
        if not result.get("ready"):
            # Aún se está creando (ADR-027): sigue pendiente sin gastar intentos durante la primera hora
            if self.paid_at and fields.Datetime.now() - self.paid_at > timedelta(hours=1):
                raise RuntimeError("El ERP sigue sin estar activo una hora después del pago")
            return False
        self.sudo().write({"last_detail": "ERP aprovisionado", "secret_once": result["password"],
                           "secret_set_at": fields.Datetime.now()})
        return res
