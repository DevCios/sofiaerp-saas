# -*- coding: utf-8 -*-
import base64
import datetime
import hashlib
import hmac
import logging
import re
import threading
import time
import urllib.parse

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def _m2o_id(value):
    """Id de un many2one leído con search_read (tupla, dict o entero según la versión de Odoo)."""
    if isinstance(value, (list, tuple)):
        return value[0] if value else False
    if isinstance(value, dict):
        return value.get('id')
    return value or False

# PIN de supervisor: 5 intentos fallidos por usuario bloquean 5 minutos (por worker)
PIN_MAX_FAILURES = 5
PIN_WINDOW_SECONDS = 300
_PIN_FAILURES = {}
_PIN_LOCK = threading.Lock()
# Validez del token de cajero activo (cambio de cajero con PIN)
CASHIER_TOKEN_TTL = 12 * 3600

# Métodos de pago digitales que no admiten vuelto: siempre se cobra el monto exacto
EXACT_PAYMENT_CODES = ('yape', 'plin')

# Módulos de Odoo cuyos productos (xmlid) son técnicos: anticipos "Down Payment (POS)",
# "Default Product (POS)", propinas, donaciones, tarjetas de regalo/recompensas, etc.
TECHNICAL_PRODUCT_MODULES = (
    'point_of_sale', 'pos_sale', 'pos_restaurant', 'pos_loyalty', 'pos_discount',
    'sale', 'sale_loyalty', 'loyalty', 'website_sale', 'website_payment', 'payment',
    'website_sale_loyalty', 'delivery', 'event_sale', 'website_event_sale',
)


class PosExpressSession(models.Model):
    _name = 'pos.express.session'
    _description = 'Turno de Caja POS Express'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(string='Turno / Sesión', required=True, copy=False, readonly=True, default='/')
    config_id = fields.Many2one('pos.express.config', string='Caja', required=True, readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Empresa',
        related='config_id.company_id',
        store=True,
        readonly=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Cajero',
        required=True,
        readonly=True,
        default=lambda self: self.env.uid,
    )
    state = fields.Selection(
        [('opened', 'Abierto'), ('closed', 'Cerrado')],
        string='Estado',
        required=True,
        default='opened',
        readonly=True,
    )
    start_at = fields.Datetime(string='Apertura', default=fields.Datetime.now, readonly=True)
    stop_at = fields.Datetime(string='Cierre', readonly=True, copy=False)

    opening_balance = fields.Float(string='Fondo Inicial (Efectivo)', default=0.0)
    cash_real_expected = fields.Float(string='Efectivo Esperado', compute='_compute_cash_totals', store=True)
    cash_real_transaction = fields.Float(string='Ventas Efectivo', compute='_compute_cash_totals', store=True)
    cash_real_bank = fields.Float(string='Ventas Bancos / Yape / Tarjeta', compute='_compute_cash_totals', store=True)
    cash_real_other = fields.Float(string='Ventas Otros', compute='_compute_cash_totals', store=True)
    net_cash_moves = fields.Float(string='Mov. Caja Neto', compute='_compute_cash_totals', store=True)
    cash_register_balance_end_real = fields.Float(string='Efectivo Contado', copy=False)
    cash_register_difference = fields.Float(string='Diferencia', compute='_compute_cash_difference', store=True)
    closing_notes = fields.Text(string='Notas de Cierre')
    opening_confirmed = fields.Boolean(
        string='Apertura Confirmada',
        default=False,
        copy=False,
        help='El cajero registró el fondo inicial al abrir el turno desde el POS.',
    )

    move_ids = fields.One2many('account.move', 'pos_express_session_id', string='Comprobantes')
    payment_ids = fields.One2many('account.payment', 'pos_express_session_id', string='Pagos')
    cash_move_ids = fields.One2many('pos.express.cash.move', 'session_id', string='Entradas / Salidas')
    picking_ids = fields.One2many('stock.picking', 'pos_express_session_id', string='Salidas de Stock')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('pos.express.session') or '/'
        return super().create(vals_list)

    @api.depends(
        'opening_balance',
        'payment_ids.amount',
        'payment_ids.payment_type',
        'payment_ids.state',
        'payment_ids.journal_id.type',
        'cash_move_ids.amount',
        'cash_move_ids.move_type',
    )
    def _compute_cash_totals(self):
        for session in self:
            t_cash = t_bank = t_other = 0.0
            # Pagos anulados (baja de factura) o en borrador no cuentan en el arqueo
            for p in session.payment_ids.filtered(lambda x: x.state not in ('draft', 'cancel')):
                # Devoluciones (NC cobradas) salen de la caja: restan
                amt = -p.amount if p.payment_type == 'outbound' else p.amount
                if p.journal_id.type == 'cash':
                    t_cash += amt
                elif p.journal_id.type == 'bank':
                    t_bank += amt
                else:
                    t_other += amt
            net = sum(m.amount if m.move_type == 'in' else -m.amount for m in session.cash_move_ids)
            session.cash_real_transaction = t_cash
            session.cash_real_bank = t_bank
            session.cash_real_other = t_other
            session.net_cash_moves = net
            session.cash_real_expected = session.opening_balance + t_cash + net

    @api.depends('cash_real_expected', 'cash_register_balance_end_real')
    def _compute_cash_difference(self):
        for session in self:
            session.cash_register_difference = session.cash_register_balance_end_real - session.cash_real_expected

    def action_pos_express_close(self):
        self.write({'state': 'closed', 'stop_at': fields.Datetime.now()})

    def action_open_terminal(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/pos_express?pos_session_id={self.id}',
            'target': 'self',
        }

    # -------------------------------------------------------------------------
    # Control de acceso de la API (todas las rutas usan sudo para escribir)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_is_manager(self, operator=None):
        user = operator or self.env.user
        return user.has_group('sofia_pos_express.group_pos_express_manager')

    @api.model
    def _pos_user_can_use_config(self, config):
        """La caja debe ser de la empresa activa y, si tiene cajero asignado, de este usuario."""
        if not config or config.company_id != self.env.company:
            return False
        if config.user_id and config.user_id != self.env.user and not self._pos_is_manager():
            return False
        return True

    @api.model
    def _pos_get_session(self, session_id, require_open=True):
        """Devuelve (session, None) o (None, mensaje). Valida empresa, cajero y estado del turno."""
        try:
            sid = int(session_id)
        except (TypeError, ValueError):
            return None, 'Turno inválido.'
        session = self.sudo().browse(sid)
        if not session.exists() or not self._pos_user_can_use_config(session.config_id):
            return None, 'Turno no encontrado.'
        if require_open and session.state != 'opened':
            return None, 'El turno de caja se encuentra cerrado.'
        return session, None

    @api.model
    def _pos_get_move(self, move_id):
        """Solo comprobantes emitidos desde POS Express en un turno accesible por el usuario."""
        try:
            mid = int(move_id)
        except (TypeError, ValueError):
            return None
        move = self.env['account.move'].sudo().browse(mid)
        if not move.exists() or move.company_id != self.env.company or not move.pos_express_session_id:
            return None
        session, _err = self._pos_get_session(move.pos_express_session_id.id, require_open=False)
        return move if session else None

    # -------------------------------------------------------------------------
    # Helpers internos (Odoo 20 + SUNAT + NRUS)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_payment_code(self, journal):
        """Clasifica el diario de pago para el terminal: cash, yape, plin, card o bank."""
        nl = (journal.name or '').lower()
        if 'efectivo' in nl or journal.type == 'cash':
            return 'cash'
        if 'yape' in nl:
            return 'yape'
        if 'plin' in nl:
            return 'plin'
        if any(k in nl for k in ('tarjeta', 'pos', 'visa', 'master', 'izipay', 'niubiz')):
            return 'card'
        return 'bank'

    @api.model
    def _pos_technical_product_ids(self):
        """Productos técnicos creados por módulos de Odoo (anticipo, propina, producto POS por
        defecto, donación, recompensas...) que nunca deben venderse desde POS Express."""
        modules = TECHNICAL_PRODUCT_MODULES
        data = self.env['ir.model.data'].sudo().search_read(
            [('model', 'in', ('product.product', 'product.template')), ('module', 'in', modules)],
            fields=['model', 'res_id'],
        )
        product_ids = {d['res_id'] for d in data if d['model'] == 'product.product'}
        tmpl_ids = [d['res_id'] for d in data if d['model'] == 'product.template']
        if tmpl_ids:
            product_ids |= set(self.env['product.product'].sudo().with_context(active_test=False).search(
                [('product_tmpl_id', 'in', tmpl_ids)]).ids)
        return list(product_ids)

    @api.model
    def _get_stock_location(self, company, config=False):
        if config and config.stock_location_id:
            return config.stock_location_id
        if config and config.picking_type_id and config.picking_type_id.default_location_src_id:
            return config.picking_type_id.default_location_src_id
        wh = self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], limit=1)
        if wh and wh.lot_stock_id:
            return wh.lot_stock_id
        return self.env['stock.location'].sudo().search([
            ('usage', '=', 'internal'),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=1)

    # -------------------------------------------------------------------------
    # Identidad del cliente (Odoo 20: RUC en `vat`, DNI en additional_identifiers['PE_DNI'];
    # el campo l10n_latam_identification_type_id ya no existe)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_partner_doc(self, partner):
        """Devuelve (tipo_doc_sunat, número): '6' RUC, '1' DNI, '0' sin documento."""
        if not partner:
            return '0', ''
        vat = (partner.vat or '').strip()
        if len(vat) == 11 and vat.isdigit():
            return '6', vat
        ids = getattr(partner, 'additional_identifiers', None) or {}
        dni = str(ids.get('PE_DNI') or '').strip() if isinstance(ids, dict) else ''
        if dni:
            return '1', dni
        if vat:
            return ('1' if len(vat) == 8 and vat.isdigit() else '0'), vat
        return '0', ''

    @api.model
    def _pos_identity_vals(self, number):
        """Valores de create() para guardar un RUC/DNI según la versión de Odoo."""
        Partner = self.env['res.partner']
        vals = {}
        if len(number) == 11 or 'additional_identifiers' not in Partner._fields:
            vals['vat'] = number
        else:
            vals['additional_identifiers'] = {'PE_DNI': number}
        if 'l10n_latam_identification_type_id' in Partner._fields and 'l10n_latam.identification.type' in self.env:
            code = '6' if len(number) == 11 else '1'
            id_type = self.env['l10n_latam.identification.type'].sudo().search([('l10n_pe_vat_code', '=', code)], limit=1)
            if id_type:
                vals['l10n_latam_identification_type_id'] = id_type.id
        return vals

    @api.model
    def _pos_find_partner_by_doc(self, number, company):
        """Busca un cliente por RUC/DNI en `vat` y, para DNI, en additional_identifiers (Odoo 20)."""
        Partner = self.env['res.partner'].sudo()
        company_dom = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
        partner = Partner.search([('vat', '=', number)] + company_dom, limit=1)
        if partner or len(number) == 11 or 'additional_identifiers' not in Partner._fields:
            return partner
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute(
                    """SELECT id FROM res_partner
                        WHERE additional_identifiers->>'PE_DNI' = %s AND active
                          AND (company_id IS NULL OR company_id = %s)
                        ORDER BY id LIMIT 1""",
                    (number, company.id),
                )
                row = self.env.cr.fetchone()
        except Exception as exc:
            _logger.warning("POS Express: búsqueda de DNI en additional_identifiers no disponible: %s", exc)
            row = None
        return Partner.browse(row[0]) if row else Partner

    @api.model
    def _get_or_create_default_partner(self, company):
        Partner = self.env['res.partner'].sudo()
        partner = self._pos_find_partner_by_doc('00000000', company)
        if not partner:
            partner = Partner.search([
                ('name', 'ilike', 'Consumidor Final'),
                '|', ('company_id', '=', False), ('company_id', '=', company.id),
            ], limit=1)
        if not partner:
            partner = Partner.with_company(company).create(dict(
                self._pos_identity_vals('00000000'),
                name='Consumidor Final',
                company_id=company.id,
            ))
        return partner

    # -------------------------------------------------------------------------
    # Diarios de venta: Boleta (03), Factura (01) y Ticket interno (00, sin SUNAT)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_sale_journals(self, config):
        company = config.company_id
        journals = config.journal_ids.filtered(lambda x: x.company_id == company and x.active and x.type == 'sale')
        if not journals:
            journals = self.env['account.journal'].sudo().search([
                ('company_id', '=', company.id), ('type', '=', 'sale'), ('active', '=', True)
            ])
        return journals

    @api.model
    def _pos_journal_doc_codes(self, journal):
        """Tipos de documento que emite un diario de ventas: ['03'], ['01'], ['03', '01'] o ['00'] (interno)."""
        if 'l10n_latam_use_documents' in journal._fields and not journal.l10n_latam_use_documents:
            return ['00']
        codes = []
        if 'sequence_latam_ids' in journal._fields:
            seq_codes = set(journal.sequence_latam_ids.mapped('l10n_latam_document_type_id.code'))
            codes = [c for c in ('03', '01') if c in seq_codes]
        if not codes:
            # Sin series configuradas: deducir por nombre/código del diario
            nl, jcode = (journal.name or '').lower(), (journal.code or '').upper()
            is_fac = ('factura' in nl or jcode.startswith('F')) and not ('boleta' in nl or jcode.startswith('B'))
            codes = ['01' if is_fac else '03']
        return codes

    @api.model
    def _pos_is_internal(self, move):
        """Ticket interno: comprobante de un diario sin documentos LATAM (no es CPE, nunca va a SUNAT)."""
        journal = move.journal_id
        return bool('l10n_latam_use_documents' in journal._fields and not journal.l10n_latam_use_documents)

    @api.model
    def _build_gateway_consult_url(self, move):
        """Genera enlace directo al Portal Público de Consulta de Sofia Gateway (/consulta)."""
        company = move.company_id
        ruc = (company.vat or '').strip()
        doc_type = move.l10n_latam_document_type_id.code if move.l10n_latam_document_type_id else '03'
        serie, num = '', ''
        raw_name = (move.name or '').replace(' ', '')
        parts = raw_name.split('-')
        if len(parts) >= 2:
            serie = parts[-2][-4:].upper()
            num = parts[-1].lstrip('0') or '1'
        issue_date = move.invoice_date.strftime('%Y-%m-%d') if move.invoice_date else fields.Date.today().strftime('%Y-%m-%d')
        params = urllib.parse.urlencode({
            'ruc': ruc,
            'tipo': doc_type,
            'serie': serie,
            'num': num,
            'fecha': issue_date,
            'total': f'{move.amount_total:.2f}',
        })
        return f'https://apisunat.pro/consulta?{params}'

    @api.model
    def _build_sunat_qr_payload(self, move):
        """Contenido del QR según formato SUNAT para representación impresa de CPE:
        RUC|TIPO|SERIE|NUMERO|MTO IGV|MTO TOTAL|FECHA|TIPO DOC ADQ|NRO DOC ADQ|
        """
        company = move.company_id
        doc_type = move.l10n_latam_document_type_id.code if move.l10n_latam_document_type_id else '03'
        parts = (move.name or '').replace(' ', '').split('-')
        serie = parts[-2][-4:].upper() if len(parts) >= 2 else ''
        numero = parts[-1] if len(parts) >= 2 else ''
        issue_date = (move.invoice_date or fields.Date.context_today(self)).strftime('%Y-%m-%d')
        cust_type, cust_number = self._pos_partner_doc(move.partner_id)
        return '|'.join([
            (company.vat or '').strip(),
            doc_type,
            serie,
            numero,
            f'{move.amount_tax:.2f}',
            f'{move.amount_total:.2f}',
            issue_date,
            str(cust_type),
            cust_number,
        ]) + '|'

    @api.model
    def _build_qr_image(self, payload):
        """PNG del QR como data URI, generado en el servidor (sin enviar datos a terceros)."""
        png = None
        try:
            png = self.env['ir.actions.report'].barcode('QR', payload, width=180, height=180)
        except Exception:
            try:
                import io
                import qrcode
                buf = io.BytesIO()
                qrcode.make(payload, box_size=4, border=1).save(buf, format='PNG')
                png = buf.getvalue()
            except Exception as exc:
                _logger.warning("POS Express: no se pudo generar QR: %s", exc)
        return 'data:image/png;base64,' + base64.b64encode(png).decode('ascii') if png else ''

    # -------------------------------------------------------------------------
    # API: get_pos_data (carga ultracompacta para el terminal /pos_express)
    # -------------------------------------------------------------------------
    @api.model
    def get_pos_data(self, session_id):
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}

        config = session.config_id
        company = config.company_id
        is_nrus = getattr(company, 'l10n_pe_tax_regime', 'general') == 'nrus'
        provider = getattr(company, 'l10n_pe_edi_provider', 'sunat') or 'sunat'
        test_env = bool(getattr(company, 'l10n_pe_edi_test_env', True))

        # Métodos de pago (garantiza que Yape y Plin estén disponibles en esta empresa)
        self.env['pos.express.config'].sudo().ensure_peru_digital_wallets(company)
        methods = []
        # Solo diarios de cobro (Efectivo/Banco); un diario de ventas mal configurado no se ofrece
        for j in config.payment_journal_ids.filtered(
                lambda x: x.company_id == company and x.active and x.type in ('cash', 'bank')):
            methods.append({'id': j.id, 'name': j.name, 'type': j.type, 'code': self._pos_payment_code(j)})
        prio = {'cash': 0, 'yape': 1, 'plin': 2, 'card': 3, 'bank': 4}
        methods.sort(key=lambda m: prio.get(m['code'], 9))
        if config.allow_credit_sale and config.credit_payment_term_id:
            # Venta al crédito: sin diario de cobro, la factura queda en cuentas por cobrar
            methods.append({'id': 'credit', 'name': 'Crédito', 'type': 'credit', 'code': 'credit',
                            'term': config.credit_payment_term_id.name})

        # Diarios de venta SUNAT (en NRUS excluye Facturas 01)
        sales = []
        for j in self._pos_sale_journals(config):
            # Un diario puede emitir Boleta y Factura (series B001 y F001); el ticket interno no usa documentos
            for code_type in self._pos_journal_doc_codes(j):
                if is_nrus and code_type == '01':
                    continue
                if any(s['code_type'] == code_type for s in sales):
                    continue
                sales.append({'id': j.id, 'name': j.name, 'code': j.code, 'code_type': code_type})
        sales.sort(key=lambda x: {'03': 0, '01': 1}.get(x['code_type'], 2))

        # Catálogo de productos (hasta 1500 para respuesta < 50ms), sin productos técnicos
        stock_loc = self._get_stock_location(company, config=config)
        prod_env = self.env['product.product'].sudo().with_company(company)
        if stock_loc:
            prod_env = prod_env.with_context(location=stock_loc.id)

        domain = [('sale_ok', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)]
        technical_ids = self._pos_technical_product_ids()
        if technical_ids:
            domain.append(('id', 'not in', technical_ids))
        prod_fields = ['id', 'name', 'list_price', 'qty_available', 'default_code', 'barcode', 'categ_id', 'type', 'taxes_id', 'uom_id', 'product_tmpl_id']
        has_storable = 'is_storable' in prod_env._fields
        if has_storable:
            prod_fields.append('is_storable')
        products = prod_env.search_read(domain, fields=prod_fields, limit=1500, order='name asc')
        tax_ids = {tid for p in products for tid in (p.get('taxes_id') or [])}
        uoms = {u.id: u for u in self.env['uom.uom'].sudo().browse(list({_m2o_id(p.get('uom_id')) for p in products if p.get('uom_id')})).exists()}
        tmpl_with_image = set()
        if config.show_product_images and products:
            tmpl_with_image = {a['res_id'] for a in self.env['ir.attachment'].sudo().search_read([
                ('res_model', '=', 'product.template'), ('res_field', '=', 'image_128'),
                ('res_id', 'in', list({_m2o_id(p.get('product_tmpl_id')) for p in products if p.get('product_tmpl_id')})),
            ], ['res_id'])}
        taxes_by_id = {t.id: t for t in self.env['account.tax'].sudo().browse(list(tax_ids)).exists()}
        for p in products:
            # ICBPER y otros impuestos fijos por unidad se suman al precio; marca de exonerado/inafecto
            ptaxes = [taxes_by_id[t] for t in (p.pop('taxes_id', None) or []) if t in taxes_by_id
                      and taxes_by_id[t].company_id == company]
            codes = {self._pos_tax_code(t) for t in ptaxes}
            p['fixed_tax'] = round(sum(t.amount for t in ptaxes if t.amount_type == 'fixed'), 2)
            p['tax_note'] = '' if is_nrus else ('Exonerado' if 'EXO' in codes else ('Inafecto' if 'INA' in codes else ''))
            uom = uoms.get(_m2o_id(p.get('uom_id')))
            p['uom_name'] = uom.name if uom else ''
            p['is_weighted'] = bool(uom and self._pos_is_weight_uom(uom))
            tmpl = p.pop('product_tmpl_id', None)
            p['has_image'] = bool(tmpl and _m2o_id(tmpl) in tmpl_with_image)
            p.pop('uom_id', None)
            # Solo los productos almacenables controlan stock (servicios/consumibles nunca están "Sin stock")
            p['track_stock'] = bool(p.get('is_storable')) if has_storable else p.get('type') == 'product'
            # Normaliza la categoría a [id, nombre] (según versión: tupla, dict o id); en Odoo 20 es opcional
            categ = p.get('categ_id')
            if isinstance(categ, dict):
                p['categ_id'] = [categ.get('id'), categ.get('display_name') or categ.get('name') or '']
            elif isinstance(categ, int):
                p['categ_id'] = [categ, '']
            elif not categ:
                p['categ_id'] = False

        # Solo categorías que tienen productos vendibles en este POS
        categ_ids = sorted({p['categ_id'][0] for p in products if p.get('categ_id')})
        categs = self.env['product.category'].sudo().search_read(
            [('id', 'in', categ_ids)], fields=['id', 'name'], order='name asc',
        ) if categ_ids else []

        # Estadísticas del turno
        moves = self.env['account.move'].sudo().search([
            ('pos_express_session_id', '=', session.id),
            ('state', '=', 'posted'),
        ])
        invoices = moves.filtered(lambda m: m.move_type == 'out_invoice')
        refunds = moves.filtered(lambda m: m.move_type == 'out_refund')
        sales_total = sum(invoices.mapped('amount_total')) - sum(refunds.mapped('amount_total'))
        partner = self._get_or_create_default_partner(company)

        return {
            'session_id': session.id,
            'session_name': session.name,
            'config_name': config.name,
            'header_title': config.header_title or company.name or 'POS Express',
            'user_name': self.env.user.name,
            'company_info': {
                'id': company.id,
                'name': company.name,
                'vat': company.vat or '',
                'phone': company.phone or '',
                'street': company.street or '',
                'currency_symbol': company.currency_id.symbol or 'S/',
                'is_nrus': is_nrus,
                'provider': provider,
                'test_env': test_env,
                'ticket_footer': config.ticket_footer or '',
                'yape_info': config.yape_info or '',
            },
            'payment_methods': methods,
            'sales_journals': sales,
            'product_categories': categs,
            'catalog': products,
            'price_includes_tax': config.price_includes_tax,
            'enable_discount': config.enable_discount,
            'max_discount_pct': 100.0 if self._pos_is_manager() else config.max_discount_pct,
            'allow_price_edit': config.allow_price_edit,
            'is_manager': self._pos_is_manager(),
            'opening_balance': session.opening_balance,
            'opening_confirmed': session.opening_confirmed,
            'use_pricelists': config.use_pricelists,
            'show_product_images': config.show_product_images,
            'scale_barcode_prefix': (config.scale_barcode_prefix or '').strip(),
            'sales_count': len(invoices),
            'sales_total': round(sales_total, 2),
            'cash_total': round(session.cash_real_transaction, 2),
            'bank_total': round(session.cash_real_bank, 2),
            'net_cash_moves': round(session.net_cash_moves, 2),
            'cash_expected': round(session.cash_real_expected, 2),
            'default_partner': {
                'id': partner.id,
                'name': partner.name,
                'vat': self._pos_partner_doc(partner)[1] or '00000000',
            } if partner else None,
        }

    # -------------------------------------------------------------------------
    # API: submit_checkout (Emisión SUNAT + Sofia Gateway + Stock + Pago Mixto)
    # -------------------------------------------------------------------------
    @api.model
    def submit_checkout(
        self,
        session_id,
        partner_id,
        lines,
        amount_paid,
        doc_type_code,
        payment_journal_id,
        sales_journal_id,
        note=False,
        second_payment_journal_id=False,
        second_payment_amount=0.0,
        client_uuid=False,
        supervisor_pin=False,
        cashier_token=False,
    ):
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        if not lines or not isinstance(lines, list):
            return {'error': 'El carrito está vacío.'}

        config = session.config_id
        company = config.company_id

        # Idempotencia: un reintento (cola offline / red caída) devuelve el mismo comprobante
        client_uuid = (str(client_uuid).strip() if client_uuid else '') or False
        if client_uuid:
            if not re.fullmatch(r'[A-Za-z0-9-]{8,64}', client_uuid):
                return {'error': 'Identificador de venta inválido.'}
            existing = self.env['account.move'].sudo().search([
                ('company_id', '=', company.id),
                ('pos_express_client_uuid', '=', client_uuid),
            ], limit=1)
            if existing:
                return {
                    'success': True,
                    'duplicate': True,
                    'ticket': self._serialize_ticket(existing, config, amount_paid=amount_paid),
                }

        # Venta al crédito: sin cobro (cuentas por cobrar) con plazo de pago de la caja
        is_credit = payment_journal_id == 'credit'
        if is_credit:
            if not (config.allow_credit_sale and config.credit_payment_term_id):
                return {'error': 'Las ventas al crédito no están habilitadas en esta caja.'}
            if second_payment_journal_id:
                return {'error': 'Una venta al crédito no se puede combinar con otro medio de pago.'}
            payment_journal_id = False
            amount_paid = 0.0

        # Validar el medio de pago ANTES de crear el comprobante
        if not is_credit and not payment_journal_id:
            return {'error': 'Debe seleccionar un medio de pago válido.'}
        if payment_journal_id:
            try:
                pay_journal = self.env['account.journal'].sudo().browse(int(payment_journal_id))
            except (TypeError, ValueError):
                return {'error': 'Medio de pago inválido.'}
            if not pay_journal.exists() or pay_journal not in config.payment_journal_ids:
                return {'error': 'El medio de pago no está configurado en esta caja.'}
            if pay_journal.type not in ('cash', 'bank'):
                return {'error': (
                    f'El diario "{pay_journal.name}" es de tipo "{pay_journal.type}" y no puede recibir pagos. '
                    'En Contabilidad > Configuración > Diarios debe ser de tipo Efectivo o Banco.')}

        is_nrus = getattr(company, 'l10n_pe_tax_regime', 'general') == 'nrus'
        doc_type_code = str(doc_type_code or '03')
        if doc_type_code not in ('00', '01', '03'):
            return {'error': 'Tipo de documento inválido.'}
        is_factura = (doc_type_code == '01')
        is_internal = (doc_type_code == '00')  # Ticket interno: nunca se envía a SUNAT

        if is_nrus and is_factura:
            return {'error': 'Tu empresa está en Régimen Nuevo RUS (NRUS): SUNAT no permite emitir Facturas (01). Emite una Boleta (03).'}

        try:
            partner = self.env['res.partner'].sudo().browse(int(partner_id)) if partner_id else False
        except (TypeError, ValueError):
            partner = False
        if partner and partner.exists() and partner.company_id and partner.company_id != company:
            partner = False  # nunca facturar a un cliente de otra empresa
        if not partner or not partner.exists():
            partner = self._get_or_create_default_partner(company)

        if is_factura:
            vat = (partner.vat or '').strip()
            if len(vat) != 11 or not vat.isdigit():
                return {'error': f'Para Factura (01) es obligatorio un cliente con RUC válido de 11 dígitos (actual: "{vat or "ninguno"}").'}

        if is_credit and (partner == self._get_or_create_default_partner(company) or not self._pos_partner_doc(partner)[1]):
            return {'error': 'Para vender al crédito selecciona un cliente identificado (DNI o RUC).'}
        pricelist = self._pos_pricelist(partner, config)

        # Impuesto NRUS 0% Inafecto si aplica
        nrus_tax = False
        if is_nrus:
            nrus_tax = self.env['account.tax'].sudo().search([
                ('company_id', '=', company.id),
                ('type_tax_use', '=', 'sale'),
                ('l10n_pe_edi_tax_code', '=', '9998'),
                ('amount', '=', 0.0),
            ], limit=1)

        # Cajero activo (cambio de cajero con PIN): gobierna permisos de descuento/precio y supervisor
        cashier = self._pos_cashier_from_token(cashier_token, session)
        effective_operator = cashier or self.env.user
        invoice_lines = []
        total_estimate = 0.0
        clean_lines = []
        max_discount = 100.0 if self._pos_is_manager(effective_operator) else float(config.max_discount_pct or 0.0)
        # Autorización de supervisor (PIN) solo se valida si alguna línea la necesita
        supervisor = self.env['res.users']
        needs_supervisor = []
        for line in lines:
            try:
                prod_id = int(line['product_id'])
                qty = float(line.get('qty', 1.0))
                discount = float(line.get('discount', 0.0) or 0.0)
            except (KeyError, TypeError, ValueError, AttributeError):
                return {'error': 'Línea de carrito inválida.'}
            if qty <= 0:
                return {'error': 'Las cantidades deben ser mayores a cero.'}
            prod = self.env['product.product'].sudo().with_company(company).browse(prod_id)
            if not prod.exists() or not prod.sale_ok or (prod.company_id and prod.company_id != company):
                return {'error': 'Uno de los productos del carrito ya no existe.'}
            # Precio de catálogo salvo que la caja permita editarlo (o lo autorice un supervisor);
            # descuento solo si está habilitado y dentro del tope del cajero (o con PIN de supervisor).
            price = self._pos_price(prod, pricelist, qty)
            if line.get('price') is not None:
                try:
                    asked = round(float(line.get('price')), 6)
                except (TypeError, ValueError):
                    return {'error': f'Precio inválido para "{prod.display_name}".'}
                if asked < 0:
                    return {'error': f'El precio de "{prod.display_name}" no puede ser negativo.'}
                # El POS muestra el precio de lista para 1 unidad; se aceptan ambos sin autorización
                unit_ref = self._pos_price(prod, pricelist, 1.0)
                if abs(asked - price) > 0.0001 and abs(asked - unit_ref) > 0.0001:
                    if not config.allow_price_edit and not self._pos_is_manager(effective_operator):
                        needs_supervisor.append(f'cambiar el precio de "{prod.display_name}"')
                    price = asked
            if not config.enable_discount:
                discount = 0.0
            discount = min(max(discount, 0.0), 100.0)
            if discount > max_discount + 1e-6:
                needs_supervisor.append(f'descuento de {discount:g}% en "{prod.display_name}" (tope {max_discount:g}%)')
            clean_lines.append({'product': prod, 'qty': qty, 'discount': discount, 'price': price})

        credit_warning = self._pos_credit_limit_exceeded(
            partner, sum(cl['qty'] * cl['price'] * (1 - cl['discount'] / 100.0) for cl in clean_lines)) if is_credit else ''
        if credit_warning:
            needs_supervisor.append(credit_warning)
        if needs_supervisor:
            supervisor, pin_error = self._pos_require_supervisor(
                supervisor_pin, 'Autoriza: ' + '; '.join(needs_supervisor), operator=effective_operator
            )
            if pin_error:
                return pin_error

        for cl in clean_lines:
            prod = cl['product']
            taxes = self._pos_line_taxes(prod, company, nrus_tax if is_nrus else False)

            qty = cl['qty']
            price_unit = cl['price']
            discount = cl['discount']

            # El precio de góndola incluye los impuestos porcentuales (IGV); los fijos (ICBPER) se suman aparte
            pct = sum(t.amount for t in taxes if t.amount_type == 'percent' and not t.price_include)
            if config.price_includes_tax and pct > 0:
                price_unit = price_unit / (1.0 + pct / 100.0)
            fixed = sum(t.amount for t in taxes if t.amount_type == 'fixed')

            invoice_lines.append((0, 0, {
                'product_id': prod.id,
                'quantity': qty,
                'price_unit': price_unit,
                'discount': discount,
                'tax_ids': [(6, 0, taxes.ids)] if taxes else False,
            }))
            total_estimate += qty * cl['price'] * (1.0 - discount / 100.0) + qty * fixed

        if not is_factura and not is_internal and total_estimate > 700.0:
            _doc_type, doc_number = self._pos_partner_doc(partner)
            if not doc_number or doc_number == '00000000':
                return {'error': 'Por norma SUNAT, las Boletas mayores a S/ 700.00 requieren DNI o RUC del cliente.'}

        # Diario y tipo de documento LATAM
        journal = self.env['account.journal'].sudo().browse(int(sales_journal_id)) if sales_journal_id else False
        if not journal or not journal.exists() or journal.company_id != company \
                or doc_type_code not in self._pos_journal_doc_codes(journal):
            # El diario elegido no emite ese tipo de documento: usar el de la caja que sí lo emite
            journal = self._pos_sale_journals(config).filtered(
                lambda j: doc_type_code in self._pos_journal_doc_codes(j))[:1]
        if not journal:
            label = {'00': 'Ticket interno', '01': 'Factura'}.get(doc_type_code, 'Boleta')
            return {'error': f'No hay un diario de ventas para {label} en la caja. '
                             'En la configuración de la caja usa "Crear diarios Boleta / Factura / Ticket".'}

        latam_doc_type = self.env['l10n_latam.document.type'].sudo().search([
            ('country_id.code', '=', 'PE'),
            ('code', '=', doc_type_code),
        ], limit=1) if not is_internal else False

        move_vals = {
            'move_type': 'out_invoice',
            'company_id': company.id,
            'partner_id': partner.id,
            'journal_id': journal.id,
            'invoice_date': fields.Date.context_today(self),
            'invoice_line_ids': invoice_lines,
            'pos_express_session_id': session.id,
            'pos_express_client_uuid': client_uuid,
        }
        # Cajero activo (cambio de cajero con PIN): queda como vendedor del comprobante
        cashier = self._pos_cashier_from_token(cashier_token, session)
        if cashier:
            move_vals['invoice_user_id'] = cashier.id
        if is_credit:
            move_vals['invoice_payment_term_id'] = config.credit_payment_term_id.id
        if latam_doc_type:
            move_vals['l10n_latam_document_type_id'] = latam_doc_type.id
        if not is_internal and 'l10n_pe_edi_operation_type' in self.env['account.move']._fields:
            move_vals['l10n_pe_edi_operation_type'] = '0101'
        if note:
            move_vals['narration'] = note

        move = self.env['account.move'].sudo().with_company(company).create(move_vals)
        move.action_post()
        if supervisor:
            move.message_post(body=f'POS Express: autorizado por el supervisor {supervisor.name} '
                                   f'({"; ".join(needs_supervisor)}).')

        # Orden deliberado: stock -> pagos -> SUNAT. Si stock o pagos fallan, todo se deshace
        # ANTES de enviar el comprobante a SUNAT (nunca queda un CPE aceptado sin registro local).

        # Rebaja de stock nativa (Odoo 20: is_storable). Un fallo no bloquea la venta, pero se
        # aísla en un savepoint y se informa en el ticket.
        picking_name = False
        stock_warning = ''
        if config.auto_deduct_stock:
            storable_lines = [(cl['product'], cl['qty']) for cl in clean_lines if self._pos_is_storable(cl['product'])]
            picking_type = config.picking_type_id or self.env['stock.picking.type'].sudo().search([
                ('code', '=', 'outgoing'), ('warehouse_id.company_id', '=', company.id)
            ], limit=1)
            if storable_lines and not picking_type:
                stock_warning = 'Stock no descontado: no hay operación de entrega configurada.'
            elif storable_lines:
                try:
                    with self.env.cr.savepoint():
                        picking_name = self._pos_deduct_stock(
                            company, config, session, partner, move, picking_type, storable_lines)
                except Exception as exc:
                    _logger.warning("POS Express: no se pudo validar salida de stock para %s: %s", move.name, exc)
                    stock_warning = 'Stock no descontado automáticamente; regularice el inventario.'

        # Registro y conciliación de pago(s) (Odoo 20: account_type)
        payment_breakdown = []
        if is_credit:
            due = move.invoice_date_due.strftime('%d/%m/%Y') if move.invoice_date_due else ''
            payment_breakdown.append(f'CRÉDITO {config.credit_payment_term_id.name}' + (f' · vence {due}' if due else ''))
        if move.amount_total > 0 and payment_journal_id:
            pj1 = self.env['account.journal'].sudo().browse(int(payment_journal_id))
            if not pj1.exists() or pj1.company_id != company:
                pj1 = config.payment_journal_ids[:1]
            if pj1 and self._pos_payment_code(pj1) in EXACT_PAYMENT_CODES:
                # Yape / Plin: sin vuelto, lo recibido es exactamente el total del comprobante
                amount_paid = move.amount_total
            amt2 = round(float(second_payment_amount or 0.0), 2)
            pj2 = False
            if second_payment_journal_id and amt2 > 0:
                cand = self.env['account.journal'].sudo().browse(int(second_payment_journal_id))
                if (cand.exists() and cand.company_id == company and cand.id != pj1.id
                        and cand in config.payment_journal_ids):
                    pj2 = cand
                    amt2 = min(amt2, round(move.amount_total, 2))
            amt1 = round(max(0.0, move.amount_total - (amt2 if pj2 else 0.0)), 2)

            to_pay = []
            if pj1 and amt1 > 0:
                to_pay.append((pj1, amt1))
            if pj2 and amt2 > 0:
                to_pay.append((pj2, amt2))

            for pj, p_amt in to_pay:
                self._pos_register_payment(move, pj, p_amt, session, note)
                payment_breakdown.append(f'{pj.name}: {company.currency_id.symbol or "S/"} {p_amt:.2f}')

        # Envío automático a SUNAT / Sofia Gateway (último paso) sin bloquear el cobro si SUNAT está saturado
        sunat_status = 'INTERNO' if self._pos_is_internal(move) else 'PENDIENTE'
        sunat_msg = ''
        if sunat_status != 'INTERNO' and config.auto_send_sunat and hasattr(move, '_l10n_pe_edi_post_invoice'):
            try:
                edi_res = move._l10n_pe_edi_post_invoice() or {}
                st = getattr(move, 'l10n_pe_edi_status', False)
                if st == 'sent' or edi_res.get('success'):
                    sunat_status = 'ACEPTADO'
                elif edi_res.get('level') == 'danger':
                    sunat_status = 'OBSERVADO / REVISAR'
                    sunat_msg = str(edi_res.get('message') or '')[:160]
                else:
                    sunat_status = 'EN COLA'
                    sunat_msg = str(edi_res.get('message') or 'Firmado localmente y encolado en Sofia Gateway.')[:160]
            except Exception as exc:
                _logger.warning("POS Express: aviso enviando %s a SUNAT: %s", move.name, exc)
                sunat_status = 'EN COLA'
                sunat_msg = str(exc)[:140]

        ticket = self._serialize_ticket(
            move,
            config,
            amount_paid=float(amount_paid or move.amount_total),
            payment_summary=' + '.join(payment_breakdown),
            picking_name=picking_name,
            sunat_status=sunat_status,
            sunat_msg=sunat_msg,
        )
        ticket['stock_warning'] = stock_warning
        return {'success': True, 'ticket': ticket}

    # -------------------------------------------------------------------------
    # Stock y pagos (Odoo 20)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_is_storable(self, product):
        if 'is_storable' in product._fields:
            return bool(product.is_storable)
        return product.type == 'product'

    @api.model
    def _pos_deduct_stock(self, company, config, session, partner, move, picking_type, storable_lines, inbound=False):
        """Crea y valida la salida de almacén (o el reingreso si inbound=True, para devoluciones).
        Solo usa campos existentes en la versión instalada."""
        stock_loc = (self._get_stock_location(company, config=config) or picking_type.default_location_src_id
                     or picking_type.default_location_dest_id)
        customer_loc = partner.with_company(company).property_stock_customer or self.env.ref('stock.stock_location_customers')
        src_loc, dst_loc = (customer_loc, stock_loc) if inbound else (stock_loc, customer_loc)
        Picking = self.env['stock.picking'].sudo().with_company(company)
        picking_vals = {
            'picking_type_id': picking_type.id,
            'company_id': company.id,
            'partner_id': partner.id,
            'origin': f'{session.name} / {move.name}',
            'location_id': src_loc.id,
            'location_dest_id': dst_loc.id,
            'pos_express_session_id': session.id,
        }
        if 'move_type' in Picking._fields:
            picking_vals['move_type'] = 'direct'
        picking = Picking.create(picking_vals)
        Move = self.env['stock.move'].sudo().with_company(company)
        for prod, qty in storable_lines:
            mvals = {
                'company_id': company.id,
                'product_id': prod.id,
                'product_uom_qty': qty,
                'picking_id': picking.id,
                'location_id': src_loc.id,
                'location_dest_id': dst_loc.id,
            }
            for fname, value in (('name', prod.display_name), ('description_picking', prod.name),
                                 ('product_uom', prod.uom_id.id)):
                if fname in Move._fields:
                    mvals[fname] = value
            Move.create(mvals)
        picking.action_confirm()
        picking.action_assign()
        for sm in picking.move_ids:
            sm.quantity = sm.product_uom_qty
        res = picking.with_context(skip_backorder=True, skip_sms=True, skip_immediate=True).button_validate()
        if picking.state != 'done':
            raise ValueError(f'El movimiento {picking.name} quedó en estado {picking.state} ({res})')
        return picking.name

    @api.model
    def _pos_is_reversed(self, move):
        """True si la factura está anulada (baja) o devuelta por completo con notas de crédito."""
        if move.payment_state == 'reversed' or move.state == 'cancel':
            return True
        remaining = self._pos_refundable_lines(move)
        return bool(remaining) and all(r['refundable'] <= 1e-6 for r in remaining.values())

    @api.model
    def _pos_paid_journal(self, move):
        """Diario con el que se cobró la factura (para devolver por el mismo medio), o False."""
        if move.payment_state not in ('paid', 'in_payment', 'partial'):
            return False
        payments = getattr(move, 'matched_payment_ids', None)
        if not payments and hasattr(move, '_get_reconciled_payments'):
            payments = move._get_reconciled_payments()
        if payments:
            return payments[:1].journal_id
        session = move.pos_express_session_id
        return session.config_id.payment_journal_ids[:1] if session else False

    @api.model
    def _pos_payment_method_line(self, journal, payment_type):
        """Método de pago del diario para entradas/salidas. Si el diario (p. ej. un "Efectivo" creado a
        mano) no tiene ninguno, crea el método estándar "Manual", como hace Odoo al crear un diario."""
        lines = journal.inbound_payment_method_line_ids if payment_type == 'inbound' \
            else journal.outbound_payment_method_line_ids
        if lines:
            return lines[:1]
        method = self.env['account.payment.method'].sudo().search([
            ('code', '=', 'manual'), ('payment_type', '=', payment_type),
        ], limit=1)
        if not method:
            return self.env['account.payment.method.line']
        line = self.env['account.payment.method.line'].sudo().create({
            'name': method.name or 'Manual',
            'payment_method_id': method.id,
            'journal_id': journal.id,
        })
        _logger.info("POS Express: creado método de pago '%s' (%s) en el diario %s",
                     line.name, payment_type, journal.name)
        return line

    @api.model
    def _pos_register_payment(self, move, journal, amount, session, note=''):
        """Registra el cobro con el asistente estándar de Odoo (account.payment.register): enlaza el
        pago a la factura y la concilia aunque el diario no tenga cuenta de pagos pendientes."""
        Register = self.env['account.payment.register'].sudo().with_company(move.company_id).with_context(
            active_model='account.move', active_ids=move.ids)
        vals = {
            'journal_id': journal.id,
            'amount': amount,
            'payment_date': move.invoice_date or fields.Date.context_today(self),
        }
        # Cobro de factura = entrada; devolución de una nota de crédito = salida
        payment_type = 'outbound' if move.move_type == 'out_refund' else 'inbound'
        pml = self._pos_payment_method_line(journal, payment_type)
        if not pml:
            raise UserError(
                f'El diario "{journal.name}" no tiene un método de pago de '
                f'{"salida" if payment_type == "outbound" else "entrada"} configurado. '
                'Revísalo en Contabilidad > Configuración > Diarios > pestaña Pagos.')
        if 'payment_method_line_id' in Register._fields:
            vals['payment_method_line_id'] = pml.id
        if note and 'communication' in Register._fields:
            vals['communication'] = note[:120]
        wizard = Register.create(vals)
        payments = wizard._create_payments()
        payments.write({'pos_express_session_id': session.id})
        return payments

    def _serialize_ticket(self, move, config=None, amount_paid=None, payment_summary='', picking_name=False, sunat_status='', sunat_msg=''):
        company = move.company_id
        is_factura = bool(move.l10n_latam_document_type_id and move.l10n_latam_document_type_id.code == '01')
        paid = float(amount_paid) if amount_paid is not None else move.amount_total
        phone = getattr(move.partner_id, 'mobile', False) or move.partner_id.phone or ''
        is_internal = self._pos_is_internal(move)
        qr_payload = '' if is_internal else self._build_sunat_qr_payload(move)
        if is_internal:
            badge = 'TICKET INTERNO'
        else:
            badge = 'FACTURA ELECTRÓNICA' if is_factura else 'BOLETA DE VENTA ELECTRÓNICA'
        default_status = 'INTERNO' if is_internal else (
            'ACEPTADO' if getattr(move, 'l10n_pe_edi_status', '') == 'sent' else 'EN COLA')
        return {
            'move_id': move.id,
            'name': move.name,
            'doc_badge': badge,
            'is_internal': is_internal,
            'internal_note': 'Documento interno: no válido como comprobante de pago SUNAT.' if is_internal else '',
            'cpe_url': '' if is_internal else self._build_gateway_consult_url(move),
            'qr_payload': qr_payload,
            'qr_image': self._build_qr_image(qr_payload) if qr_payload else '',
            'sunat_status': sunat_status or default_status,
            'sunat_msg': sunat_msg,
            'company_name': company.name,
            'company_vat': company.vat or '',
            'company_address': company.street or '',
            'company_phone': company.phone or '',
            'currency_symbol': company.currency_id.symbol or 'S/',
            'is_nrus': getattr(company, 'l10n_pe_tax_regime', 'general') == 'nrus',
            'ticket_footer': config.ticket_footer if config else '',
            'yape_info': config.yape_info if config else '',
            'payment_summary': payment_summary,
            'cashier': (move.invoice_user_id or self.env.user).name,
            'tax_breakdown': self._pos_tax_breakdown(move),
            'partner': move.partner_id.name,
            'partner_phone': phone.strip(),
            'vat': self._pos_partner_doc(move.partner_id)[1],
            'date': move.invoice_date.strftime('%d/%m/%Y') if move.invoice_date else datetime.date.today().strftime('%d/%m/%Y'),
            'time': datetime.datetime.now().strftime('%H:%M:%S'),
            'amount_untaxed': round(move.amount_untaxed, 2),
            'amount_tax': round(move.amount_tax, 2),
            'amount_total': round(move.amount_total, 2),
            'amount_paid': round(paid, 2),
            'change': round(max(0.0, paid - move.amount_total), 2),
            'stock_picking': picking_name or '',
            'lines': [
                {
                    'name': l.product_id.name or l.name,
                    'qty': l.quantity,
                    'price': round(l.price_unit, 2),
                    'discount': l.discount,
                    'subtotal': round(l.price_total, 2),
                }
                for l in move.invoice_line_ids
            ],
        }

    # -------------------------------------------------------------------------
    # API: Historial, Reimpresión, Nota de Crédito, Clientes RUC/DNI y Cierre
    # -------------------------------------------------------------------------
    @api.model
    def get_ticket_data(self, move_id):
        move = self._pos_get_move(move_id)
        if not move:
            return {'error': 'Comprobante no encontrado.'}
        cfg = move.pos_express_session_id.config_id if move.pos_express_session_id else None
        return {'success': True, 'ticket': self._serialize_ticket(move, config=cfg)}

    @api.model
    def search_tickets(self, session_id=False, query=''):
        domain = [
            ('move_type', '=', 'out_invoice'),
            ('company_id', '=', self.env.company.id),
            ('state', '=', 'posted'),
            ('pos_express_session_id', '!=', False),
        ]
        if session_id:
            session, err = self._pos_get_session(session_id, require_open=False)
            if err:
                return []
            domain.append(('pos_express_session_id', '=', session.id))
        elif not self._pos_is_manager():
            # Un cajero solo ve los comprobantes de las cajas que puede usar
            configs = self.env['pos.express.config'].sudo().search([('company_id', '=', self.env.company.id)])
            allowed = configs.filtered(lambda c: self._pos_user_can_use_config(c))
            domain.append(('pos_express_session_id.config_id', 'in', allowed.ids))
        if query:
            domain += ['|', ('name', 'ilike', query.strip()), ('partner_id.name', 'ilike', query.strip())]
        moves = self.env['account.move'].sudo().search(domain, order='id desc', limit=30)
        result = []
        for m in moves:
            sunat_status, sunat_msg = self._pos_sunat_info(m)
            result.append({
                'id': m.id,
                'name': m.name,
                'date': m.invoice_date.strftime('%d/%m/%Y') if m.invoice_date else '',
                'partner': m.partner_id.name,
                'amount': round(m.amount_total, 2),
                'payment_state': m.payment_state,
                'reversed': self._pos_is_reversed(m),
                'sunat_status': sunat_status,
                'sunat_msg': sunat_msg,
            })
        return result

    @api.model
    def create_credit_note(self, move_id, session_id, reason='', lines=None, supervisor_pin=False):
        """Nota de crédito total o parcial (por ítems/cantidades), con devolución de dinero y de stock.

        lines: [{'line_id': id de la línea de la factura, 'qty': cantidad a devolver}] o None = todo lo pendiente.
        """
        move = self._pos_get_move(move_id)
        if not move or move.move_type != 'out_invoice':
            return {'error': 'Comprobante no encontrado.'}
        if move.state != 'posted':
            return {'error': 'El comprobante no está publicado.'}
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        config = session.config_id
        if config.pin_for_credit_note:
            supervisor, pin_error = self._pos_require_supervisor(
                supervisor_pin, f'Autoriza la nota de crédito de {move.name}')
            if pin_error:
                return pin_error
        else:
            supervisor = self.env['res.users']

        remaining = self._pos_refundable_lines(move)
        if not any(r['refundable'] > 0 for r in remaining.values()):
            return {'error': 'El comprobante ya fue devuelto por completo.'}
        if lines:
            wanted = {}
            for item in lines:
                try:
                    lid, qty = int(item['line_id']), float(item.get('qty', 0))
                except (KeyError, TypeError, ValueError, AttributeError):
                    return {'error': 'Detalle de devolución inválido.'}
                if qty < 0:
                    return {'error': 'Las cantidades a devolver no pueden ser negativas.'}
                if qty and lid not in remaining:
                    return {'error': 'Una de las líneas no pertenece al comprobante.'}
                if qty > remaining.get(lid, {}).get('refundable', 0) + 1e-6:
                    return {'error': f'No puedes devolver más de lo vendido en "{remaining[lid]["name"]}".'}
                if qty:
                    wanted[lid] = qty
            if not wanted:
                return {'error': 'Indica al menos una cantidad a devolver.'}
        else:
            wanted = {lid: r['refundable'] for lid, r in remaining.items() if r['refundable'] > 0}

        nothing_refunded_yet = all(abs(r['refundable'] - r['qty']) < 1e-6 for r in remaining.values())
        is_total = nothing_refunded_yet and all(
            abs(wanted.get(lid, 0) - r['qty']) < 1e-6 for lid, r in remaining.items())
        default_reason = f'{"Anulación" if is_total else "Devolución parcial"} de {move.name}'
        vals = {
            'ref': (reason or '').strip()[:200] or default_reason,
            'journal_id': move.journal_id.id,
            'pos_express_session_id': session.id,
        }
        is_internal = self._pos_is_internal(move)
        if not is_internal and 'l10n_pe_edi_refund_reason' in self.env['account.move']._fields:
            # Catálogo SUNAT 09: 01 Anulación de la operación / 07 Devolución por ítem
            vals['l10n_pe_edi_refund_reason'] = '01' if is_total else '07'
        if not is_internal and 'l10n_latam_document_type_id' in self.env['account.move']._fields:
            # La NC no puede heredar el tipo 01/03 de la factura (l10n_latam lo rechaza): tipo 07.
            # Se elige la NC de la misma familia (FC.. para facturas, BC.. para boletas) que tenga serie en el diario.
            nc_types = self.env['l10n_latam.document.type'].sudo().search([
                ('country_id.code', '=', 'PE'), ('code', '=', '07'),
            ])
            letter = (move.l10n_latam_document_type_id.doc_code_prefix or '')[:1]
            with_series = nc_types
            if 'sequence_latam_ids' in move.journal_id._fields and move.journal_id.sequence_latam_ids:
                with_series = move.journal_id.sequence_latam_ids.mapped('l10n_latam_document_type_id') & nc_types
            candidates = with_series or nc_types
            nc_type = candidates.filtered(lambda t: (t.doc_code_prefix or '')[:1] == letter)[:1] or candidates[:1]
            if nc_type:
                vals['l10n_latam_document_type_id'] = nc_type.id
        elif is_internal:
            vals['ref'] = vals['ref'].replace('Anulación', 'Devolución')
        move = move.sudo().with_company(move.company_id)
        paid_journal = self._pos_paid_journal(move)
        # NC estándar en borrador (sin cancel=True: una factura cobrada no se concilia contra la NC)
        cn = move._reverse_moves([vals], cancel=False)
        # Las líneas de la NC conservan el orden de las de la factura: ajustar cantidades / quitar no devueltas
        product_lines = move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        cn_lines = cn.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        to_unlink = cn.env['account.move.line']
        updates = []
        for orig, rev in zip(product_lines, cn_lines):
            qty = wanted.get(orig.id, 0.0)
            if qty <= 0:
                to_unlink |= rev
            elif abs(qty - rev.quantity) > 1e-6:
                updates.append((1, rev.id, {'quantity': qty}))
        if to_unlink:
            updates += [(2, line.id) for line in to_unlink]
        if updates:
            cn.write({'invoice_line_ids': updates})
        if cn.state == 'draft':
            cn.action_post()
        if supervisor:
            cn.message_post(body=f'POS Express: nota de crédito autorizada por {supervisor.name}.')

        if paid_journal:
            # Venta cobrada: devolver el dinero por el mismo medio de pago, registrado en el turno
            self._pos_register_payment(cn, paid_journal, cn.amount_total, session, vals['ref'])
        else:
            # Venta sin cobrar: la NC cancela (total o parcialmente) la cuenta por cobrar de la factura
            rec_lines = (move.line_ids + cn.line_ids).filtered(
                lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
            if rec_lines:
                rec_lines.reconcile()

        stock_warning = self._pos_return_stock_for(move, session, [
            (orig.product_id, wanted[orig.id]) for orig in product_lines if wanted.get(orig.id)])

        if cn and not is_internal and hasattr(cn, '_l10n_pe_edi_post_invoice'):
            try:
                cn._l10n_pe_edi_post_invoice()
            except Exception as exc:
                _logger.warning("POS Express: aviso enviando NC %s a SUNAT: %s", cn.name, exc)
        return {
            'success': True,
            'credit_note_name': cn.name if cn else 'N/A',
            'refund_amount': round(cn.amount_total, 2),
            'partial': not is_total,
            'stock_warning': stock_warning,
        }

    @api.model
    def credit_note_info(self, move_id):
        """Líneas del comprobante con la cantidad que aún se puede devolver (para la NC parcial)."""
        move = self._pos_get_move(move_id)
        if not move or move.move_type != 'out_invoice':
            return {'error': 'Comprobante no encontrado.'}
        remaining = self._pos_refundable_lines(move)
        lines = [dict(r, line_id=lid) for lid, r in remaining.items()]
        session = move.pos_express_session_id
        return {
            'success': True,
            'name': move.name,
            'partner': move.partner_id.name,
            'lines': lines,
            'can_void': self._pos_can_void(move)[0],
            'requires_pin': bool(session and session.config_id.pin_for_credit_note and not self._pos_is_manager()),
        }

    @api.model
    def _pos_refundable_lines(self, move):
        """{line_id: {name, qty, refundable, unit_total}} restando lo ya devuelto en NC publicadas."""
        reversals = getattr(move, 'reversal_move_ids', None)
        if reversals is None:
            reversals = getattr(move, 'reversal_move_id', move.browse())
        refunded = {}
        for line in reversals.filtered(lambda r: r.state == 'posted').invoice_line_ids:
            if line.display_type == 'product' and line.product_id:
                refunded[line.product_id.id] = refunded.get(line.product_id.id, 0.0) + line.quantity
        result = {}
        for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            pid = line.product_id.id
            already = min(refunded.get(pid, 0.0), line.quantity)
            refunded[pid] = refunded.get(pid, 0.0) - already  # si el producto está en varias líneas
            result[line.id] = {
                'name': line.product_id.display_name or line.name,
                'qty': line.quantity,
                'refundable': round(line.quantity - already, 3),
                'unit_total': round(line.price_total / line.quantity, 2) if line.quantity else 0.0,
            }
        return result

    @api.model
    def _pos_return_stock_for(self, move, session, product_qtys):
        """Reingresa al almacén los productos almacenables devueltos. Devuelve un aviso si falla."""
        config = session.config_id
        if not config.auto_deduct_stock:
            return ''
        lines = [(p, q) for p, q in product_qtys if p and self._pos_is_storable(p) and q > 0]
        if not lines:
            return ''
        company = move.company_id
        out_type = config.picking_type_id or self.env['stock.picking.type'].sudo().search([
            ('code', '=', 'outgoing'), ('warehouse_id.company_id', '=', company.id)], limit=1)
        in_type = (out_type.return_picking_type_id if out_type and 'return_picking_type_id' in out_type._fields else False) \
            or (out_type.warehouse_id.in_type_id if out_type and out_type.warehouse_id else False)
        if not in_type:
            return 'Stock no reingresado: no hay operación de recepción configurada.'
        try:
            with self.env.cr.savepoint():
                self._pos_deduct_stock(company, config, session, move.partner_id, move, in_type, lines, inbound=True)
        except Exception as exc:
            _logger.warning("POS Express: no se pudo reingresar stock de %s: %s", move.name, exc)
            return 'Stock no reingresado automáticamente; regularice el inventario.'
        return ''

    # -------------------------------------------------------------------------
    # Comunicación de baja (solo Facturas; las Boletas se anulan con nota de crédito)
    # -------------------------------------------------------------------------
    @api.model
    def _pos_can_void(self, move):
        if self._pos_is_internal(move):
            return False, 'Los tickets internos se anulan con una devolución.'
        doc = move.l10n_latam_document_type_id.code if move.l10n_latam_document_type_id else ''
        if doc != '01':
            return False, 'Las boletas se anulan con nota de crédito.'
        if getattr(move, 'l10n_pe_edi_status', False) != 'sent':
            return False, 'Solo se comunica la baja de facturas aceptadas por SUNAT.'
        if not hasattr(move, 'button_request_cancel') or 'l10n_pe_edi_cancel_reason' not in move._fields:
            return False, 'El módulo de facturación electrónica no permite bajas.'
        days = (fields.Date.context_today(self) - (move.invoice_date or fields.Date.context_today(self))).days
        if days > 7:
            return False, 'SUNAT solo acepta la comunicación de baja hasta 7 días después de la emisión.'
        if self._pos_is_reversed(move) or self._pos_refundable_lines(move) and any(
                r['refundable'] < r['qty'] for r in self._pos_refundable_lines(move).values()):
            return False, 'La factura ya tiene notas de crédito.'
        return True, ''

    @api.model
    def void_document(self, move_id, session_id, reason='', supervisor_pin=False):
        """Comunicación de baja a SUNAT de una factura: anula el comprobante, sus cobros y su salida de stock."""
        move = self._pos_get_move(move_id)
        if not move:
            return {'error': 'Comprobante no encontrado.'}
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        ok, why = self._pos_can_void(move)
        if not ok:
            return {'error': why}
        reason = (reason or '').strip()
        if len(reason) < 3:
            return {'error': 'Indica el motivo de la baja.'}
        supervisor = self.env['res.users']
        if session.config_id.pin_for_credit_note:
            supervisor, pin_error = self._pos_require_supervisor(supervisor_pin, f'Autoriza la baja de {move.name}')
            if pin_error:
                return pin_error
        move = move.sudo().with_company(move.company_id)
        payments = getattr(move, 'matched_payment_ids', None)
        if not payments and hasattr(move, '_get_reconciled_payments'):
            payments = move._get_reconciled_payments()
        product_qtys = [(l.product_id, l.quantity) for l in move.invoice_line_ids if l.display_type == 'product']
        move.l10n_pe_edi_cancel_reason = reason[:100]
        move.button_request_cancel()
        status = getattr(move, 'l10n_pe_edi_status', False)
        if status != 'cancelled' and move.state != 'cancel':
            msg = self._pos_sunat_info(move)[1] or 'SUNAT aún no confirma la baja; vuelve a intentarlo en unos minutos.'
            return {'success': True, 'voided': False, 'message': msg}
        # Baja aceptada: anular los cobros (el efectivo esperado del turno disminuye) y reingresar stock
        for pay in (payments or self.env['account.payment']):
            try:
                if pay.state not in ('draft', 'cancel'):
                    pay.action_draft()
                pay.action_cancel()
            except Exception as exc:
                _logger.warning("POS Express: no se pudo anular el pago %s de %s: %s", pay.name, move.name, exc)
        stock_warning = self._pos_return_stock_for(move, session, product_qtys)
        if supervisor:
            move.message_post(body=f'POS Express: baja autorizada por {supervisor.name}. Motivo: {reason}')
        return {'success': True, 'voided': True, 'message': 'Baja aceptada por SUNAT.', 'stock_warning': stock_warning}

    # -------------------------------------------------------------------------
    # PIN de supervisor y cambio de cajero
    # -------------------------------------------------------------------------
    @api.model
    def _pos_verify_pin(self, pin, manager_only=False):
        """Usuario dueño del PIN (con límite de intentos por usuario/BD), o vacío."""
        pin = re.sub(r'\D', '', str(pin or ''))
        key = (self.env.cr.dbname, self.env.uid)
        now = time.time()
        with _PIN_LOCK:
            hits = [t for t in _PIN_FAILURES.get(key, []) if now - t < PIN_WINDOW_SECONDS]
            _PIN_FAILURES[key] = hits
            if len(hits) >= PIN_MAX_FAILURES:
                raise UserError('Demasiados PIN incorrectos. Espera 5 minutos e inténtalo de nuevo.')
        user = self.env['res.users']
        if 4 <= len(pin) <= 6:
            user = self.env['res.users']._pos_user_by_pin(pin, self.env.company)
            if user and manager_only and not user.has_group('sofia_pos_express.group_pos_express_manager'):
                user = self.env['res.users']
        with _PIN_LOCK:
            if user:
                _PIN_FAILURES.pop(key, None)
            else:
                _PIN_FAILURES.setdefault(key, []).append(now)
        return user

    @api.model
    def _pos_require_supervisor(self, supervisor_pin, reason, operator=None):
        """(supervisor, None) si el operador efectivo es administrador POS o el PIN es de uno; si no (None, error)."""
        effective = operator or self.env.user
        if self._pos_is_manager(effective):
            return effective, None
        if not supervisor_pin:
            return None, {'error': f'Se requiere autorización de un supervisor. {reason}', 'need_pin': True}
        supervisor = self._pos_verify_pin(supervisor_pin, manager_only=True)
        if not supervisor:
            return None, {'error': 'PIN de supervisor incorrecto.', 'need_pin': True}
        return supervisor, None

    @api.model
    def _pos_token_secret(self):
        param = self.env['ir.config_parameter'].sudo().search([('key', '=', 'database.secret')], limit=1)
        if not param or not param.value:
            raise UserError('database.secret no configurado.')
        return ('sofia_pos_cashier:' + param.value).encode('utf-8')

    @api.model
    def switch_cashier(self, session_id, pin):
        """Identifica al cajero por su PIN y devuelve un token firmado para las ventas de este turno."""
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        user = self._pos_verify_pin(pin)
        if not user:
            return {'error': 'PIN incorrecto.'}
        if user.share or not user.has_group('sofia_pos_express.group_pos_express_user'):
            return {'error': f'{user.name} no tiene permiso de Cajero POS Express.'}
        if session.config_id.user_id and session.config_id.user_id != user \
                and not user.has_group('sofia_pos_express.group_pos_express_manager'):
            return {'error': f'La caja está asignada a otro cajero; {user.name} no puede usarla.'}
        exp = int(time.time()) + CASHIER_TOKEN_TTL
        payload = f'{session.id}:{user.id}:{exp}'
        sig = hmac.new(self._pos_token_secret(), payload.encode(), hashlib.sha256).hexdigest()
        return {'success': True, 'cashier_id': user.id, 'cashier_name': user.name,
                'cashier_token': base64.urlsafe_b64encode(f'{payload}:{sig}'.encode()).decode()}

    @api.model
    def _pos_cashier_from_token(self, token, session):
        if not token:
            return self.env['res.users']
        try:
            sid, uid, exp, sig = base64.urlsafe_b64decode(str(token).encode()).decode().split(':')
            expected = hmac.new(self._pos_token_secret(), f'{sid}:{uid}:{exp}'.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected) or int(sid) != session.id or int(exp) < time.time():
                return self.env['res.users']
            user = self.env['res.users'].sudo().browse(int(uid))
            return user if user.exists() and user.active else self.env['res.users']
        except Exception:
            return self.env['res.users']

    # -------------------------------------------------------------------------
    # Impuestos Perú: IGV, exonerado, inafecto, ICBPER
    # -------------------------------------------------------------------------
    @api.model
    def _pos_line_taxes(self, product, company, nrus_tax=False):
        """Impuestos de venta del producto. En NRUS el IGV se reemplaza por inafecto, pero los
        impuestos fijos por unidad (ICBPER) se mantienen."""
        taxes = product.taxes_id.filtered(lambda t: t.company_id.id == company.id)
        if not taxes and company.account_sale_tax_id:
            taxes = company.account_sale_tax_id
        if nrus_tax:
            taxes = nrus_tax | taxes.filtered(lambda t: t.amount_type == 'fixed')
        return taxes

    @api.model
    def _pos_tax_code(self, tax):
        group = tax.tax_group_id
        return getattr(group, 'l10n_pe_edi_code', False) or ''

    @api.model
    def _pos_tax_breakdown(self, move):
        """Desglose para el ticket: Op. Gravada / Exonerada / Inafecta / Gratuita, IGV, ICBPER, ISC, otros."""
        res = dict.fromkeys(('gravada', 'exonerada', 'inafecta', 'gratuita', 'igv', 'icbper', 'isc', 'otros'), 0.0)
        for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            codes = {self._pos_tax_code(t) for t in line.tax_ids}
            if 'EXO' in codes:
                res['exonerada'] += line.price_subtotal
            elif 'GRA' in codes:
                res['gratuita'] += line.price_subtotal
            elif 'IGV' in codes or 'IVAP' in codes:
                res['gravada'] += line.price_subtotal
            else:
                res['inafecta'] += line.price_subtotal
        for tl in move.line_ids.filtered(lambda l: l.tax_line_id):
            code = self._pos_tax_code(tl.tax_line_id)
            key = {'IGV': 'igv', 'IVAP': 'igv', 'ICBPER': 'icbper', 'ISC': 'isc'}.get(code, 'otros')
            res[key] += abs(tl.amount_currency)
        return {k: round(v, 2) for k, v in res.items()}

    @api.model
    def search_customers(self, query='', limit=20):
        """Busca clientes por nombre, RUC o DNI. Sin texto devuelve los últimos clientes del POS."""
        company = self.env.company
        Partner = self.env['res.partner'].sudo()
        base = [('active', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)]
        q = (query or '').strip()[:64]
        if q:
            partners = Partner.search(base + ['|', ('name', 'ilike', q), ('vat', 'ilike', q)], limit=limit, order='name asc')
            digits = re.sub(r'\D', '', q)
            if len(digits) == 8 and digits == q:
                # DNI en additional_identifiers (Odoo 20): no se encuentra con ilike sobre vat
                by_dni = self._pos_find_partner_by_doc(digits, company)
                if by_dni and by_dni not in partners:
                    partners = by_dni | partners
        else:
            moves = self.env['account.move'].sudo().search([
                ('company_id', '=', company.id), ('pos_express_session_id', '!=', False),
                ('move_type', '=', 'out_invoice'),
            ], order='id desc', limit=80)
            partners = Partner.browse()
            for p in moves.partner_id:
                if p not in partners:
                    partners |= p
            partners = partners[:limit]
        default = self._get_or_create_default_partner(company)
        partners = partners.filtered(lambda p: p != default and p != company.partner_id)
        return [self._pos_customer_dict(p) for p in partners]

    @api.model
    def _pos_customer_dict(self, partner):
        doc_type, number = self._pos_partner_doc(partner)
        return {
            'id': partner.id,
            'name': partner.name or '',
            'vat': number,
            'doc_type': doc_type,
            'phone': partner.phone or '',
            'email': partner.email or '',
            'street': partner.street or '',
        }

    @api.model
    def save_customer(self, partner_id=False, doc_number='', name='', phone='', email='', street=''):
        """Crea o actualiza un cliente desde el formulario del POS (nombre, teléfono, correo, dirección)."""
        company = self.env.company
        clean = re.sub(r'\D', '', str(doc_number or ''))
        name = (name or '').strip()[:128]
        phone = (phone or '').strip()[:32]
        email = (email or '').strip()[:120]
        street = (street or '').strip()[:200]
        if clean and len(clean) not in (8, 11):
            return {'error': 'El DNI debe tener 8 dígitos y el RUC 11.'}
        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            return {'error': 'El correo electrónico no es válido.'}

        Partner = self.env['res.partner'].sudo().with_company(company)
        partner = Partner.browse()
        if partner_id:
            try:
                partner = Partner.browse(int(partner_id))
            except (TypeError, ValueError):
                return {'error': 'Cliente inválido.'}
            if not partner.exists() or (partner.company_id and partner.company_id != company):
                return {'error': 'Cliente no encontrado.'}
        elif clean:
            partner = self._pos_find_partner_by_doc(clean, company)
        if partner and partner == self._get_or_create_default_partner(company):
            return {'error': 'No se puede modificar el cliente "Consumidor Final".'}

        vals = {k: v for k, v in (('name', name), ('phone', phone), ('email', email), ('street', street)) if v}
        if partner:
            if vals:
                partner.write(vals)
        else:
            if not name:
                return {'error': 'Ingresa el nombre o razón social del cliente.'}
            pe_country = self.env.ref('base.pe', raise_if_not_found=False)
            create_vals = dict(vals, company_id=company.id, country_id=pe_country.id if pe_country else False)
            if clean:
                create_vals.update(self._pos_identity_vals(clean))
            partner = Partner.create(create_vals)
        return dict(self._pos_customer_dict(partner), success=True)

    @api.model
    def consult_and_create_customer(self, doc_number):
        """Busca cliente por DNI/RUC o consulta en vivo a SUNAT/RENIEC (sofiaerp_pe_vat)."""
        clean = (doc_number or '').strip()
        if not clean.isdigit() or len(clean) not in (8, 11):
            return {'error': 'Ingresa un DNI (8 dígitos) o RUC (11 dígitos) válido.'}
        company = self.env.company
        Partner = self.env['res.partner'].sudo().with_company(company)
        existing = self._pos_find_partner_by_doc(clean, company)
        if existing:
            return dict(self._pos_customer_dict(existing), vat=clean, exists=True)

        pe_country = self.env.ref('base.pe', raise_if_not_found=False)
        new_p = Partner.create(dict(
            self._pos_identity_vals(clean),
            name=f'Cliente {clean}',
            company_id=company.id,
            country_id=pe_country.id if pe_country else False,
        ))
        try:
            # La consulta externa no debe invalidar el cliente ya creado si falla
            with self.env.cr.savepoint():
                if len(clean) == 11 and hasattr(new_p, 'ConsultarRUC'):
                    new_p.ConsultarRUC(clean)
                elif len(clean) == 8 and hasattr(new_p, 'ConsultarDNI'):
                    new_p.ConsultarDNI(clean)
        except Exception as exc:
            _logger.warning("POS Express: consulta RUC/DNI %s fallback: %s", clean, exc)

        return dict(self._pos_customer_dict(new_p), vat=clean, exists=False)

    @api.model
    def close_session_from_pos(self, session_id, counted_cash, note='', supervisor_pin=False):
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        if session.config_id.pin_for_close:
            _supervisor, pin_error = self._pos_require_supervisor(supervisor_pin, f'Autoriza el cierre del turno {session.name}')
            if pin_error:
                return pin_error
        try:
            counted = float(counted_cash or 0.0)
        except (TypeError, ValueError):
            return {'error': 'Monto contado inválido.'}
        if counted < 0:
            return {'error': 'El efectivo contado no puede ser negativo.'}
        session.write({
            'cash_register_balance_end_real': counted,
            'closing_notes': (note or '').strip(),
            'state': 'closed',
            'stop_at': fields.Datetime.now(),
        })
        return {
            'success': True,
            'session_name': session.name,
            'expected_cash': round(session.cash_real_expected, 2),
            'counted_cash': round(session.cash_register_balance_end_real, 2),
            'difference': round(session.cash_register_difference, 2),
            'total_sales': round(session.cash_real_transaction + session.cash_real_bank + session.cash_real_other, 2),
            'report': self._pos_session_report(session),
        }

    # -------------------------------------------------------------------------
    # Apertura de turno, Reportes X/Z y reenvío a SUNAT
    # -------------------------------------------------------------------------
    @api.model
    def open_session_from_pos(self, session_id, opening_balance=0.0):
        """Registra el fondo inicial de caja al abrir el turno (una sola vez)."""
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        if session.opening_confirmed:
            return {'error': 'La apertura de este turno ya fue registrada.'}
        try:
            amount = round(float(opening_balance or 0.0), 2)
        except (TypeError, ValueError):
            return {'error': 'Monto de apertura inválido.'}
        if amount < 0:
            return {'error': 'El fondo inicial no puede ser negativo.'}
        session.write({'opening_balance': amount, 'opening_confirmed': True})
        return {'success': True, 'opening_balance': amount, 'cash_expected': round(session.cash_real_expected, 2)}

    @api.model
    def session_report(self, session_id):
        """Reporte X (turno abierto) o Z (turno cerrado) para imprimir en 80mm."""
        session, err = self._pos_get_session(session_id, require_open=False)
        if err:
            return {'error': err}
        return {'success': True, 'report': self._pos_session_report(session)}

    @api.model
    def _pos_session_report(self, session):
        company = session.company_id
        fmt = lambda dt: fields.Datetime.context_timestamp(self, dt).strftime('%d/%m/%Y %H:%M') if dt else ''  # noqa: E731
        moves = session.move_ids.filtered(lambda m: m.state == 'posted')
        invoices = moves.filtered(lambda m: m.move_type == 'out_invoice')
        refunds = moves.filtered(lambda m: m.move_type == 'out_refund')
        by_doc = {}
        for m in invoices:
            code = m.l10n_latam_document_type_id.code if m.l10n_latam_document_type_id else '03'
            if self._pos_is_internal(m):
                label = 'Tickets internos'
            else:
                label = 'Facturas' if code == '01' else 'Boletas'
            row = by_doc.setdefault(label, {'label': label, 'count': 0, 'total': 0.0})
            row['count'] += 1
            row['total'] += m.amount_total
        by_method = {}
        for p in session.payment_ids.filtered(lambda x: x.state not in ('draft', 'cancel')):
            row = by_method.setdefault(p.journal_id.id, {
                'label': p.journal_id.name, 'type': p.journal_id.type, 'in': 0.0, 'out': 0.0,
            })
            row['out' if p.payment_type == 'outbound' else 'in'] += p.amount
        by_cashier = {}
        for m in invoices:
            name = (m.invoice_user_id or session.user_id).name
            row = by_cashier.setdefault(name, {'label': name, 'count': 0, 'total': 0.0})
            row['count'] += 1
            row['total'] += m.amount_total
        cash_ins = session.cash_move_ids.filtered(lambda c: c.move_type == 'in')
        cash_outs = session.cash_move_ids.filtered(lambda c: c.move_type == 'out')
        discount_total = 0.0
        for line in invoices.invoice_line_ids:
            if line.discount:
                discount_total += line.price_unit * line.quantity * line.discount / 100.0
        closed = session.state == 'closed'
        return {
            'kind': 'Z' if closed else 'X',
            'title': 'REPORTE Z — CIERRE DE TURNO' if closed else 'REPORTE X — CORTE PARCIAL',
            'company_name': company.name,
            'company_vat': company.vat or '',
            'currency_symbol': company.currency_id.symbol or 'S/',
            'session_name': session.name,
            'config_name': session.config_id.name,
            'cashier': session.user_id.name,
            'printed_by': self.env.user.name,
            'start_at': fmt(session.start_at),
            'stop_at': fmt(session.stop_at) if closed else '',
            'printed_at': fmt(fields.Datetime.now()),
            'opening_balance': round(session.opening_balance, 2),
            'sales_count': len(invoices),
            'sales_total': round(sum(invoices.mapped('amount_total')), 2),
            'refunds_count': len(refunds),
            'refunds_total': round(sum(refunds.mapped('amount_total')), 2),
            'net_total': round(sum(invoices.mapped('amount_total')) - sum(refunds.mapped('amount_total')), 2),
            'tax_total': round(sum(invoices.mapped('amount_tax')) - sum(refunds.mapped('amount_tax')), 2),
            'discount_total': round(discount_total, 2),
            'by_doc_type': [dict(r, total=round(r['total'], 2)) for r in by_doc.values()],
            'by_cashier': [dict(r, total=round(r['total'], 2)) for r in by_cashier.values()],
            'by_method': [dict(r, **{'in': round(r['in'], 2), 'out': round(r['out'], 2), 'net': round(r['in'] - r['out'], 2)})
                          for r in by_method.values()],
            'cash_in_total': round(sum(cash_ins.mapped('amount')), 2),
            'cash_out_total': round(sum(cash_outs.mapped('amount')), 2),
            'cash_expected': round(session.cash_real_expected, 2),
            'counted_cash': round(session.cash_register_balance_end_real, 2) if closed else None,
            'difference': round(session.cash_register_difference, 2) if closed else None,
            'closing_notes': (session.closing_notes or '') if closed else '',
        }

    @api.model
    def _pos_sunat_info(self, move):
        """Estado SUNAT legible para el historial: ('ACEPTADO'|'PENDIENTE'|'ANULADO'|'INTERNO', mensaje)."""
        if self._pos_is_internal(move):
            return 'INTERNO', ''
        status = getattr(move, 'l10n_pe_edi_status', False)
        if status == 'sent':
            return 'ACEPTADO', ''
        if status == 'cancelled':
            return 'ANULADO', ''
        warnings = getattr(move, 'l10n_pe_edi_warnings', None)
        msg = ''
        if warnings:
            if isinstance(warnings, dict):
                msg = ' '.join(str(v.get('message', v)) if isinstance(v, dict) else str(v) for v in warnings.values())
            else:
                msg = str(warnings)
        return 'PENDIENTE', re.sub(r'<[^>]+>', ' ', msg).strip()[:200]

    @api.model
    def resend_sunat(self, move_id):
        """Reintenta el envío a SUNAT / Sofia Gateway de un comprobante pendiente del POS."""
        move = self._pos_get_move(move_id)
        if not move:
            return {'error': 'Comprobante no encontrado.'}
        if move.state != 'posted':
            return {'error': 'Solo se pueden enviar comprobantes publicados.'}
        status, _msg = self._pos_sunat_info(move)
        if status == 'INTERNO':
            return {'error': 'Los tickets internos no se envían a SUNAT.'}
        if status == 'ACEPTADO':
            return {'success': True, 'sunat_status': status, 'message': 'El comprobante ya fue aceptado por SUNAT.'}
        if not hasattr(move, '_l10n_pe_edi_post_invoice'):
            return {'error': 'El módulo de facturación electrónica no está disponible.'}
        try:
            res = move.sudo()._l10n_pe_edi_post_invoice() or {}
        except Exception as exc:
            _logger.warning("POS Express: reenvío SUNAT %s falló: %s", move.name, exc)
            return {'error': f'No se pudo enviar: {str(exc)[:160]}'}
        status, msg = self._pos_sunat_info(move)
        if res.get('success'):
            status = 'ACEPTADO'
        return {'success': True, 'sunat_status': status,
                'message': msg or ('Aceptado por SUNAT.' if status == 'ACEPTADO' else 'Sigue pendiente.')}

    # -------------------------------------------------------------------------
    # Fase 3: listas de precios, crédito, productos por peso, imágenes y resumen del día
    # -------------------------------------------------------------------------
    @api.model
    def _pos_pricelist(self, partner, config):
        """Lista de precios aplicable: la del cliente (si no es Consumidor Final) o la de la caja."""
        if not config.use_pricelists:
            return self.env['product.pricelist']
        company = config.company_id
        pricelist = self.env['product.pricelist']
        default = self._get_or_create_default_partner(company)
        if partner and partner != default and 'property_product_pricelist' in partner._fields:
            pricelist = partner.sudo().with_company(company).property_product_pricelist
        if not pricelist and config.pricelist_id:
            pricelist = config.pricelist_id
        return pricelist.sudo()

    @api.model
    def _pos_price(self, product, pricelist, qty=1.0):
        if not pricelist:
            return float(product.list_price)
        try:
            return float(pricelist._get_product_price(product, qty or 1.0))
        except Exception as exc:
            _logger.warning("POS Express: no se pudo calcular el precio de %s con %s: %s",
                            product.display_name, pricelist.display_name, exc)
            return float(product.list_price)

    @api.model
    def customer_prices(self, session_id, partner_id=False):
        """Precios (por 1 unidad) para el cliente: solo los que difieren del precio de lista."""
        session, err = self._pos_get_session(session_id)
        if err:
            return {'error': err}
        config = session.config_id
        if not config.use_pricelists:
            return {'success': True, 'prices': {}, 'pricelist': ''}
        company = config.company_id
        try:
            partner = self.env['res.partner'].sudo().browse(int(partner_id)) if partner_id else False
        except (TypeError, ValueError):
            partner = False
        if not partner or not partner.exists():
            partner = self._get_or_create_default_partner(company)
        pricelist = self._pos_pricelist(partner, config)
        if not pricelist:
            return {'success': True, 'prices': {}, 'pricelist': ''}
        products = self.env['product.product'].sudo().with_company(company).search([
            ('sale_ok', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)], limit=1500)
        try:
            computed = pricelist._get_products_price(products, 1.0)
        except Exception:
            computed = {p.id: self._pos_price(p, pricelist) for p in products}
        prices = {str(p.id): round(computed[p.id], 6) for p in products
                  if p.id in computed and abs(computed[p.id] - p.list_price) > 0.0001}
        return {'success': True, 'prices': prices, 'pricelist': pricelist.display_name}

    @api.model
    def _pos_credit_limit_exceeded(self, partner, amount):
        """Motivo de autorización si la venta al crédito supera el límite del cliente (credit_limit)."""
        if not partner or 'credit_limit' not in partner._fields:
            return ''
        if 'use_partner_credit_limit' in partner._fields:
            uses_limit = partner.use_partner_credit_limit
        else:
            uses_limit = bool(partner.credit_limit)
        if not uses_limit or not partner.credit_limit:
            return ''
        exposure = (partner.credit or 0.0) + amount
        if exposure > partner.credit_limit + 0.005:
            return (f'venta al crédito que supera el límite de {partner.name} '
                    f'({exposure:.2f} de {partner.credit_limit:.2f})')
        return ''

    @api.model
    def _pos_is_weight_uom(self, uom):
        """Unidad de peso (kg, g, lb...): la cantidad se ingresa o se lee de la balanza."""
        category = getattr(uom, 'category_id', False)
        if category and getattr(category, 'measure_type', '') == 'weight':
            return True
        return (uom.name or '').strip().lower() in {
            'kg', 'kgs', 'kilo', 'kilos', 'kilogramo', 'kilogramos', 'g', 'gr', 'gramo', 'gramos',
            'lb', 'lbs', 'libra', 'libras'}

    @api.model
    def product_images(self, product_ids):
        """Miniaturas (128px, base64) de hasta 24 productos vendibles de la empresa."""
        try:
            ids = [int(i) for i in (product_ids or [])][:24]
        except (TypeError, ValueError):
            return {'error': 'Productos inválidos.'}
        company = self.env.company
        products = self.env['product.product'].sudo().with_company(company).browse(ids).exists().filtered(
            lambda p: p.sale_ok and (not p.company_id or p.company_id == company))
        images = {}
        for p in products:
            data = p.image_128
            if data:
                images[str(p.id)] = data.decode() if isinstance(data, bytes) else data
        return {'success': True, 'images': images}

    @api.model
    def day_dashboard(self, session_id):
        """Resumen del turno: ventas, ticket promedio, ventas por hora, más vendidos y medios de pago."""
        session, err = self._pos_get_session(session_id, require_open=False)
        if err:
            return {'error': err}
        moves = session.move_ids.filtered(lambda m: m.state == 'posted')
        invoices = moves.filtered(lambda m: m.move_type == 'out_invoice')
        refunds = moves.filtered(lambda m: m.move_type == 'out_refund')
        gross = sum(invoices.mapped('amount_total'))
        by_hour = {}
        for m in invoices:
            hour = fields.Datetime.context_timestamp(self, m.create_date).hour
            by_hour[hour] = by_hour.get(hour, 0.0) + m.amount_total
        products = {}
        for line in invoices.invoice_line_ids.filtered(lambda l: l.display_type == 'product' and l.product_id):
            row = products.setdefault(line.product_id.id, {'name': line.product_id.display_name, 'qty': 0.0, 'total': 0.0})
            row['qty'] += line.quantity
            row['total'] += line.price_total
        top = sorted(products.values(), key=lambda r: r['total'], reverse=True)[:5]
        report = self._pos_session_report(session)
        return {
            'success': True,
            'session_name': session.name,
            'currency_symbol': session.company_id.currency_id.symbol or 'S/',
            'sales_count': len(invoices),
            'net_total': round(gross - sum(refunds.mapped('amount_total')), 2),
            'avg_ticket': round(gross / len(invoices), 2) if invoices else 0.0,
            'refunds_total': round(sum(refunds.mapped('amount_total')), 2),
            'by_hour': [{'hour': h, 'total': round(t, 2)} for h, t in sorted(by_hour.items())],
            'top_products': [dict(r, qty=round(r['qty'], 3), total=round(r['total'], 2)) for r in top],
            'by_method': report['by_method'],
            'by_cashier': report.get('by_cashier', []),
            'cash_expected': report['cash_expected'],
        }
