# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'sofia_pe_taxes')
class TestPeTaxes(TransactionCase):

    def test_ensure_pe_taxes_idempotent(self):
        company = self.env.company
        if company.country_id and company.country_id.code != 'PE':
            self.skipTest('La empresa de pruebas no es peruana')
        Tax = self.env['account.tax']
        generic_group = self.env['account.tax.group'].create({'name': 'Genérico test'})
        generic = Tax.create({'name': '15% test', 'amount': 15.0, 'amount_type': 'percent',
                              'type_tax_use': 'sale', 'company_id': company.id,
                              'tax_group_id': generic_group.id})
        company.account_sale_tax_id = generic
        product = self.env['product.template'].create({'name': 'Prod IGV', 'taxes_id': [(6, 0, generic.ids)]})

        company._sofia_ensure_pe_taxes()

        igv = company.account_sale_tax_id
        self.assertEqual(igv.amount, 18.0)
        self.assertEqual(igv.l10n_pe_edi_tax_code, '1000')
        self.assertEqual(igv.tax_group_id.l10n_pe_edi_code, 'IGV')
        self.assertIn(igv, product.taxes_id)
        self.assertNotIn(generic, product.taxes_id)
        self.assertFalse(generic.active)
        for code in ('9997', '9998', '9995', '9996', '7152'):
            self.assertTrue(Tax.search([('company_id', '=', company.id), ('l10n_pe_edi_tax_code', '=', code),
                                        ('type_tax_use', '=', 'sale')]), code)
        icbper = Tax.search([('company_id', '=', company.id), ('l10n_pe_edi_tax_code', '=', '7152')], limit=1)
        self.assertEqual((icbper.amount_type, icbper.amount), ('fixed', 0.5))

        count = Tax.with_context(active_test=False).search_count([('company_id', '=', company.id)])
        company._sofia_ensure_pe_taxes()
        self.assertEqual(Tax.with_context(active_test=False).search_count([('company_id', '=', company.id)]), count)

    def test_fiscal_country_is_peru(self):
        company = self.env.company
        if company.country_id and company.country_id.code != 'PE':
            self.skipTest('La empresa de pruebas no es peruana')
        company._sofia_ensure_pe_taxes()
        pe = self.env.ref('base.pe')
        self.assertEqual(company.account_fiscal_country_id, pe)
        igv = company.account_sale_tax_id
        self.assertEqual(igv.country_id, pe)
