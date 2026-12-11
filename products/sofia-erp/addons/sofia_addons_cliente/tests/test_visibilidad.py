from odoo.tests import TransactionCase, tagged

from ..models import ir_module


@tagged('post_install', '-at_install')
class TestVisibilidad(TransactionCase):

    def test_carpeta_cliente(self):
        raiz = ir_module.RAIZ_CLIENTES
        self.assertEqual(ir_module.carpeta_cliente(raiz + '/Pruebas-Tippic/mod'), 'pruebas_tippic')
        self.assertIsNone(ir_module.carpeta_cliente('/mnt/products/sofia-erp/addons/mod'))

    def test_modulos_de_la_plataforma_visibles(self):
        usuario = self.env.ref('base.user_admin')
        base = self.env['ir.module.module'].with_user(usuario).search([('name', '=', 'base')])
        self.assertTrue(base.sofia_visible)
