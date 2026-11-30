# -*- coding: utf-8 -*-
"""Diarios Boleta / Factura / Ticket interno de POS Express."""
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPosExpressSaleJournals(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Config = self.env['pos.express.config'].sudo()
        self.Session = self.env['pos.express.session'].sudo()
        self.company = self.env.company

    def test_ensure_is_idempotent_and_has_internal_ticket(self):
        first = self.Config.ensure_pe_sale_journals(self.company)
        second = self.Config.ensure_pe_sale_journals(self.company)
        self.assertEqual(first, second, 'Volver a ejecutarlo no debe crear diarios nuevos')
        internal = first.filtered(lambda j: not j.l10n_latam_use_documents)
        self.assertEqual(len(internal), 1, 'Debe existir un diario de ticket interno')
        self.assertEqual(self.Session._pos_journal_doc_codes(internal), ['00'])

    def test_document_journals_emit_boleta_and_factura(self):
        journals = self.Config.ensure_pe_sale_journals(self.company)
        codes = set()
        for journal in journals.filtered('l10n_latam_use_documents'):
            codes.update(self.Session._pos_journal_doc_codes(journal))
        self.assertIn('03', codes)
        self.assertIn('01', codes)

    def test_internal_move_is_never_sunat(self):
        journals = self.Config.ensure_pe_sale_journals(self.company)
        internal = journals.filtered(lambda j: not j.l10n_latam_use_documents)
        partner = self.env['res.partner'].create({'name': 'Cliente ticket interno'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id, 'journal_id': internal.id,
            'invoice_line_ids': [(0, 0, {'name': 'Item', 'quantity': 1, 'price_unit': 10.0, 'tax_ids': False})],
        })
        move.action_post()
        self.assertTrue(self.Session._pos_is_internal(move))
        self.assertEqual(self.Session._pos_sunat_info(move)[0], 'INTERNO')
        if 'l10n_pe_edi_is_required' in move._fields:
            self.assertFalse(move.l10n_pe_edi_is_required)
        ticket = self.Session._serialize_ticket(move)
        self.assertEqual(ticket['doc_badge'], 'TICKET INTERNO')
        self.assertFalse(ticket['qr_image'])
        self.assertIn('error', self.Session.resend_sunat(move.id) or {'error': 'sin acceso'})
