# -*- coding: utf-8 -*-
"""
Conector Centralizado Odoo 20 -> Sofia SUNAT Gateway Hub (ADR-013):
- Consulta RUC y DNI vía red interna Docker (SOFIA_GATEWAY_URL/api/v1/lookup/...).
- Sincronización diaria automática del Tipo de Cambio SUNAT (USD -> PEN) en res.currency.rate.
"""
import logging
import os

import requests
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


def _gateway_base_url():
    return (os.getenv("SOFIA_GATEWAY_URL") or "http://sunat-gateway-api:8010").rstrip("/")


def _gateway_headers():
    headers = {"Accept": "application/json"}
    internal_key = (os.getenv("INTERNAL_SERVICE_KEY") or "").strip()
    if internal_key:
        headers["X-Internal-Service-Key"] = internal_key
    return headers


class ResPartnerGatewayLookup(models.Model):
    _inherit = "res.partner"

    @api.model
    def sofia_gateway_lookup_ruc(self, ruc):
        """Consulta RUC en Sofia Gateway Hub (caché compartido PostgreSQL)."""
        clean = (ruc or "").strip()
        if len(clean) != 11 or not clean.isdigit():
            return {}
        try:
            r = requests.get(
                f"{_gateway_base_url()}/api/v1/lookup/ruc/{clean}",
                headers=_gateway_headers(),
                timeout=8,
            )
            if r.status_code == 200:
                return r.json()
        except Exception as exc:
            _logger.warning("SOFIA Gateway lookup RUC %s error: %s", clean, exc)
        return {}

    @api.model
    def sofia_gateway_lookup_dni(self, dni):
        """Consulta DNI en Sofia Gateway Hub (caché compartido PostgreSQL)."""
        clean = (dni or "").strip()
        if len(clean) != 8 or not clean.isdigit():
            return {}
        try:
            r = requests.get(
                f"{_gateway_base_url()}/api/v1/lookup/dni/{clean}",
                headers=_gateway_headers(),
                timeout=8,
            )
            if r.status_code == 200:
                return r.json()
        except Exception as exc:
            _logger.warning("SOFIA Gateway lookup DNI %s error: %s", clean, exc)
        return {}


class ResCurrencyRateGatewaySync(models.Model):
    _inherit = "res.currency.rate"

    @api.model
    def cron_sync_sunat_exchange_rate_from_gateway(self):
        """
        Cron diario Odoo 20: respaldo que obtiene el Tipo de Cambio SUNAT (USD -> PEN)
        desde Sofia Gateway Hub y lo registra en las compañías en PEN que aún no tengan tasa ese día.
        """
        try:
            r = requests.get(
                f"{_gateway_base_url()}/api/v1/lookup/exchange-rate",
                headers=_gateway_headers(),
                timeout=10,
            )
            if r.status_code != 200:
                _logger.warning("SOFIA Gateway TC devolvió HTTP %s", r.status_code)
                return False
            data = r.json()
        except Exception as exc:
            _logger.warning("SOFIA Gateway TC error de red: %s", exc)
            return False

        buy_rate = float(data.get("buy_rate") or 0.0)
        sell_rate = float(data.get("sell_rate") or 0.0)
        rate_date = fields.Date.to_date(data.get("date")) or fields.Date.context_today(self.with_context(tz="America/Lima"))
        if sell_rate <= 0:
            return False
        # El respaldo "open.er-api" del Gateway es una cotización de mercado, no la de SUNAT: no va a contabilidad
        if "fallback" in (data.get("source") or ""):
            _logger.warning("SOFIA Gateway TC sin dato SUNAT para %s (fuente %s): no se registra", rate_date, data.get("source"))
            return False

        usd = self.env["res.currency"].sudo().search([("name", "=", "USD")], limit=1)
        if not usd:
            return False

        # Las tasas solo se registran en compañías principales (las sucursales las heredan)
        companies = self.env["res.company"].sudo().search([("currency_id.name", "=", "PEN"), ("parent_id", "=", False)])
        created = 0
        for company in companies:
            # Nunca se pisa una tasa ya registrada (proveedor configurado en account_exchange_currency o manual)
            if self.sudo().search_count(
                [("currency_id", "=", usd.id), ("company_id", "=", company.id), ("name", "=", rate_date)], limit=1
            ):
                continue
            self.sudo().create(self._build_rate_vals(usd, rate_date, company, buy_rate, sell_rate))
            created += 1
        _logger.info("SOFIA Gateway TC SUNAT (%s): 1 USD = S/ %.4f registrado en %s compañías", rate_date, sell_rate, created)
        return True
