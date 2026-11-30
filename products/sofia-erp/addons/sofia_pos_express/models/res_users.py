# -*- coding: utf-8 -*-
"""PIN de POS Express por usuario (supervisor / cambio de cajero).

El PIN nunca se guarda en claro: se almacena PBKDF2-SHA256 con sal aleatoria por usuario.
Solo los administradores de POS Express pueden asignarlo (campo no almacenado con inverse).
"""
import base64
import hashlib
import hmac
import os
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

PIN_ITERATIONS = 120_000


def _hash_pin(pin, salt=None):
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac('sha256', pin.encode('utf-8'), salt, PIN_ITERATIONS)
    return f"pbkdf2${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def _check_pin(pin, stored):
    try:
        algo, salt_b64, digest_b64 = (stored or '').split('$')
        if algo != 'pbkdf2':
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except (ValueError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac('sha256', pin.encode('utf-8'), salt, PIN_ITERATIONS)
    return hmac.compare_digest(digest, expected)


class ResUsers(models.Model):
    _inherit = 'res.users'

    pos_express_pin_hash = fields.Char(copy=False, groups='base.group_system')
    pos_express_pin = fields.Char(
        string='PIN POS Express',
        compute='_compute_pos_express_pin',
        inverse='_inverse_pos_express_pin',
        groups='sofia_pos_express.group_pos_express_manager',
        help='PIN de 4 a 6 dígitos para autorizar acciones de supervisor y cambiar de cajero en POS Express. '
             'Déjalo vacío para no modificarlo; escribe 0 para quitarlo.',
    )
    pos_express_has_pin = fields.Boolean(
        string='Tiene PIN POS Express', compute='_compute_pos_express_pin',
        groups='sofia_pos_express.group_pos_express_manager',
    )

    def _compute_pos_express_pin(self):
        for user in self:
            user.pos_express_pin = ''
            user.pos_express_has_pin = bool(user.sudo().pos_express_pin_hash)

    def _inverse_pos_express_pin(self):
        for user in self:
            pin = re.sub(r'\s', '', user.pos_express_pin or '')
            if not pin:
                continue
            if pin == '0':
                user.sudo().pos_express_pin_hash = False
                continue
            if not pin.isdigit() or not 4 <= len(pin) <= 6:
                raise UserError('El PIN de POS Express debe tener entre 4 y 6 dígitos.')
            if user.sudo()._pos_pin_in_use(pin):
                raise UserError('Ese PIN ya lo usa otro usuario de la empresa. Elige uno distinto.')
            user.sudo().pos_express_pin_hash = _hash_pin(pin)

    def _pos_pin_in_use(self, pin):
        """El PIN identifica al usuario en el POS: debe ser único entre los usuarios de sus empresas."""
        self.ensure_one()
        others = self.sudo().search([
            ('id', '!=', self.id), ('pos_express_pin_hash', '!=', False),
            ('company_ids', 'in', self.company_ids.ids),
        ])
        return any(_check_pin(pin, u.pos_express_pin_hash) for u in others)

    def _pos_check_pin(self, pin):
        self.ensure_one()
        return _check_pin(pin, self.sudo().pos_express_pin_hash)

    @api.model
    def _pos_user_by_pin(self, pin, company):
        """Usuario interno de la empresa con ese PIN, o vacío."""
        candidates = self.sudo().search([
            ('pos_express_pin_hash', '!=', False), ('share', '=', False),
            ('active', '=', True), ('company_ids', 'in', company.id),
        ])
        for user in candidates:
            if _check_pin(pin, user.pos_express_pin_hash):
                return user
        return self.browse()
