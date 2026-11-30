# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    pos_express_session_id = fields.Many2one(
        'pos.express.session',
        string='Turno POS Express',
        copy=False,
        index=True,
    )
    pos_express_client_uuid = fields.Char(
        string='ID de Venta POS (idempotencia)',
        copy=False,
        readonly=True,
        help='Identificador generado por el terminal para evitar comprobantes duplicados al reintentar.',
    )

    def init(self):
        super().init()
        # Unicidad por empresa: un reintento concurrente nunca genera dos comprobantes SUNAT.
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS account_move_pos_express_client_uuid_uniq
            ON account_move (company_id, pos_express_client_uuid)
            WHERE pos_express_client_uuid IS NOT NULL
        """)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    pos_express_session_id = fields.Many2one(
        'pos.express.session',
        string='Turno POS Express',
        copy=False,
        index=True,
    )


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    pos_express_session_id = fields.Many2one(
        'pos.express.session',
        string='Turno POS Express',
        copy=False,
        index=True,
    )
