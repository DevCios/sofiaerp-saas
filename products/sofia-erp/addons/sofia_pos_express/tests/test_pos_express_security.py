# -*- coding: utf-8 -*-
"""Pruebas de seguridad e integridad de POS Express (acceso, idempotencia, precios, QR)."""
from odoo.tests import TransactionCase, tagged

from ..controllers.main import _user_can_use_pos


@tagged('post_install', '-at_install', 'sofia_pos_express')
class TestPosExpressSecurity(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.cashier_group = cls.env.ref('sofia_pos_express.group_pos_express_user')
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        group_field = 'group_ids' if 'group_ids' in Users._fields else 'groups_id'
        cls.cashier = Users.create({
            'name': 'Cajero Test', 'login': 'cajero_pos_test',
            'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)],
            group_field: [(6, 0, [cls.cashier_group.id])],
        })
        cls.other_cashier = Users.create({
            'name': 'Otro Cajero', 'login': 'otro_cajero_pos_test',
            'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)],
            group_field: [(6, 0, [cls.cashier_group.id])],
        })
        cls.internal_no_group = Users.create({
            'name': 'Interno sin grupo', 'login': 'interno_pos_test',
            'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)],
            group_field: [(6, 0, [cls.env.ref('base.group_user').id])],
        })
        cls.portal = Users.create({
            'name': 'Portal', 'login': 'portal_pos_test',
            'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)],
            group_field: [(6, 0, [cls.env.ref('base.group_portal').id])],
        })
        cls.config = cls.env['pos.express.config'].sudo().ensure_default_config(cls.company)
        cls.config.user_id = cls.cashier
        cls.session = cls.env['pos.express.session'].sudo().create({
            'config_id': cls.config.id, 'user_id': cls.cashier.id,
        })

    def _model(self, user):
        return self.env['pos.express.session'].with_user(user).with_context(
            allowed_company_ids=[self.company.id])

    def test_only_internal_cashiers_can_use_api(self):
        self.assertTrue(_user_can_use_pos(self.cashier))
        self.assertFalse(_user_can_use_pos(self.portal))
        self.assertFalse(_user_can_use_pos(self.internal_no_group))

    def test_session_assigned_to_other_cashier_is_denied(self):
        session, err = self._model(self.other_cashier)._pos_get_session(self.session.id)
        self.assertFalse(session)
        self.assertTrue(err)
        res = self._model(self.other_cashier).close_session_from_pos(self.session.id, 0.0)
        self.assertIn('error', res)
        self.assertEqual(self.session.state, 'opened')

    def test_owner_can_access_session(self):
        session, err = self._model(self.cashier)._pos_get_session(self.session.id)
        self.assertEqual(session, self.session)
        self.assertIsNone(err)

    def test_invalid_session_id(self):
        session, err = self._model(self.cashier)._pos_get_session('abc')
        self.assertFalse(session)
        self.assertTrue(err)

    def test_credit_note_rejects_non_pos_invoice(self):
        partner = self.env['res.partner'].create({'name': 'Cliente Web'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_line_ids': [(0, 0, {'name': 'Item', 'quantity': 1, 'price_unit': 10})],
        })
        res = self._model(self.cashier).create_credit_note(move.id, self.session.id)
        self.assertEqual(res.get('error'), 'Comprobante no encontrado.')

    def test_client_uuid_validation(self):
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=False,
            lines=[{'product_id': 0, 'qty': 1}], amount_paid=0,
            doc_type_code='03', payment_journal_id=False, sales_journal_id=False,
            client_uuid='bad uuid; drop',
        )
        self.assertEqual(res.get('error'), 'Identificador de venta inválido.')

    def test_rejects_non_positive_qty(self):
        product = self.env['product.product'].create({'name': 'Prod POS', 'list_price': 10.0, 'sale_ok': True})
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=False,
            lines=[{'product_id': product.id, 'qty': -3, 'price': 10.0}], amount_paid=0,
            doc_type_code='03', payment_journal_id=False, sales_journal_id=False,
        )
        self.assertIn('error', res)

    def test_existing_client_uuid_returns_same_move(self):
        partner = self.env['res.partner'].create({'name': 'Cliente POS', 'vat': '12345678'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'pos_express_session_id': self.session.id,
            'pos_express_client_uuid': '11111111-2222-4333-8444-555555555555',
            'invoice_line_ids': [(0, 0, {'name': 'Item', 'quantity': 1, 'price_unit': 10})],
        })
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=partner.id,
            lines=[{'product_id': 1, 'qty': 1}], amount_paid=10,
            doc_type_code='03', payment_journal_id=False, sales_journal_id=False,
            client_uuid='11111111-2222-4333-8444-555555555555',
        )
        self.assertTrue(res.get('duplicate'))
        self.assertEqual(res['ticket']['move_id'], move.id)

    def test_sunat_qr_payload_format(self):
        partner = self.env['res.partner'].create({'name': 'Cliente QR', 'vat': '12345678'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_line_ids': [(0, 0, {'name': 'Item', 'quantity': 1, 'price_unit': 10})],
        })
        payload = self.env['pos.express.session']._build_sunat_qr_payload(move)
        parts = payload.split('|')
        self.assertTrue(payload.endswith('|'))
        self.assertEqual(len(parts), 10)  # 9 campos + separador final
        self.assertEqual(parts[8], '12345678')

    def test_payment_code_classification(self):
        Journal = self.env['account.journal']
        Session = self.env['pos.express.session']
        cases = {'Yape Empresa': 'yape', 'PLIN': 'plin', 'Efectivo Caja': 'cash', 'Tarjeta Niubiz': 'card', 'BCP Soles': 'bank'}
        for name, expected in cases.items():
            journal = Journal.new({'name': name, 'type': 'bank', 'code': name[:5].upper()})
            self.assertEqual(Session._pos_payment_code(journal), expected, name)

    def test_partner_doc_odoo20_identifiers(self):
        Session = self.env['pos.express.session']
        ruc = self.env['res.partner'].create({'name': 'Empresa RUC', 'vat': '20100070970'})
        self.assertEqual(Session._pos_partner_doc(ruc), ('6', '20100070970'))
        vals = Session._pos_identity_vals('43592885')
        dni = self.env['res.partner'].create(dict(vals, name='Persona DNI'))
        self.assertEqual(Session._pos_partner_doc(dni), ('1', '43592885'))
        self.assertEqual(Session._pos_find_partner_by_doc('43592885', self.company), dni)

    def test_consult_existing_dni_does_not_crash(self):
        dni = self.env['res.partner'].create(dict(
            self.env['pos.express.session']._pos_identity_vals('41234567'), name='Cliente Existente'))
        res = self._model(self.cashier).consult_and_create_customer('41234567')
        self.assertTrue(res.get('exists'))
        self.assertEqual(res['id'], dni.id)
        self.assertEqual(res['vat'], '41234567')

    def test_save_and_search_customer(self):
        model = self._model(self.cashier)
        res = model.save_customer(doc_number='45678912', name='Cliente Formulario', phone='987654321',
                                  email='cliente@example.com', street='Av. Perú 123')
        self.assertTrue(res.get('success'), res)
        self.assertEqual((res['vat'], res['doc_type'], res['phone']), ('45678912', '1', '987654321'))
        found = model.search_customers('Formulario')
        self.assertIn(res['id'], [c['id'] for c in found])
        found_by_dni = model.search_customers('45678912')
        self.assertIn(res['id'], [c['id'] for c in found_by_dni])
        # Volver a guardar el mismo DNI actualiza el cliente, no lo duplica
        again = model.save_customer(doc_number='45678912', street='Jr. Nuevo 456')
        self.assertEqual(again['id'], res['id'])
        self.assertEqual(again['street'], 'Jr. Nuevo 456')

    def test_save_customer_validations(self):
        model = self._model(self.cashier)
        self.assertIn('error', model.save_customer(doc_number='123', name='X'))
        self.assertIn('error', model.save_customer(name='Sin correo', email='no-es-correo'))
        self.assertIn('error', model.save_customer(doc_number=''))  # sin nombre ni documento
        default = model._get_or_create_default_partner(self.company)
        self.assertIn('error', model.save_customer(partner_id=default.id, name='Hack'))

    # ---- Fase 1 ----
    def test_opening_only_once(self):
        session = self.env['pos.express.session'].sudo().create({
            'config_id': self.config.id, 'user_id': self.cashier.id})
        model = self._model(self.cashier)
        res = model.open_session_from_pos(session.id, 120.5)
        self.assertTrue(res.get('success'), res)
        self.assertTrue(session.opening_confirmed)
        self.assertEqual(session.opening_balance, 120.5)
        self.assertIn('error', model.open_session_from_pos(session.id, 10))

    def test_session_report_x(self):
        res = self._model(self.cashier).session_report(self.session.id)
        self.assertTrue(res.get('success'), res)
        self.assertEqual(res['report']['kind'], 'X')
        for key in ('sales_total', 'by_method', 'cash_expected', 'net_total'):
            self.assertIn(key, res['report'])

    def test_discount_cap_and_price_edit_for_cashier(self):
        self.config.sudo().write({'enable_discount': True, 'max_discount_pct': 10.0, 'allow_price_edit': False})
        product = self.env['product.product'].create({'name': 'Prod Desc', 'list_price': 100.0, 'sale_ok': True})
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=False,
            lines=[{'product_id': product.id, 'qty': 1, 'discount': 50, 'price': 1}], amount_paid=0,
            doc_type_code='03', payment_journal_id=False, sales_journal_id=False)
        self.assertIn('10', res.get('error', ''))

    def test_resend_sunat_rejects_foreign_move(self):
        partner = self.env['res.partner'].create({'name': 'No POS'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_line_ids': [(0, 0, {'name': 'Item', 'quantity': 1, 'price_unit': 10})],
        })
        self.assertIn('error', self._model(self.cashier).resend_sunat(move.id))

    def test_payment_method_line_created_when_missing(self):
        journal = self.env['account.journal'].create({
            'name': 'Efectivo POS Test', 'type': 'cash', 'code': 'EPT', 'company_id': self.company.id})
        journal.inbound_payment_method_line_ids.unlink()
        Session = self.env['pos.express.session']
        line = Session._pos_payment_method_line(journal, 'inbound')
        self.assertTrue(line)
        self.assertEqual(line.journal_id, journal)
        self.assertEqual(Session._pos_payment_method_line(journal, 'inbound'), line)  # no duplica

    # ---- Fase 2 ----
    def _make_manager_with_pin(self, pin='4321'):
        Users = self.env['res.users'].with_context(no_reset_password=True)
        group_field = 'group_ids' if 'group_ids' in Users._fields else 'groups_id'
        manager = Users.create({
            'name': 'Supervisor POS', 'login': 'supervisor_pos_test',
            'company_id': self.company.id, 'company_ids': [(6, 0, self.company.ids)],
            group_field: [(6, 0, [self.env.ref('sofia_pos_express.group_pos_express_manager').id])],
        })
        manager.sudo().write({'pos_express_pin': pin})
        return manager

    def test_pin_is_hashed_and_verified(self):
        manager = self._make_manager_with_pin('4321')
        stored = manager.sudo().pos_express_pin_hash
        self.assertTrue(stored.startswith('pbkdf2$'))
        self.assertNotIn('4321', stored)
        self.assertTrue(manager._pos_check_pin('4321'))
        self.assertFalse(manager._pos_check_pin('1234'))
        model = self._model(self.cashier)
        self.assertEqual(model._pos_verify_pin('4321', manager_only=True), manager)
        self.assertFalse(model._pos_verify_pin('9999', manager_only=True))

    def test_pin_must_be_unique_and_numeric(self):
        self._make_manager_with_pin('5555')
        with self.assertRaises(Exception):
            self.cashier.sudo().write({'pos_express_pin': '5555'})
        with self.assertRaises(Exception):
            self.cashier.sudo().write({'pos_express_pin': '12ab'})

    def test_supervisor_required_for_cashier_credit_note(self):
        model = self._model(self.cashier)
        sup, err = model._pos_require_supervisor(False, 'NC')
        self.assertTrue(err and err.get('need_pin'))
        self._make_manager_with_pin('2468')
        sup, err = model._pos_require_supervisor('2468', 'NC')
        self.assertIsNone(err)
        self.assertEqual(sup.login, 'supervisor_pos_test')

    def test_cashier_token_roundtrip(self):
        self.cashier.sudo().write({'pos_express_pin': '7777'})
        model = self._model(self.cashier)
        res = model.switch_cashier(self.session.id, '7777')
        self.assertTrue(res.get('success'), res)
        self.assertEqual(model._pos_cashier_from_token(res['cashier_token'], self.session), self.cashier)
        self.assertFalse(model._pos_cashier_from_token(res['cashier_token'] + 'x', self.session))
        self.assertIn('error', model.switch_cashier(self.session.id, '0000'))

    def test_partial_refundable_lines(self):
        partner = self.env['res.partner'].create({'name': 'Cliente NC Parcial'})
        product = self.env['product.product'].create({'name': 'Prod NC', 'list_price': 10.0})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id, 'pos_express_session_id': self.session.id,
            'invoice_line_ids': [(0, 0, {'product_id': product.id, 'quantity': 3, 'price_unit': 10})],
        })
        move.action_post()
        remaining = self._model(self.cashier)._pos_refundable_lines(move)
        line_id = move.invoice_line_ids.id
        self.assertEqual(remaining[line_id]['refundable'], 3)
        self.assertFalse(self._model(self.cashier)._pos_is_reversed(move))

    def test_nrus_keeps_fixed_taxes(self):
        Tax = self.env['account.tax']
        icbper = Tax.create({'name': 'ICBPER test', 'amount_type': 'fixed', 'amount': 0.5,
                             'type_tax_use': 'sale', 'company_id': self.company.id})
        igv = Tax.create({'name': 'IGV test', 'amount_type': 'percent', 'amount': 18,
                          'type_tax_use': 'sale', 'company_id': self.company.id})
        nrus = Tax.create({'name': 'Inafecto test', 'amount_type': 'percent', 'amount': 0,
                           'type_tax_use': 'sale', 'company_id': self.company.id})
        product = self.env['product.product'].create({'name': 'Bolsa', 'taxes_id': [(6, 0, (icbper | igv).ids)]})
        Session = self.env['pos.express.session']
        self.assertEqual(Session._pos_line_taxes(product, self.company, nrus), nrus | icbper)
        self.assertEqual(Session._pos_line_taxes(product, self.company), icbper | igv)

    # ---- Fase 3 ----
    def test_pricelists_disabled_use_list_price(self):
        self.config.sudo().use_pricelists = False
        product = self.env['product.product'].create({'name': 'Prod Lista', 'list_price': 12.5, 'sale_ok': True})
        Session = self.env['pos.express.session']
        self.assertFalse(Session._pos_pricelist(self.env['res.partner'], self.config))
        self.assertEqual(Session._pos_price(product, Session._pos_pricelist(self.env['res.partner'], self.config)), 12.5)
        res = self._model(self.cashier).customer_prices(self.session.id, False)
        self.assertEqual(res.get('prices'), {})

    def test_pricelist_price_used_by_checkout_helper(self):
        pricelist = self.env['product.pricelist'].create({
            'name': 'Mayorista test', 'company_id': self.company.id,
            'item_ids': [(0, 0, {'applied_on': '3_global', 'compute_price': 'percentage', 'percent_price': 10})],
        })
        self.config.sudo().write({'use_pricelists': True, 'pricelist_id': pricelist.id})
        product = self.env['product.product'].create({'name': 'Prod Mayorista', 'list_price': 100.0, 'sale_ok': True})
        Session = self.env['pos.express.session']
        default = Session._get_or_create_default_partner(self.company)
        pl = Session._pos_pricelist(default, self.config)
        self.assertEqual(pl, pricelist)
        self.assertAlmostEqual(Session._pos_price(product, pl), 90.0)
        prices = self._model(self.cashier).customer_prices(self.session.id, False)['prices']
        self.assertAlmostEqual(prices[str(product.id)], 90.0)

    def test_credit_sale_requires_identified_customer(self):
        term = self.env['account.payment.term'].search([], limit=1)
        if not term:
            self.skipTest('Sin plazos de pago en la base')
        self.config.sudo().write({'allow_credit_sale': True, 'credit_payment_term_id': term.id})
        product = self.env['product.product'].create({'name': 'Prod Crédito', 'list_price': 10.0, 'sale_ok': True})
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=False, lines=[{'product_id': product.id, 'qty': 1}],
            amount_paid=0, doc_type_code='03', payment_journal_id='credit', sales_journal_id=False)
        self.assertIn('identificado', res.get('error', ''))
        self.config.sudo().allow_credit_sale = False
        res = self._model(self.cashier).submit_checkout(
            session_id=self.session.id, partner_id=False, lines=[{'product_id': product.id, 'qty': 1}],
            amount_paid=0, doc_type_code='03', payment_journal_id='credit', sales_journal_id=False)
        self.assertIn('no están habilitadas', res.get('error', ''))

    def test_credit_limit_message(self):
        partner = self.env['res.partner'].create({'name': 'Cliente con límite', 'credit_limit': 50.0})
        if 'use_partner_credit_limit' in partner._fields:
            partner.use_partner_credit_limit = True
        Session = self.env['pos.express.session']
        self.assertFalse(Session._pos_credit_limit_exceeded(partner, 20.0))
        self.assertIn('límite', Session._pos_credit_limit_exceeded(partner, 80.0))

    def test_weight_uom_detection(self):
        kg = self.env['uom.uom'].search([('name', 'in', ('kg', 'Kg', 'KG'))], limit=1)
        units = self.env.ref('uom.product_uom_unit')
        Session = self.env['pos.express.session']
        if kg:
            self.assertTrue(Session._pos_is_weight_uom(kg))
        self.assertFalse(Session._pos_is_weight_uom(units))

    def test_images_and_dashboard(self):
        product = self.env['product.product'].create({'name': 'Prod Sin Imagen', 'list_price': 1.0, 'sale_ok': True})
        res = self._model(self.cashier).product_images([product.id, 'x'])
        self.assertIn('error', res)
        res = self._model(self.cashier).product_images([product.id])
        self.assertEqual(res.get('images'), {})
        dash = self._model(self.cashier).day_dashboard(self.session.id)
        self.assertTrue(dash.get('success'), dash)
        for key in ('net_total', 'avg_ticket', 'by_hour', 'top_products', 'by_method'):
            self.assertIn(key, dash)
