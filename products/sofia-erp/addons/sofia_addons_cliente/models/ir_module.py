"""Visibilidad de los módulos personalizados por cliente (ADR-026)."""
import os

from odoo import _, fields, models, modules
from odoo.exceptions import UserError

RAIZ_CLIENTES = os.environ.get('SOFIA_CLIENTES_ROOT', '/mnt/clientes')
PREFIJO_BASE = 'sofia_tenant_'


def carpeta_cliente(ruta):
    """Carpeta de cliente (normalizada) que contiene el módulo, o None si es un módulo de la plataforma."""
    partes = os.path.relpath(os.path.realpath(ruta), os.path.realpath(RAIZ_CLIENTES)).split(os.sep)
    if partes[0] in ('.', '..'):
        return None
    return partes[0].lower().replace('-', '_')


def modulos_ajenos(base):
    """Nombres de los módulos que pertenecen a un cliente distinto del dueño de la base."""
    propia = base[len(PREFIJO_BASE):] if base.startswith(PREFIJO_BASE) else None
    return [
        manifiesto.name for manifiesto in modules.Manifest.all_addon_manifests()
        if carpeta_cliente(manifiesto.path) not in (None, propia)
    ]


class IrModuleModule(models.Model):
    _inherit = 'ir.module.module'

    sofia_visible = fields.Boolean(compute='_compute_sofia_visible', search='_search_sofia_visible')

    def _compute_sofia_visible(self):
        ajenos = set(modulos_ajenos(self.env.cr.dbname))
        for modulo in self:
            modulo.sofia_visible = modulo.name not in ajenos

    def _search_sofia_visible(self, operator, value):
        if operator not in ('in', 'not in'):
            return NotImplemented
        busca_visibles = (True in value) == (operator == 'in')
        return [('name', 'not in' if busca_visibles else 'in', modulos_ajenos(self.env.cr.dbname))]

    def update_list(self):
        # Odoo necesita ver todos los registros para no intentar crear de nuevo los ocultos.
        if not self.env.su:
            self.check_access('write')
        return super(IrModuleModule, self.sudo()).update_list()

    def _state_update(self, newstate, states_to_update, level=100):
        ajenos = set(modulos_ajenos(self.env.cr.dbname))
        if ajenos.intersection(self.sudo().mapped('name')):
            raise UserError(_('Este módulo no está disponible para su empresa.'))
        return super()._state_update(newstate, states_to_update, level=level)

    def button_uninstall(self):
        if not self.env.su and 'sofia_addons_cliente' in self.mapped('name'):
            raise UserError(_('Este módulo es parte de la plataforma y no se puede desinstalar.'))
        return super().button_uninstall()
