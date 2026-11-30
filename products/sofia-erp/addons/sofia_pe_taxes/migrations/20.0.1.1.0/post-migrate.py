# -*- coding: utf-8 -*-
"""20.0.1.1.0: país fiscal de la empresa = Perú (los impuestos SUNAT son de Perú; si no, Odoo
rechaza los asientos con "impuestos no compatibles con su país fiscal") y re-ejecuta la rutina."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company'].search([])._sofia_ensure_pe_taxes()
