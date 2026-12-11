# -*- coding: utf-8 -*-
"""El cliente del Gateway debe cargarse y la tarea de tipo de cambio no debe pisar tasas ya registradas."""
from unittest.mock import patch

import requests

from odoo.tests import TransactionCase, tagged


class FakeResponse:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


@tagged('post_install', '-at_install')
class TestGatewayHub(TransactionCase):

    def setUp(self):
        super().setUp()
        pen = self.env.ref('base.PEN')
        pen.active = True
        self.usd = self.env.ref('base.USD')
        self.usd.active = True
        self.company = self.env['res.company'].create({'name': 'Empresa PEN', 'currency_id': pen.id})

    def _run_cron(self, **data):
        payload = {'date': '2030-01-15', 'buy_rate': 3.70, 'sell_rate': 3.75, 'source': 'sunat/decolecta', **data}
        with patch.object(requests, 'get', lambda *args, **kwargs: FakeResponse(payload)):
            self.env['res.currency.rate'].cron_sync_sunat_exchange_rate_from_gateway()
        return self.env['res.currency.rate'].search(
            [('company_id', '=', self.company.id), ('currency_id', '=', self.usd.id)])

    def test_cron_creates_buy_and_sell_rate(self):
        rate = self._run_cron()
        self.assertEqual(len(rate), 1)
        self.assertAlmostEqual(rate.inverse_company_rate, 3.75, places=4)
        self.assertAlmostEqual(rate.inverse_company_rate_buy, 3.70, places=4)

    def test_cron_keeps_existing_rate(self):
        self._run_cron()
        rate = self._run_cron(sell_rate=4.0)
        self.assertEqual(len(rate), 1)
        self.assertAlmostEqual(rate.inverse_company_rate, 3.75, places=4)

    def test_cron_ignores_market_fallback(self):
        self.assertFalse(self._run_cron(source='open.er-api-fallback'))

    def test_ruc_lookup(self):
        data = {'ruc': '20100105862'}
        with patch.object(requests, 'get', lambda *args, **kwargs: FakeResponse(data)):
            self.assertEqual(self.env['res.partner'].sofia_gateway_lookup_ruc('20100105862'), data)
