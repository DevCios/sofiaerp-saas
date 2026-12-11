# -*- coding: utf-8 -*-
"""Envío completo a una SUNAT simulada (token, envío, ticket, constancia) verificando la firma digital del XML."""
import base64
import hashlib
import io
import zipfile
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from odoo.addons.l10n_pe_edi_stock.tests.test_stock_picking_delivery_guide import TestPEDeliveryGuideCommon
from odoo.tests import tagged

DS = {'ds': 'http://www.w3.org/2000/09/xmldsig#'}
CDR = (b'<?xml version="1.0" encoding="UTF-8"?><ApplicationResponse '
       b'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
       b'<cbc:DocumentDescription>QR_SUNAT</cbc:DocumentDescription></ApplicationResponse>')


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeSunat:
    def __init__(self, processing_first=True):
        self.sent, self.processing_first = [], processing_first

    def post(self, url, **kwargs):
        if 'oauth2/token' in url:
            return FakeResponse({'access_token': 'token'})
        archivo = kwargs['json']['archivo']
        content = base64.b64decode(archivo['arcGreZip'])
        assert archivo['hashZip'] == hashlib.sha256(content).hexdigest()
        zipped = zipfile.ZipFile(io.BytesIO(content))
        self.sent.append(zipped.read(zipped.namelist()[0]))
        return FakeResponse({'numTicket': 'T-1'})

    def get(self, url, **kwargs):
        if self.processing_first:
            self.processing_first = False
            return FakeResponse({'codRespuesta': '98'})
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as zipped:
            zipped.writestr('R-guia.xml', CDR)
        return FakeResponse({'codRespuesta': '0', 'arcCdr': base64.b64encode(buffer.getvalue()).decode()})


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestPEDeliveryGuideSunat(TestPEDeliveryGuideCommon):

    def _assert_valid_signature(self, xml):
        """Verifica como lo haría SUNAT: resumen del documento sin la firma y firma RSA del SignedInfo."""
        tree = etree.fromstring(xml)
        signature = tree.find('.//ds:Signature', DS)
        without = deepcopy(tree)
        node = without.find('.//ds:Signature', DS)
        node.getparent().remove(node)
        digest = base64.b64encode(hashlib.sha1(
            etree.tostring(without, method='c14n', exclusive=True, with_comments=False)).digest()).decode()
        self.assertEqual(signature.findtext('.//ds:DigestValue', namespaces=DS), digest)
        certificate = x509.load_der_x509_certificate(
            base64.b64decode(signature.findtext('.//ds:X509Certificate', namespaces=DS)))
        certificate.public_key().verify(
            base64.b64decode(signature.findtext('.//ds:SignatureValue', namespaces=DS)),
            etree.tostring(signature.find('ds:SignedInfo', DS), method='c14n', exclusive=True, with_comments=False),
            padding.PKCS1v15(), hashes.SHA1())

    def test_signed_guide_is_sent_and_accepted(self):
        self.picking.l10n_latam_document_number = 'T001-00000099'
        sunat = FakeSunat()
        with patch.object(requests, 'post', sunat.post), patch.object(requests, 'get', sunat.get):
            self.picking.action_send_delivery_guide()
            self.assertEqual(self.picking.l10n_pe_edi_ticket_number, 'T-1', self.picking.l10n_pe_edi_error)
            self.assertEqual(self.picking.l10n_pe_edi_status, 'to_send', 'En proceso no es aceptada')
            self.picking.action_send_delivery_guide()          # reintento: solo consulta el ticket

        self.assertEqual(self.picking.l10n_pe_edi_status, 'sent', self.picking.l10n_pe_edi_error)
        self.assertEqual(len(sunat.sent), 1, 'No se envía dos veces')
        self._assert_valid_signature(sunat.sent[0])
        tags = [etree.QName(child).localname for child in etree.fromstring(sunat.sent[0])]
        self.assertEqual(tags[0], 'UBLExtensions')
        self.assertLess(tags.index('Signature'), tags.index('DespatchSupplierParty'))
        stored = self.env['ir.attachment'].search([
            ('res_model', '=', 'stock.picking'), ('res_id', '=', self.picking.id), ('name', 'like', '-09-T001')])
        original = stored.filtered(lambda a: not a.name.startswith('cdr-'))
        self.assertEqual(len(original), 1)
        self.assertEqual(etree.tostring(etree.fromstring(original.raw.content)),
                         etree.tostring(etree.fromstring(sunat.sent[0])), 'Se guarda lo que se envió')

    def test_missing_license_blocks_sending(self):
        self.operator_luigys.l10n_pe_edi_operator_license = False
        errors = ' '.join(self.picking._l10n_pe_edi_generate_missing_data_error_list())
        self.assertIn('license', errors)

    def test_missing_certificate_blocks_sending(self):
        self.certificate.date_end = '2000-01-01'
        self.certificate.date_start = '1999-01-01'
        self.company_data['company'].l10n_pe_edi_certificate_id = False
        errors = ' '.join(self.picking._l10n_pe_edi_generate_missing_data_error_list())
        self.assertIn('certificate', errors)

    def test_validation_keeps_planned_departure_date(self):
        planned = date.today() + timedelta(days=3)
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.new_wh.out_type_id.id,
            'location_id': self.new_wh.lot_stock_id.id,
            'location_dest_id': self.customer_location.id,
            'partner_id': self.partner_a.id,
            'l10n_pe_edi_departure_start_date': planned,
        })
        self.env['stock.move'].create({
            'product_id': self.productA.id,
            'product_uom_qty': 1,
            'uom_id': self.productA.uom_id.id,
            'picking_id': picking.id,
            'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id,
        })
        self.env['stock.quant']._update_available_quantity(self.productA, picking.location_id, 1.0)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.quantity = 1
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.l10n_pe_edi_departure_start_date, planned)
