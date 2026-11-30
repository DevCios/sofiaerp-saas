# -*- coding: utf-8 -*-
"""20.0.1.5.0: diarios de venta Boleta (B001/BC01), Factura (F001/FC01) y Ticket interno (sin SUNAT).

Se crean en cada empresa (plantilla y tenants) solo si la empresa aún no emite ese tipo de
documento en otro diario, y se vinculan a las cajas POS Express.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for company in env['res.company'].search([]):
        if company.country_id and company.country_id.code != 'PE':
            continue
        env['pos.express.config'].ensure_pe_sale_journals(company)
