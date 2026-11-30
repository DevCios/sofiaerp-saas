# -*- coding: utf-8 -*-
"""20.0.3.1.0: completa los impuestos SUNAT (IGV 18%, exonerado, inafecto, ICBPER...) en las
empresas que quedaron con el plan contable genérico (impuesto "15%")."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.company'].search([])._sofia_ensure_pe_taxes()
