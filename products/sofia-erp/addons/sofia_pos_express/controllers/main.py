# -*- coding: utf-8 -*-
import base64
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from urllib.parse import urlparse

from odoo import http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)

TOKEN_TTL_SECONDS = 86400  # 24 horas para sesiones de app .exe / .apk

CASHIER_GROUP = 'sofia_pos_express.group_pos_express_user'

# Orígenes de las apps nativas (Tauri .exe / Capacitor .apk). Orígenes adicionales
# se configuran en ir.config_parameter `sofia_pos_express.allowed_origins` (CSV).
DEFAULT_APP_ORIGINS = frozenset({
    'tauri://localhost',
    'http://tauri.localhost',
    'https://tauri.localhost',
    'capacitor://localhost',
    'http://localhost',
    'https://localhost',
})

# Límite de intentos fallidos de login de app (por worker): 5 intentos / 15 min
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 900
_LOGIN_FAILURES = {}
_LOGIN_LOCK = threading.Lock()


def _login_key(login, ip):
    db = request.db or ''
    return (db, (login or '').lower(), ip or '')


def _login_blocked(key):
    now = time.time()
    with _LOGIN_LOCK:
        hits = [t for t in _LOGIN_FAILURES.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
        _LOGIN_FAILURES[key] = hits
        return len(hits) >= LOGIN_MAX_FAILURES


def _login_failed(key):
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.setdefault(key, []).append(time.time())


def _login_succeeded(key):
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop(key, None)


def _user_can_use_pos(user):
    """Solo usuarios internos con grupo Cajero POS Express (nunca usuarios portal/públicos)."""
    if not user or not user.exists() or not user.active or user.share:
        return False
    return user.has_group(CASHIER_GROUP)


class PosExpressController(http.Controller):

    # -------------------------------------------------------------------------
    # Helpers de CORS y Token HMAC para POS Express Desktop (.exe) / Android (.apk)
    # -------------------------------------------------------------------------
    @staticmethod
    def _config_param(key):
        """Lee un ir.config_parameter. Odoo 20 eliminó get_param(); se usa search() (compatible con todas las versiones)."""
        param = request.env['ir.config_parameter'].sudo().search([('key', '=', key)], limit=1)
        return (param.value or '') if param else ''

    def _allowed_origins(self):
        extra = self._config_param('sofia_pos_express.allowed_origins')
        return DEFAULT_APP_ORIGINS | {o.strip().rstrip('/') for o in extra.split(',') if o.strip()}

    def _cors_headers(self):
        """CORS por lista blanca y SIN credenciales: las apps usan X-POS-Token, nunca cookies."""
        origin = (request.httprequest.headers.get('Origin') or '').rstrip('/')
        headers = [('Vary', 'Origin')]
        if origin and origin in self._allowed_origins():
            headers += [
                ('Access-Control-Allow-Origin', origin),
                ('Access-Control-Allow-Headers', 'Content-Type, X-POS-Token'),
                ('Access-Control-Allow-Methods', 'POST, OPTIONS'),
                ('Access-Control-Max-Age', '600'),
            ]
        return headers

    def _is_same_origin(self):
        """La sesión web (cookie) solo se acepta desde el mismo host (protección CSRF)."""
        origin = request.httprequest.headers.get('Origin')
        if not origin:
            # Sin Origin: navegador antiguo o petición no-CORS. Validar Referer si existe.
            referer = request.httprequest.headers.get('Referer')
            if not referer:
                return True
            return urlparse(referer).netloc == request.httprequest.host
        return urlparse(origin).netloc == request.httprequest.host

    def _json_response(self, payload, status=200):
        headers = [('Content-Type', 'application/json; charset=utf-8')] + self._cors_headers()
        return request.make_response(
            json.dumps(payload, ensure_ascii=False, default=str),
            headers=headers,
            status=status,
        )

    def _read_json_body(self):
        raw = request.httprequest.get_data(as_text=True) or '{}'
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _signing_secret(self):
        secret = self._config_param('database.secret')
        if not secret:
            # Nunca firmar con un secreto conocido: fallar cerrado.
            raise RuntimeError('database.secret no configurado; no se pueden emitir/validar tokens POS.')
        return ('sofia_pos_express:' + secret).encode('utf-8')

    def _issue_pos_token(self, uid, company_id):
        exp = int(time.time()) + TOKEN_TTL_SECONDS
        payload = f'{uid}:{company_id}:{exp}'.encode('utf-8')
        sig = hmac.new(self._signing_secret(), payload, hashlib.sha256).hexdigest()
        raw = f'{uid}:{company_id}:{exp}:{sig}'.encode('utf-8')
        return base64.urlsafe_b64encode(raw).decode('ascii')

    def _resolve_api_env(self):
        """
        Resuelve el entorno autenticado:
        1) Header X-POS-Token (app .exe / .apk): valida HMAC, expiración, usuario interno y grupo Cajero.
        2) Sesión web Odoo (terminal /pos_express): solo mismo origen + grupo Cajero.
        """
        token = (request.httprequest.headers.get('X-POS-Token') or '').strip()
        if token:
            try:
                decoded = base64.urlsafe_b64decode(token.encode('ascii')).decode('utf-8')
                uid_s, cid_s, exp_s, sig = decoded.split(':')
                if int(exp_s) < int(time.time()):
                    return None
                expected = hmac.new(
                    self._signing_secret(),
                    f'{uid_s}:{cid_s}:{exp_s}'.encode('utf-8'),
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    return None
                uid = int(uid_s)
                cid = int(cid_s)
                user = request.env['res.users'].sudo().browse(uid)
                if not _user_can_use_pos(user) or cid not in user.company_ids.ids:
                    return None
                return request.env(
                    user=uid,
                    context=dict(request.env.context, allowed_company_ids=[cid]),
                )
            except Exception:
                return None

        if request.session.uid and self._is_same_origin():
            if _user_can_use_pos(request.env.user):
                return request.env
        return None

    def _preflight_if_options(self):
        if request.httprequest.method == 'OPTIONS':
            return request.make_response('', headers=self._cors_headers(), status=204)
        return None

    def _authenticated(self):
        """Devuelve (env, None) o (None, respuesta_error)."""
        pre = self._preflight_if_options()
        if pre is not None:
            return None, pre
        env = self._resolve_api_env()
        if not env:
            return None, self._json_response(
                {'error': 'Sesión expirada o sin permiso de Cajero POS Express. Inicia sesión nuevamente.'},
                status=401,
            )
        return env, None

    # -------------------------------------------------------------------------
    # Terminal Web Standalone (/pos_express)
    # -------------------------------------------------------------------------
    @http.route('/pos_express', type='http', auth='user', website=False)
    def pos_express_terminal(self, pos_session_id=None, **kw):
        if not _user_can_use_pos(request.env.user):
            return request.make_response(
                'Tu usuario no tiene el permiso "POS Express: Cajero".',
                headers=[('Content-Type', 'text/plain; charset=utf-8')],
                status=403,
            )
        Session = request.env['pos.express.session']
        session = False
        if pos_session_id and str(pos_session_id).isdigit():
            cand, _err = Session._pos_get_session(int(pos_session_id))
            if cand:
                session = cand

        if not session:
            cfg = request.env['pos.express.config'].sudo().ensure_default_config(request.env.company)
            if not Session._pos_user_can_use_config(cfg):
                return request.make_response(
                    'La caja está asignada a otro cajero.',
                    headers=[('Content-Type', 'text/plain; charset=utf-8')],
                    status=403,
                )
            session = cfg.current_session_id
            if not session:
                session = Session.sudo().create({'config_id': cfg.id, 'user_id': request.env.uid})

        action = request.env.ref('sofia_pos_express.action_pos_express_config', raise_if_not_found=False)
        back_url = f'/odoo/action-{action.id}' if action else '/odoo'

        html = request.env['ir.ui.view'].sudo()._render_template(
            'sofia_pos_express.pos_express_terminal',
            {'session_id': session.id, 'session_name': session.name, 'back_url': back_url},
        )
        return request.make_response(html, headers=[('Content-Type', 'text/html; charset=utf-8')])

    # -------------------------------------------------------------------------
    # Login por Token para App Instalable Windows (.exe) y Android (.apk)
    # -------------------------------------------------------------------------
    def _check_totp(self, user, body):
        """Exige el segundo factor (TOTP) si el usuario lo tiene activo. Devuelve mensaje de error o None."""
        if not getattr(user, 'totp_enabled', False):
            return None
        code = re.sub(r'\s', '', str(body.get('totp') or ''))
        if not code:
            return 'TOTP_REQUIRED'
        if not code.isdigit():
            return 'Código de verificación inválido.'
        try:
            u = user.with_user(user)
            if hasattr(u, '_totp_check'):
                u._totp_check(int(code))
            else:
                u._check_credentials({'type': 'totp', 'token': code}, {'interactive': False})
        except Exception:
            return 'Código de verificación inválido.'
        return None

    @http.route('/pos_express/api/app_login', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_app_login(self, **kw):
        pre = self._preflight_if_options()
        if pre is not None:
            return pre
        body = self._read_json_body()
        login = (body.get('login') or '').strip()
        password = body.get('password') or ''
        if not login or not password:
            return self._json_response({'error': 'Ingresa correo/usuario y contraseña.'}, status=400)

        key = _login_key(login, request.httprequest.remote_addr)
        if _login_blocked(key):
            return self._json_response(
                {'error': 'Demasiados intentos fallidos. Espera 15 minutos e inténtalo de nuevo.'},
                status=429,
            )

        bad_credentials = self._json_response({'error': 'Usuario o contraseña incorrectos.'}, status=401)
        user = request.env['res.users'].sudo().search(
            [('login', '=', login), ('active', '=', True)], limit=1
        )
        if not user:
            _login_failed(key)
            return bad_credentials

        try:
            credential = {'login': login, 'password': password, 'type': 'password'}
            user_check_env = request.env(user=user.id)
            if hasattr(user_check_env['res.users'], '_check_credentials'):
                user_check_env['res.users']._check_credentials(credential, {'interactive': False})
            else:
                request.env.cr.execute("SELECT password FROM res_users WHERE id = %s", (user.id,))
                row = request.env.cr.fetchone()
                if not row or not row[0] or not user._crypt_context().verify(password, row[0]):
                    _login_failed(key)
                    return bad_credentials
        except Exception as exc:
            _logger.warning("POS Express app_login falló para '%s': %s", login, exc)
            _login_failed(key)
            return bad_credentials

        totp_err = self._check_totp(user, body)
        if totp_err == 'TOTP_REQUIRED':
            return self._json_response(
                {'error': 'Ingresa el código de verificación (2FA) de tu app autenticadora.', 'totp_required': True},
                status=401,
            )
        if totp_err:
            _login_failed(key)
            return self._json_response({'error': totp_err, 'totp_required': True}, status=401)

        if not _user_can_use_pos(user):
            return self._json_response(
                {'error': 'Tu usuario no tiene el permiso "POS Express: Cajero". Solicítalo al administrador.'},
                status=403,
            )
        _login_succeeded(key)

        company = user.company_id
        user_env = request.env(
            user=user.id,
            context=dict(request.env.context, allowed_company_ids=[company.id]),
        )
        Session = user_env['pos.express.session']
        cfg = user_env['pos.express.config'].sudo().ensure_default_config(company)
        if not Session._pos_user_can_use_config(cfg):
            return self._json_response({'error': 'La caja está asignada a otro cajero.'}, status=403)
        session = cfg.current_session_id
        if not session:
            session = Session.sudo().create({
                'config_id': cfg.id,
                'user_id': user.id,
            })

        token = self._issue_pos_token(user.id, company.id)
        pos_data = Session.get_pos_data(session.id)
        return self._json_response({
            'success': True,
            'token': token,
            'session_id': session.id,
            'session_name': session.name,
            'pos_data': pos_data,
        })

    # -------------------------------------------------------------------------
    # APIs JSON (compatibles con Web /pos_express + App .exe / .apk vía X-POS-Token)
    # -------------------------------------------------------------------------
    def _api(self, handler, savepoint=True):
        """Autentica, ejecuta `handler(env, body)` y SIEMPRE responde JSON.

        - Errores de negocio de Odoo (UserError/ValidationError/AccessError) -> 400 con su mensaje.
        - Cualquier otro error -> 500 con mensaje genérico (detalle solo en el log).
        Con savepoint=True un fallo deshace solo lo hecho por el handler. El cobro usa
        savepoint=False porque l10n_pe_edi hace cr.commit() al recibir observaciones de SUNAT
        (un RELEASE SAVEPOINT posterior fallaría); ahí un error hace rollback de lo no confirmado.
        """
        env, resp = self._authenticated()
        if resp is not None:
            return resp
        body = self._read_json_body()
        try:
            if savepoint:
                with request.env.cr.savepoint():
                    res = handler(env, body)
            else:
                res = handler(env, body)
            return self._json_response(res)
        except (UserError, ValidationError, AccessError) as exc:
            if not savepoint:
                request.env.cr.rollback()
            msg = exc.args[0] if exc.args else str(exc)
            return self._json_response({'error': str(msg)}, status=400)
        except Exception:
            if not savepoint:
                request.env.cr.rollback()
            _logger.exception("POS Express: error inesperado en %s", request.httprequest.path)
            return self._json_response(
                {'error': 'Error interno del servidor. El administrador puede revisar el log de Odoo.'},
                status=500,
            )

    @http.route('/pos_express/api/data', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_get_data(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].get_pos_data(body.get('session_id')))

    @http.route('/pos_express/api/checkout', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_checkout(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].submit_checkout(
            session_id=body.get('session_id'),
            partner_id=body.get('partner_id'),
            lines=body.get('lines') or [],
            amount_paid=body.get('amount_paid', 0.0),
            doc_type_code=body.get('doc_type_code', '03'),
            payment_journal_id=body.get('payment_journal_id'),
            sales_journal_id=body.get('sales_journal_id'),
            note=body.get('note', ''),
            second_payment_journal_id=body.get('second_payment_journal_id'),
            second_payment_amount=body.get('second_payment_amount', 0.0),
            client_uuid=body.get('client_uuid'),
            supervisor_pin=body.get('supervisor_pin'),
            cashier_token=body.get('cashier_token'),
        ), savepoint=False)

    @http.route('/pos_express/api/customers', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_customers(self, **kw):
        return self._api(lambda env, body: {
            'customers': env['pos.express.session'].search_customers(body.get('query', '')),
        })

    @http.route('/pos_express/api/save_customer', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_save_customer(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].save_customer(
            partner_id=body.get('id'),
            doc_number=body.get('doc_number', ''),
            name=body.get('name', ''),
            phone=body.get('phone', ''),
            email=body.get('email', ''),
            street=body.get('street', ''),
        ))

    @http.route('/pos_express/api/consult_doc', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_consult_doc(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].consult_and_create_customer(
            body.get('doc_number', ''),
        ))

    @http.route('/pos_express/api/tickets', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_tickets(self, **kw):
        return self._api(lambda env, body: {
            'tickets': env['pos.express.session'].search_tickets(
                session_id=body.get('session_id'),
                query=body.get('query', ''),
            ),
        })

    @http.route('/pos_express/api/ticket_detail', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_ticket_detail(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].get_ticket_data(body.get('move_id')))

    @http.route('/pos_express/api/credit_note', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_credit_note(self, **kw):
        # Sin savepoint: el envío de la NC a SUNAT (l10n_pe_edi) puede hacer cr.commit()
        return self._api(lambda env, body: env['pos.express.session'].create_credit_note(
            move_id=body.get('move_id'),
            session_id=body.get('session_id'),
            reason=body.get('reason', ''),
            lines=body.get('lines') or None,
            supervisor_pin=body.get('supervisor_pin'),
        ), savepoint=False)

    @http.route('/pos_express/api/open_session', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_open_session(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].open_session_from_pos(
            session_id=body.get('session_id'),
            opening_balance=body.get('opening_balance', 0.0),
        ))

    @http.route('/pos_express/api/session_report', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_session_report(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].session_report(body.get('session_id')))

    @http.route('/pos_express/api/resend_sunat', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_resend_sunat(self, **kw):
        # Sin savepoint: l10n_pe_edi puede hacer cr.commit() al recibir observaciones de SUNAT
        return self._api(lambda env, body: env['pos.express.session'].resend_sunat(body.get('move_id')),
                         savepoint=False)

    @http.route('/pos_express/api/cash_move', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_cash_move(self, **kw):
        return self._api(lambda env, body: env['pos.express.cash.move'].register_cash_move(
            session_id=body.get('session_id'),
            amount=body.get('amount', 0.0),
            move_type=body.get('move_type', 'in'),
            note=body.get('note', ''),
        ))

    @http.route('/pos_express/api/close_session', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_close_session(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].close_session_from_pos(
            session_id=body.get('session_id'),
            counted_cash=body.get('counted_cash', 0.0),
            note=body.get('note', ''),
            supervisor_pin=body.get('supervisor_pin'),
        ))

    @http.route('/pos_express/api/credit_note_info', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_credit_note_info(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].credit_note_info(body.get('move_id')))

    @http.route('/pos_express/api/void_document', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_void_document(self, **kw):
        # Sin savepoint: la comunicación de baja (l10n_pe_edi) puede hacer cr.commit()
        return self._api(lambda env, body: env['pos.express.session'].void_document(
            move_id=body.get('move_id'),
            session_id=body.get('session_id'),
            reason=body.get('reason', ''),
            supervisor_pin=body.get('supervisor_pin'),
        ), savepoint=False)

    @http.route('/pos_express/api/switch_cashier', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_switch_cashier(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].switch_cashier(
            session_id=body.get('session_id'),
            pin=body.get('pin', ''),
        ))

    # ---- Fase 3 ----
    @http.route('/pos_express/api/customer_prices', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_customer_prices(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].customer_prices(
            session_id=body.get('session_id'), partner_id=body.get('partner_id')))

    @http.route('/pos_express/api/product_images', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_product_images(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].product_images(body.get('product_ids') or []))

    @http.route('/pos_express/api/day_dashboard', type='http', auth='public', methods=['POST', 'OPTIONS'], csrf=False)
    def api_day_dashboard(self, **kw):
        return self._api(lambda env, body: env['pos.express.session'].day_dashboard(body.get('session_id')))
