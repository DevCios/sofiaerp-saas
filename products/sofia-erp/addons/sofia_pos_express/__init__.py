# -*- coding: utf-8 -*-
from . import models
from . import controllers


def post_init_create_yape_plin(env):
    """Crea diarios contables Yape y Plin (uso POS Express y Facturación; nunca compras web)."""
    for company in env['res.company'].sudo().search([]):
        env['pos.express.config'].sudo().ensure_peru_digital_wallets(company)
        env['pos.express.config'].sudo().ensure_pe_sale_journals(company)
    # La API exige el grupo Cajero: el administrador lo recibe (como Administrador POS) al instalar.
    manager = env.ref('sofia_pos_express.group_pos_express_manager', raise_if_not_found=False)
    admin = env.ref('base.user_admin', raise_if_not_found=False)
    if manager and admin:
        field = 'user_ids' if 'user_ids' in manager._fields else 'users'
        manager.sudo().write({field: [(4, admin.id)]})

