# -*- coding: utf-8 -*-
"""Suscripciones de sofiaerp.com cobradas por SOFIA PAYMENTS (primer consumidor, ADR-018).

Al cobrar se aprovisiona el ERP en el Control Plane UNA sola vez (con reintentos por cron si falla). La contraseña
temporal se guarda solo hasta mostrarla una vez al navegador que compró (máximo 24 h).
"""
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
            plan_code=PLAN_CODES.get(data.get("plan"), "SOFIA-PLAN-PRO"), billing_cycle=data.get("billing", "anual"),
            users_count=data.get("users", 1))
        if not result.get("success"):
            # Se reintenta por cron (sofia_payments_client); el pago ya está registrado y no se pierde
            raise RuntimeError("El Control Plane no aprovisionó el ERP: %s" % (result.get("error") or "sin detalle")[:500])
        values = {"last_detail": "ERP aprovisionado" if not result.get("already_exists") else "El ERP ya existía"}
        if result.get("password"):
            values.update(secret_once=result["password"], secret_set_at=fields.Datetime.now())
        self.sudo().write(values)
        return res
