# -*- coding: utf-8 -*-
"""20.0.1.1.0: la API de POS Express ahora exige el grupo "POS Express: Cajero".

Para no dejar sin acceso a cajeros existentes, se asigna el grupo a los usuarios
internos que ya abrieron turnos o figuran como cajero principal de una caja, y al admin.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    group = env.ref('sofia_pos_express.group_pos_express_user', raise_if_not_found=False)
    if not group:
        return
    users = env['pos.express.session'].search([]).mapped('user_id')
    users |= env['pos.express.config'].with_context(active_test=False).search([]).mapped('user_id')
    admin = env.ref('base.user_admin', raise_if_not_found=False)
    if admin:
        users |= admin
    users = users.filtered(lambda u: u.active and not u.share)
    if users:
        field = 'user_ids' if 'user_ids' in group._fields else 'users'
        group.write({field: [(4, u.id) for u in users]})
