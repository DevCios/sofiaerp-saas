# -*- coding: utf-8 -*-
import hashlib
import hmac
import html
import json
import logging
import os
import secrets
import time
import requests
from psycopg2 import OperationalError

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

MP_PREFERENCE_API = "https://api.mercadopago.com/checkout/preferences"
MP_PAYMENT_API = "https://api.mercadopago.com/v1/payments/{payment_id}"


class MercadoWankaMercadoPagoCheckout(http.Controller):
    """
    Motor de Pagos Producción de Mercado Wanka (reutiliza MP_ACCESS_TOKEN de SOFIA ERP):
    - Checkout Pro (Tarjetas, Yape, Plin, PagoEfectivo).
    - Validación HMAC-SHA256 del webhook oficial de Mercado Pago (x-signature).
    - Idempotencia estricta por payment_id (evita doble confirmación/división).
    - Confirmación multi-vendedor + despacho automático al ERP del vendedor.
    """

    def _get_mp_access_token(self):
        token = os.getenv("MP_ACCESS_TOKEN") or ""
        if not token:
            param = request.env['ir.config_parameter'].sudo().search([('key', '=', 'sofia.mercadopago.access_token')], limit=1)
            token = param.value if param else ""
        return token.strip()

    def _get_mp_webhook_secret(self):
        secret = os.getenv("MP_WEBHOOK_SECRET") or ""
        if not secret:
            param = request.env['ir.config_parameter'].sudo().search([('key', '=', 'sofia.mercadopago.webhook_secret')], limit=1)
            secret = param.value if param else ""
        return secret.strip()

    def _get_base_url(self):
        param = request.env['ir.config_parameter'].sudo().search([('key', '=', 'web.base.url')], limit=1)
        return (param.value if param else 'https://mercadowanka.com').rstrip('/')

    # -------------------------------------------------------------------------
    # SOFIA PAY centralizado (VPS pay-01, ADR-018)
    # -------------------------------------------------------------------------
    def _sofia_pay_cfg(self):
        url = (os.getenv("MW_SOFIA_PAY_URL") or os.getenv("SOFIA_PAY_URL") or "").strip().rstrip("/")
        api_key = (os.getenv("MW_SOFIA_PAY_API_KEY") or "").strip()
        events_secret = (os.getenv("MW_SOFIA_PAY_EVENTS_SECRET") or "").strip()
        return {
            "url": url,
            "api_key": api_key,
            "events_secret": events_secret,
            "enabled": bool(url and api_key and len(events_secret) >= 32),
        }

    def _verify_sofia_pay_signature(self, secret, body, timestamp, signature, max_skew=300):
        if not secret or not timestamp or not signature:
            return False
        try:
            ts = int(timestamp)
        except (TypeError, ValueError):
            return False
        if abs(time.time() - ts) > max_skew:
            return False
        digest = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(f"sha256={digest}", (signature or "").strip())

    def _reset_cart_session(self, order_id):
        request.session['sale_last_order_id'] = order_id
        request.session.pop('sale_order_id', None)
        try:
            with request.env.cr.savepoint():
                website = self._get_current_website()
                if website and hasattr(website, 'sale_reset'):
                    website.sale_reset()
        except Exception as exc:
            _logger.warning("Mercado Wanka: sale_reset omitido: %s", exc)

    def _verify_mp_signature(self, data_id):
        """Verifica cabecera x-signature de Mercado Pago (HMAC-SHA256) fail-closed."""
        secret = self._get_mp_webhook_secret()
        if not secret:
            _logger.error("Mercado Wanka MP webhook: MP_WEBHOOK_SECRET no configurado (rechazado fail-closed).")
            return False
        x_sig = request.httprequest.headers.get("x-signature", "")
        x_req_id = request.httprequest.headers.get("x-request-id", "")
        parts = {}
        for piece in x_sig.split(","):
            if "=" in piece:
                k, v = piece.split("=", 1)
                parts[k.strip()] = v.strip()
        ts = parts.get("ts", "")
        v1 = parts.get("v1", "")
        if not ts or not v1:
            return False
        manifest = f"id:{data_id};request-id:{x_req_id};ts:{ts};"
        expected = hmac.new(secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1)

    def _get_current_website(self):
        website = getattr(request, 'website', None)
        if website:
            return website
        Website = request.env['website'].sudo()
        if hasattr(Website, 'get_current_website'):
            return Website.get_current_website()
        if hasattr(Website, '_get_current_website'):
            return Website._get_current_website()
        return Website.search([], limit=1)

    def _get_current_order(self):
        order = getattr(request, 'cart', None)
        if order and order.exists():
            return order
        website = self._get_current_website()
        if website and hasattr(website, 'sale_get_order'):
            order = website.sale_get_order()
            if order and order.exists():
                return order
        order_id = request.session.get('sale_order_id')
        if order_id:
            so = request.env['sale.order'].sudo().browse(order_id)
            if so.exists() and so.state in ('draft', 'sent'):
                return so
        return request.env['sale.order']

    @http.route('/shop/mercadopago/set_delivery', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def set_delivery_preference(self, delivery_mode='home_delivery', delivery_notes='', receipt_type='boleta', receipt_doc_number='', **kwargs):
        """Guarda la modalidad de entrega y comprobante SUNAT elegidos por el comprador antes de pagar en Mercado Pago."""
        order = self._get_current_order()
        if order and order.exists() and order.state in ('draft', 'sent'):
            valid_modes = ('store_pickup', 'home_delivery', 'agency_shipping')
            safe_mode = delivery_mode if delivery_mode in valid_modes else 'home_delivery'
            vals = {}
            if 'delivery_type' in order._fields:
                vals['delivery_type'] = safe_mode
            clean_receipt = 'factura' if receipt_type == 'factura' else 'boleta'
            clean_doc = ''.join(ch for ch in (receipt_doc_number or '') if ch.isdigit())[:11]
            note_parts = [f"Entrega: {safe_mode}"]
            if clean_doc:
                note_parts.append(f"Comprobante SUNAT: {clean_receipt.upper()} ({clean_doc})")
            else:
                note_parts.append(f"Comprobante SUNAT: {clean_receipt.upper()}")
            if delivery_notes and delivery_notes.strip():
                safe_notes = html.escape(delivery_notes.strip().replace('|', '-')[:300])
                note_parts.append(f"Ref: {safe_notes}")
            vals['note'] = " | ".join(note_parts)
            if vals:
                order.sudo().write(vals)
        return request.redirect('/shop/mercadopago/pay')

    @http.route('/shop/mercadopago/pay', type='http', auth='public', website=True, csrf=False)
    def start_mercadopago_payment(self, **kwargs):
        order = self._get_current_order()
        if not order or not order.order_line:
            return request.redirect('/shop/cart')

        base_url = self._get_base_url()

        # 1) Flujo centralizado SOFIA PAY (VPS pay-01, ADR-018): Odoo no usa token de Mercado Pago
        sp_cfg = self._sofia_pay_cfg()
        if sp_cfg["enabled"]:
            amount_total = round(float(order.amount_total or 0.0), 2)
            currency = (order.currency_id.name or "PEN").upper()
            ref = f"MW-{order.id}-{secrets.token_hex(4)}"
            sp_payload = {
                "consumer_order_ref": ref,
                "product_code": "MERCADO-WANKA",
                "organization_ref": f"mw-order-{order.id}",
                "concept": f"Mercado Wanka · Pedido {order.name}"[:120],
                "currency": currency,
                "amount": f"{amount_total:.2f}",
                "return_url": f"{base_url}/shop/sofia-pay/return?order_id={order.id}",
                "expires_in_minutes": 1440,
            }
            payer_email = (order.partner_id.email or "").strip().lower()
            if payer_email and "@" in payer_email and "mercado" not in payer_email.split("@", 1)[1]:
                sp_payload["payer_email"] = payer_email
            try:
                resp = requests.post(
                    f"{sp_cfg['url']}/v1/payment-orders",
                    json=sp_payload,
                    headers={
                        "Authorization": f"Bearer {sp_cfg['api_key']}",
                        "Idempotency-Key": f"mw-{ref}",
                        "Accept": "application/json",
                    },
                    timeout=15,
                )
                data = resp.json()
                checkout_url = data.get("checkout_url")
                po_id = data.get("id")
                if resp.status_code in (200, 201) and checkout_url and po_id:
                    order.sudo().write({'client_order_ref': f"SP-PENDING-{po_id}"})
                    request.session['mw_sofia_pay_po_id'] = po_id
                    return request.redirect(checkout_url, local=False)
                _logger.error("Mercado Wanka SOFIA PAY error (%s): %s", resp.status_code, resp.text[:400])
            except Exception as exc:
                _logger.error("Mercado Wanka SOFIA PAY exception: %s", exc)
            return request.redirect('/shop/cart?error=mp_unavailable')

        # 2) Flujo legacy directo Mercado Pago (solo mientras MW_SOFIA_PAY_* no esté configurado)
        access_token = self._get_mp_access_token()
        if not access_token:
            _logger.error("Mercado Wanka: ni SOFIA PAY ni MP_ACCESS_TOKEN están configurados.")
            return request.redirect('/shop/cart?error=mp_not_configured')
        mp_items = [
            {
                "id": str(line.product_id.id),
                "title": (line.name or line.product_id.name)[:120],
                "quantity": int(max(1, round(line.product_uom_qty))),
                "currency_id": order.currency_id.name or "PEN",
                "unit_price": round(float(line.price_total) / max(1.0, float(line.product_uom_qty)), 2),
            }
            for line in order.order_line
            if line.price_total > 0
        ]

        preference = {
            "items": mp_items,
            "external_reference": f"MW-{order.id}-{order.name}",
            "back_urls": {
                "success": f"{base_url}/shop/mercadopago/callback?order_id={order.id}",
                "pending": f"{base_url}/shop/mercadopago/callback?order_id={order.id}",
                "failure": f"{base_url}/shop/cart?mp_status=failure",
            },
            "auto_return": "approved",
            "notification_url": f"{base_url}/shop/mercadopago/webhook?source_news=webhooks",
            "statement_descriptor": "MERCADO WANKA",
        }
        payer_email = (order.partner_id.email or "").strip().lower()
        # No enviar correos vacíos ni dominios con "mercado*" (MP los bloquea como e-mail corporativo)
        if payer_email and "@" in payer_email and "mercado" not in payer_email.split("@", 1)[1]:
            preference["payer"] = {
                "name": order.partner_id.name or "Cliente",
                "email": payer_email,
            }

        try:
            resp = requests.post(
                MP_PREFERENCE_API,
                json=preference,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                timeout=15,
            )
            data = resp.json()
            init_point = data.get("init_point") or data.get("sandbox_init_point")
            if resp.status_code in (200, 201) and init_point:
                return request.redirect(init_point, local=False)
            _logger.error("Mercado Wanka MP preference error (%s): %s", resp.status_code, resp.text)
        except Exception as exc:
            _logger.error("Mercado Wanka MP exception: %s", exc)

        return request.redirect('/shop/cart?error=mp_unavailable')

    def _verify_and_confirm_order(self, order, payment_id):
        """Verifica el pago directamente en la API oficial de Mercado Pago con idempotencia estricta."""
        access_token = self._get_mp_access_token()
        pid = str(payment_id or "").strip()
        if not access_token or not pid or not pid.isdigit():
            return False

        ref_tag = f"MP-{pid}"
        # Idempotencia: si ya fue procesado este payment_id en cualquier orden, no duplicar
        already = request.env['sale.order'].sudo().search([('client_order_ref', '=', ref_tag)], limit=1)
        if already:
            _logger.info("Mercado Wanka: pago %s ya procesado previamente en orden %s (idempotente).", ref_tag, already.name)
            return already.id == order.id

        try:
            resp = requests.get(
                MP_PAYMENT_API.format(payment_id=pid),
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=12,
            )
            if resp.status_code != 200:
                return False
            pdata = resp.json()
            expected_ref = f"MW-{order.id}-{order.name}"
            expected_currency = (order.currency_id.name or "PEN").upper()
            paid_currency = (pdata.get("currency_id") or "PEN").upper()
            paid_amount = float(pdata.get("transaction_amount") or 0.0)
            expected_amount = float(order.amount_total or 0.0)
            if (
                pdata.get("status") == "approved"
                and (pdata.get("external_reference") or "") == expected_ref
                and paid_currency == expected_currency
                and paid_amount + 0.05 >= expected_amount
            ):
                if order.state in ('draft', 'sent'):
                    order_vals = {'client_order_ref': ref_tag}
                    try:
                        public_partner = request.env.ref('base.public_partner', raise_if_not_found=False)
                        is_public_partner = (
                            (public_partner and order.partner_id.id == public_partner.id)
                            or (order.partner_id.name or '').strip().lower() == 'public user'
                        )
                        if is_public_partner:
                            payer = pdata.get('payer') or {}
                            p_email = (payer.get('email') or '').strip().lower()
                            first = (payer.get('first_name') or '').strip()
                            last = (payer.get('last_name') or '').strip()
                            full_name = f"{first} {last}".strip() or (p_email.split('@')[0] if p_email else 'Cliente Mercado Wanka')
                            ident = (payer.get('identification') or {}).get('number') or ''
                            p_vat = ''.join(ch for ch in str(ident) if ch.isdigit())[:11]
                            Partner = request.env['res.partner'].sudo()
                            partner = Partner.search([('email', '=', p_email)], limit=1) if p_email else Partner.browse()
                            if not partner:
                                p_vals = {'name': full_name, 'email': p_email or False}
                                if p_vat:
                                    p_vals['vat'] = p_vat
                                note_txt = html.unescape(str(order.note or '')).replace('</p>', ' ').replace('<p>', ' ')
                                if 'Ref:' in note_txt:
                                    p_vals['street'] = note_txt.split('Ref:', 1)[1].strip()[:200]
                                partner = Partner.create(p_vals)
                            if partner:
                                order_vals['partner_id'] = partner.id
                                order_vals['partner_invoice_id'] = partner.id
                                order_vals['partner_shipping_id'] = partner.id
                    except Exception as p_exc:
                        _logger.warning("Mercado Wanka: no se pudo asociar partner desde MP payer: %s", p_exc)
                    order.sudo().write(order_vals)
                    order.sudo().action_confirm()
                    _logger.info("Mercado Wanka: orden %s confirmada con pago verificado %s (S/ %.2f)", order.name, ref_tag, paid_amount)
                return True
        except Exception as exc:
            _logger.error("Mercado Wanka: error verificando pago MP %s: %s", pid, exc)
        return False

    @http.route('/shop/mercadopago/callback', type='http', auth='public', website=True, csrf=False)
    def mercadopago_callback(self, order_id=None, payment_id=None, status=None, **kwargs):
        if order_id and str(order_id).isdigit() and payment_id:
            order = request.env['sale.order'].sudo().browse(int(order_id))
            if order.exists() and self._verify_and_confirm_order(order, payment_id):
                request.session['sale_last_order_id'] = order.id
                request.session.pop('sale_order_id', None)
                try:
                    website = self._get_current_website()
                    if website and hasattr(website, 'sale_reset'):
                        website.sale_reset()
                except Exception as exc:
                    _logger.warning("Mercado Wanka: sale_reset omitido en callback: %s", exc)
                return request.redirect('/shop/confirmation')
        return request.redirect('/shop/cart')

    @http.route('/shop/mercadopago/webhook', type='http', auth='public', methods=['POST'], csrf=False)
    def mercadopago_webhook(self, **kwargs):
        try:
            body = json.loads(request.httprequest.data.decode('utf-8') or '{}')
            payment_id = str((body.get('data') or {}).get('id') or kwargs.get('data.id') or '').strip()
            if not payment_id:
                return http.Response("OK", status=200)
            if not self._verify_mp_signature(payment_id):
                _logger.warning("Mercado Wanka MP webhook: firma HMAC inválida para payment_id=%s", payment_id)
                return http.Response("Invalid signature", status=403)

            access_token = self._get_mp_access_token()
            r = requests.get(
                MP_PAYMENT_API.format(payment_id=payment_id),
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=12,
            )
            if r.status_code == 200:
                pdata = r.json()
                ext_ref = pdata.get('external_reference') or ''
                if ext_ref.startswith('MW-') and pdata.get('status') == 'approved':
                    oid = int(ext_ref.split('-')[1])
                    order = request.env['sale.order'].sudo().browse(oid)
                    if order.exists():
                        self._verify_and_confirm_order(order, payment_id)
        except Exception as exc:
            _logger.warning("Mercado Wanka MP webhook warning: %s", exc)
        return http.Response("OK", status=200)

    # -------------------------------------------------------------------------
    # Confirmación, Retorno y Eventos Firmados desde SOFIA PAY (pay-01, ADR-018)
    # -------------------------------------------------------------------------
    def _confirm_order_from_sofia_pay(self, order, payment_order_id, provider_payment_id, paid_amount, paid_currency, payer_email=None):
        """Confirma de forma idempotente una orden tras verificación de SOFIA PAY."""
        # Bloqueo por fila para serializar el webhook concurrente (POST /events) y el retorno del navegador (GET /return)
        request.env.cr.execute("SELECT id FROM sale_order WHERE id = %s FOR UPDATE", (order.id,))
        order.invalidate_recordset(['state', 'client_order_ref'])
        if order.state not in ('draft', 'sent'):
            return True

        ref_tag = f"MP-{provider_payment_id}" if provider_payment_id else f"SP-{payment_order_id}"
        already = request.env['sale.order'].sudo().search([('client_order_ref', '=', ref_tag)], limit=1)
        if already:
            _logger.info("Mercado Wanka SOFIA PAY: pago %s ya procesado en orden %s (idempotente).", ref_tag, already.name)
            return already.id == order.id

        expected_currency = (order.currency_id.name or "PEN").upper()
        expected_amount = float(order.amount_total or 0.0)
        if (paid_currency or "PEN").upper() != expected_currency or float(paid_amount or 0.0) + 0.05 < expected_amount:
            _logger.error(
                "Mercado Wanka SOFIA PAY: anomalía importe/moneda en orden %s (recibido %.2f %s, esperado %.2f %s)",
                order.name, float(paid_amount or 0.0), paid_currency, expected_amount, expected_currency,
            )
            return False

        if order.state in ('draft', 'sent'):
            order_vals = {'client_order_ref': ref_tag}
            try:
                with request.env.cr.savepoint():
                    public_partner = request.env.ref('base.public_partner', raise_if_not_found=False)
                    is_public_partner = (
                        (public_partner and order.partner_id.id == public_partner.id)
                        or (order.partner_id.name or '').strip().lower() == 'public user'
                    )
                    if is_public_partner:
                        p_email = (payer_email or '').strip().lower()
                        full_name = (p_email.split('@')[0] if p_email else 'Cliente Mercado Wanka')
                        Partner = request.env['res.partner'].sudo()
                        partner = Partner.search([('email', '=', p_email)], limit=1) if p_email else Partner.browse()
                        if not partner:
                            p_vals = {'name': full_name, 'email': p_email or False}
                            note_txt = html.unescape(str(order.note or '')).replace('</p>', ' ').replace('<p>', ' ')
                            if 'Ref:' in note_txt:
                                p_vals['street'] = note_txt.split('Ref:', 1)[1].strip()[:200]
                            partner = Partner.create(p_vals)
                        if partner:
                            order_vals['partner_id'] = partner.id
                            order_vals['partner_invoice_id'] = partner.id
                            order_vals['partner_shipping_id'] = partner.id
            except OperationalError:
                raise
            except Exception as p_exc:
                _logger.warning("Mercado Wanka SOFIA PAY: no se pudo asociar partner: %s", p_exc)
            order.sudo().write(order_vals)
            order.sudo().action_confirm()
            _logger.info("Mercado Wanka SOFIA PAY: orden %s confirmada (%s, S/ %.2f)", order.name, ref_tag, float(paid_amount or 0.0))
        return True

    @http.route('/shop/sofia-pay/return', type='http', auth='public', website=True, csrf=False)
    def sofia_pay_return(self, order_id=None, attempt='0', **kwargs):
        """Retorno del comprador desde pay.sofiaerp.com/retorno. Nunca confirma por URL: consulta SOFIA PAY."""
        if not order_id or not str(order_id).isdigit():
            return request.redirect('/shop/cart')

        order = request.env['sale.order'].sudo().browse(int(order_id))
        if not order.exists():
            return request.redirect('/shop/cart')

        if order.state not in ('draft', 'sent'):
            self._reset_cart_session(order.id)
            return request.redirect('/shop/confirmation')

        sp_cfg = self._sofia_pay_cfg()
        ref_val = (order.client_order_ref or '').strip()
        po_id = ref_val.replace('SP-PENDING-', '', 1) if ref_val.startswith('SP-PENDING-') else (request.session.get('mw_sofia_pay_po_id') or '')

        if sp_cfg["enabled"] and po_id:
            try:
                resp = requests.get(
                    f"{sp_cfg['url']}/v1/payment-orders/{po_id}",
                    headers={"Authorization": f"Bearer {sp_cfg['api_key']}", "Accept": "application/json"},
                    timeout=12,
                )
                if resp.status_code == 200:
                    remote = resp.json()
                    status_val = remote.get("status")
                    if status_val == "approved":
                        approved_txs = [t for t in (remote.get("transactions") or []) if t.get("status") == "approved"]
                        pid = approved_txs[0].get("provider_payment_id") if approved_txs else None
                        with request.env.cr.savepoint():
                            ok = self._confirm_order_from_sofia_pay(
                                order,
                                payment_order_id=po_id,
                                provider_payment_id=pid,
                                paid_amount=remote.get("amount"),
                                paid_currency=remote.get("currency"),
                                payer_email=remote.get("payer_email"),
                            )
                        if ok:
                            self._reset_cart_session(order.id)
                            return request.redirect('/shop/confirmation')
                    elif status_val in ("cancelled", "expired"):
                        return request.redirect('/shop/cart?mp_status=failure')
                    elif status_val == "pending":
                        tries = int(attempt) if str(attempt).isdigit() else 0
                        if tries < 5:
                            next_url = f"/shop/sofia-pay/return?order_id={order.id}&attempt={tries + 1}"
                            page = (
                                "<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'/>"
                                f"<meta http-equiv='refresh' content='3;url={next_url}'/>"
                                "<title>Verificando tu pago — Mercado Wanka</title>"
                                "<style>body{font-family:system-ui,sans-serif;display:flex;align-items:center;"
                                "justify-content:center;min-height:100vh;margin:0;background:#f8fafc;color:#0f172a;}"
                                ".box{background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:32px;max-width:440px;text-align:center;}"
                                "a{color:#2563eb;text-decoration:none;font-weight:600;}</style></head><body>"
                                "<div class='box'><h2>Verificando tu pago…</h2>"
                                "<p>Mercado Pago está confirmando tu operación. Esta página se actualiza sola en 3 segundos; no vuelvas a pagar.</p>"
                                f"<p><a href='{next_url}'>Actualizar ahora</a></p></div></body></html>"
                            )
                            return request.make_response(page, headers=[('Content-Type', 'text/html; charset=utf-8')])
            except OperationalError:
                raise
            except Exception as exc:
                _logger.warning("Mercado Wanka SOFIA PAY return error (%s): %s", po_id, exc)
                order.invalidate_recordset(['state'])
                if order.state not in ('draft', 'sent'):
                    self._reset_cart_session(order.id)
                    return request.redirect('/shop/confirmation')
        return request.redirect('/shop/cart')

    @http.route('/shop/sofia-pay/events', type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def sofia_pay_events(self, **kwargs):
        """Receptor de eventos firmados desde SOFIA PAY (pay-01, ADR-018)."""
        sp_cfg = self._sofia_pay_cfg()
        if not sp_cfg["enabled"]:
            return http.Response(status=503)

        body = request.httprequest.get_data(cache=False)
        headers = request.httprequest.headers
        if len(body) > 64 * 1024 or not self._verify_sofia_pay_signature(
            sp_cfg["events_secret"],
            body,
            headers.get("X-Sofia-Timestamp"),
            headers.get("X-Sofia-Signature"),
        ):
            _logger.warning("Mercado Wanka SOFIA PAY: evento con firma inválida o vencida rechazado")
            return http.Response(status=401)

        try:
            event = json.loads(body)
        except ValueError:
            return http.Response(status=400)

        event_id = event.get("event_id") or headers.get("X-Sofia-Event-Id")
        if not event_id or event.get("source") != "sofia-pay":
            return http.Response(status=400)

        if event.get("type") == "payment.approved":
            data = event.get("data") or {}
            ref = (data.get("consumer_order_ref") or "").strip()
            parts = ref.split("-")
            if ref.startswith("MW-") and len(parts) >= 2 and parts[1].isdigit():
                order = request.env['sale.order'].sudo().browse(int(parts[1]))
                if order.exists():
                    po_id = (data.get("payment_order_id") or "").strip()
                    ref_cur = (order.client_order_ref or "").strip()
                    if ref_cur.startswith("SP-PENDING-") and po_id and po_id != ref_cur[len("SP-PENDING-"):]:
                        _logger.warning(
                            "Mercado Wanka SOFIA PAY: payment_order_id %s distinto al actual %s en orden %s",
                            po_id, ref_cur, order.name,
                        )
                        return http.Response(status=204)
                    self._confirm_order_from_sofia_pay(
                        order,
                        payment_order_id=po_id or event_id,
                        provider_payment_id=data.get("provider_payment_id"),
                        paid_amount=data.get("amount"),
                        paid_currency=data.get("currency"),
                        payer_email=data.get("payer_email"),
                    )
        return http.Response(status=204)

    @http.route('/shop/mw/cart/qty', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def mw_cart_update_qty(self, line_id=None, product_id=None, set_qty=0, **kw):
        """Actualización ágil de cantidad / eliminación (JSON AJAX sin recarga o fallback redirect)."""
        is_ajax = request.httprequest.headers.get('X-MW-Ajax') == '1'
        order = self._get_current_order()
        payload = {"ok": False, "empty": True, "cart_qty": 0, "amount_total": 0.0, "lines": []}
        if order and order.exists() and order.state in ('draft', 'sent'):
            try:
                lid = int(line_id or 0)
                qty = max(0, min(999, int(float(set_qty or 0))))
                order_sudo = order.sudo()
                line = order_sudo.order_line.filtered(lambda l: l.id == lid)[:1]
                if line:
                    updated = False
                    if qty > 0:
                        try:
                            with request.env.cr.savepoint():
                                if hasattr(order_sudo, '_cart_update_line_quantity'):
                                    order_sudo._cart_update_line_quantity(line_id=lid, quantity=qty)
                                    updated = True
                                elif hasattr(order_sudo, '_cart_update'):
                                    order_sudo._cart_update(product_id=line.product_id.id, line_id=lid, set_qty=qty)
                                    updated = True
                        except Exception as inner_exc:
                            _logger.warning("Mercado Wanka cart qty helper fallback: %s", inner_exc)
                    if not updated:
                        with request.env.cr.savepoint():
                            if qty <= 0:
                                line.unlink()
                            else:
                                line.write({'product_uom_qty': qty})
                order_sudo.invalidate_recordset(['order_line', 'amount_total'])
                cart_lines = order_sudo.website_order_line if hasattr(order_sudo, 'website_order_line') else order_sudo.order_line
                pos_lines = cart_lines.filtered(lambda l: (l.price_total or 0.0) >= 0)
                cart_qty = int(sum(pos_lines.mapped('product_uom_qty')))
                request.session['website_sale_cart_quantity'] = cart_qty
                payload = {
                    "ok": True,
                    "empty": not bool(cart_lines),
                    "cart_qty": cart_qty,
                    "amount_total": round(float(order_sudo.amount_total or 0.0), 2),
                    "lines": [
                        {
                            "id": l.id,
                            "qty": int(l.product_uom_qty or 0),
                            "price_total": round(float(l.price_total or 0.0), 2),
                        }
                        for l in cart_lines
                    ],
                }
            except Exception as exc:
                _logger.warning("Mercado Wanka cart qty update error: %s", exc)
        if is_ajax:
            return http.Response(json.dumps(payload), content_type='application/json')
        return request.redirect('/shop/cart')

    @http.route('/shop/mw/cart/add', type='http', auth='public', website=True, methods=['POST'], csrf=True)
    def mw_cart_add_product(self, product_id=None, add_qty=1, **kw):
        """Agrega un producto al carrito (Odoo 20 compatible, evita 415 en /shop/cart/update) y redirige a /shop/cart."""
        try:
            pid = int(product_id or 0)
            qty = max(1, min(999, int(float(add_qty or 1))))
            if pid:
                website = self._get_current_website()
                order = self._get_current_order()
                if not order or not order.exists():
                    if website and hasattr(website, '_create_cart'):
                        order = website._create_cart()
                    elif website and hasattr(website, 'sale_get_order'):
                        order = website.sale_get_order(force_create=True)
                if order and order.exists():
                    order_sudo = order.sudo()
                    added = False
                    try:
                        with request.env.cr.savepoint():
                            if hasattr(order_sudo, '_cart_add'):
                                order_sudo._cart_add(product_id=pid, quantity=qty)
                                added = True
                            elif hasattr(order_sudo, '_cart_update'):
                                order_sudo._cart_update(product_id=pid, add_qty=qty)
                                added = True
                    except Exception as inner_exc:
                        _logger.warning("Mercado Wanka cart add helper fallback: %s", inner_exc)
                    if not added:
                        with request.env.cr.savepoint():
                            existing = order_sudo.order_line.filtered(lambda l: l.product_id.id == pid)[:1]
                            if existing:
                                existing.write({'product_uom_qty': existing.product_uom_qty + qty})
                            else:
                                request.env['sale.order.line'].sudo().create({
                                    'order_id': order_sudo.id,
                                    'product_id': pid,
                                    'product_uom_qty': qty,
                                })
                    order_sudo.invalidate_recordset(['order_line', 'amount_total'])
                    cart_lines = order_sudo.website_order_line if hasattr(order_sudo, 'website_order_line') else order_sudo.order_line
                    pos_lines = cart_lines.filtered(lambda l: (l.price_total or 0.0) >= 0)
                    request.session['website_sale_cart_quantity'] = int(sum(pos_lines.mapped('product_uom_qty')))
        except Exception as exc:
            _logger.warning("Mercado Wanka cart add error: %s", exc)
        return request.redirect('/shop/cart')


