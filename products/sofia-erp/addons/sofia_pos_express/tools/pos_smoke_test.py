# -*- coding: utf-8 -*-
"""
Prueba de humo de POS Express contra el Odoo real (ejecutar con `odoo shell`).

- Recorre todos los flujos de la API: datos del turno, clientes DNI/RUC, cobro (efectivo y
  Yape), ticket, historial, movimiento de caja, nota de crédito y cálculo de arqueo.
- NUNCA envía nada a SUNAT (se reemplaza _l10n_pe_edi_post_invoice en memoria) y al final
  hace ROLLBACK: no deja facturas, pagos, clientes ni movimientos en la base.
- Única huella posible: saltos en secuencias estándar (p. ej. nombre de albaranes).

Uso (VPS, carpeta infrastructure/docker):
  docker compose exec -T odoo-runtime sh -c 'odoo shell -c /etc/odoo/odoo.conf --db_host pgbouncer \
    --db_port 5432 --db_user "$USER" --db_password "$PASSWORD" -d sofia_tenant_sofiaerp --no-http' \
    < ../../products/sofia-erp/addons/sofia_pos_express/tools/pos_smoke_test.py
"""
import traceback

RESULTS = []


def check(name, fn):
    try:
        with env.cr.savepoint():  # noqa: F821 (env lo inyecta odoo shell)
            detail = fn()
        RESULTS.append(('OK', name, detail or ''))
        return True
    except Exception as exc:  # noqa: BLE001
        tb = traceback.format_exc().strip().splitlines()
        RESULTS.append(('FALLA', name, f'{type(exc).__name__}: {exc} | {" / ".join(tb[-4:])}'))
        return False


AccountMove = type(env['account.move'])  # noqa: F821
_original_edi = getattr(AccountMove, '_l10n_pe_edi_post_invoice', None)
if _original_edi:
    AccountMove._l10n_pe_edi_post_invoice = lambda self: {'success': False, 'message': 'SMOKE TEST: no enviado a SUNAT'}

try:
    admin = env.ref('base.user_admin')  # noqa: F821
    company = admin.company_id
    S = env['pos.express.session'].with_user(admin).with_context(allowed_company_ids=[company.id])  # noqa: F821
    cfg = env['pos.express.config'].sudo().ensure_default_config(company)  # noqa: F821
    session = cfg.current_session_id or env['pos.express.session'].sudo().create(  # noqa: F821
        {'config_id': cfg.id, 'user_id': admin.id})
    state = {}

    def t_data():
        data = S.get_pos_data(session.id)
        assert not data.get('error'), data.get('error')
        state['data'] = data
        tracked = sum(1 for p in data['catalog'] if p.get('track_stock'))
        sin_categ = sum(1 for p in data['catalog'] if not p.get('categ_id'))
        return (f"{len(data['catalog'])} productos ({tracked} con stock, {sin_categ} sin categoría), {len(data['product_categories'])} categorías, "
                f"{len(data['payment_methods'])} medios de pago {[m['code'] for m in data['payment_methods']]}, "
                f"{len(data['sales_journals'])} diarios de venta")

    def t_customer_dni():
        res = S.consult_and_create_customer('43592885')
        assert not res.get('error'), res.get('error')
        state['customer'] = res
        return f"{res['name']} ({res['vat']}) existe={res.get('exists')}"

    def t_customer_ruc():
        res = S.consult_and_create_customer('20100070970')
        assert not res.get('error'), res.get('error')
        return f"{res['name']} ({res['vat']})"

    def _checkout(code):
        data = state['data']
        prods = [p for p in data['catalog'] if p['list_price'] > 0]
        assert prods, 'No hay productos con precio > 0'
        pm = next((m for m in data['payment_methods'] if m['code'] == code), None)
        assert pm, f'No hay medio de pago {code}'
        sj = next((j for j in data['sales_journals'] if j['code_type'] == '03'), None)
        res = S.submit_checkout(
            session_id=session.id, partner_id=False,
            lines=[{'product_id': prods[0]['id'], 'qty': 1}], amount_paid=prods[0]['list_price'] + 10,
            doc_type_code='03', payment_journal_id=pm['id'], sales_journal_id=sj and sj['id'],
            client_uuid=f'smoke-test-{code}-0001',
        )
        assert res.get('success'), res.get('error')
        tk = res['ticket']
        move = env['account.move'].browse(tk['move_id'])  # noqa: F821
        state.setdefault('moves', []).append(move)
        return (f"{tk['name']} total={tk['amount_total']} pagado={tk['amount_paid']} vuelto={tk['change']} "
                f"payment_state={move.payment_state} stock={tk.get('stock_picking') or '-'} "
                f"aviso_stock={tk.get('stock_warning') or '-'} qr={'sí' if tk.get('qr_image') else 'NO'}")

    def t_idempotency():
        move = state['moves'][0]
        res = S.submit_checkout(
            session_id=session.id, partner_id=False, lines=[{'product_id': 1, 'qty': 1}], amount_paid=0,
            doc_type_code='03', payment_journal_id=False, sales_journal_id=False,
            client_uuid='smoke-test-cash-0001')
        assert res.get('duplicate') and res['ticket']['move_id'] == move.id, res
        return 'reintento devuelve el mismo comprobante'

    def t_history():
        tickets = S.search_tickets(session_id=session.id)
        detail = S.get_ticket_data(state['moves'][0].id)
        assert detail.get('ticket'), detail
        return f'{len(tickets)} comprobantes en el turno; reimpresión OK'

    def t_cash_move():
        res = env['pos.express.cash.move'].with_user(admin).with_context(  # noqa: F821
            allowed_company_ids=[company.id]).register_cash_move(session.id, 5.0, 'in', 'smoke test')
        assert res.get('success'), res
        return f"esperado en caja={res['cash_expected']}"

    def t_credit_note():
        move = state['moves'][0]
        before = session.cash_real_expected
        res = S.create_credit_note(move.id, session.id, 'smoke test')
        assert res.get('success'), res
        session.invalidate_recordset()
        return (f"{res['credit_note_name']} monto={res['refund_amount']} "
                f"caja antes={before} después={session.cash_real_expected} "
                f"anulada_en_historial={S._pos_is_reversed(move)}")

    check('Datos del turno (catálogo, pagos, diarios)', t_data)
    check('Cliente por DNI', t_customer_dni)
    check('Cliente por RUC', t_customer_ruc)
    if 'data' in state:
        codes = [m['code'] for m in state['data']['payment_methods']]
        if 'cash' in codes:
            check('Cobro en efectivo (con vuelto)', lambda: _checkout('cash'))
        else:
            RESULTS.append(('AVISO', 'Cobro en efectivo', 'no hay diario de efectivo en la caja'))
        for code in ('yape', 'plin'):
            if code in codes:
                check(f'Cobro con {code} (monto exacto)', lambda c=code: _checkout(c))
        if state.get('moves'):
            # La idempotencia usa el uuid del cobro en efectivo; si no hubo efectivo se omite
            if 'cash' in codes:
                check('Idempotencia (reintento)', t_idempotency)
            check('Historial y reimpresión', t_history)
            check('Movimiento de caja', t_cash_move)
            check('Nota de crédito', t_credit_note)

        # ---- Fase 1: apertura, pago mixto, descuento/precio, reportes X y estado SUNAT ----
        def t_opening():
            res = S.open_session_from_pos(session.id, 50.0)
            if res.get('error'):
                return f"(ya registrada) {res['error']}"
            return f"fondo inicial={res['opening_balance']} esperado={res['cash_expected']}"

        def t_split():
            data = state['data']
            methods = data['payment_methods']
            prods = [p for p in data['catalog'] if p['list_price'] > 1]
            assert len(methods) >= 2 and prods, 'se necesitan 2 medios de pago y un producto con precio > 1'
            price = prods[0]['list_price']
            second = round(price / 2, 2)
            res = S.submit_checkout(
                session_id=session.id, partner_id=False, lines=[{'product_id': prods[0]['id'], 'qty': 1}],
                amount_paid=price, doc_type_code='03', payment_journal_id=methods[0]['id'], sales_journal_id=False,
                second_payment_journal_id=methods[1]['id'], second_payment_amount=second,
                client_uuid='smoke-test-split-0001')
            assert res.get('success'), res.get('error')
            move = env['account.move'].browse(res['ticket']['move_id'])  # noqa: F821
            return f"{res['ticket']['payment_summary']} payment_state={move.payment_state}"

        def t_discount_cap():
            data = state['data']
            prods = [p for p in data['catalog'] if p['list_price'] > 0]
            cfg_sudo = session.config_id.sudo()
            cfg_sudo.write({'enable_discount': True, 'max_discount_pct': 10.0})
            res = S.with_user(env.ref('base.user_admin')).submit_checkout(  # noqa: F821
                session_id=session.id, partner_id=False,
                lines=[{'product_id': prods[0]['id'], 'qty': 1, 'discount': 50}], amount_paid=0,
                doc_type_code='03', payment_journal_id=False, sales_journal_id=False)
            # el admin es Administrador POS: sin tope; un cajero recibiría error
            return 'admin sin tope (OK)' if res.get('success') else f"respuesta: {res.get('error')}"

        def t_report():
            res = S.session_report(session.id)
            assert res.get('success'), res
            r = res['report']
            return (f"{r['kind']} ventas={r['sales_count']} neto={r['net_total']} esperado={r['cash_expected']} "
                    f"medios={[m['label'] for m in r['by_method']]}")

        def t_sunat_status():
            tickets = S.search_tickets(session_id=session.id)
            return ', '.join(sorted({t['sunat_status'] for t in tickets})) or 'sin comprobantes'

        check('Apertura de turno', t_opening)
        if 'data' in state:
            check('Pago mixto', t_split)
            check('Descuento con tope', t_discount_cap)
        check('Reporte X', t_report)
        check('Estado SUNAT en historial', t_sunat_status)

        # ---- Fase 2: devolución parcial, desglose de impuestos, PIN y cajero ----
        def t_partial_refund():
            data = state['data']
            prods = [p for p in data['catalog'] if p['list_price'] > 0]
            methods = data['payment_methods']
            assert prods and methods, 'se necesita un producto con precio y un medio de pago'
            sale = S.submit_checkout(
                session_id=session.id, partner_id=False, lines=[{'product_id': prods[0]['id'], 'qty': 2}],
                amount_paid=0, doc_type_code='03', payment_journal_id=methods[0]['id'], sales_journal_id=False,
                client_uuid='smoke-test-partial-0001')
            assert sale.get('success'), sale.get('error')
            move_id = sale['ticket']['move_id']
            info = S.credit_note_info(move_id)
            assert info.get('success'), info
            line = info['lines'][0]
            res = S.create_credit_note(move_id, session.id, 'smoke parcial', lines=[{'line_id': line['line_id'], 'qty': 1}])
            assert res.get('success'), res
            after = S.credit_note_info(move_id)['lines'][0]
            tb = sale['ticket'].get('tax_breakdown') or {}
            return (f"NC {res['credit_note_name']} parcial={res['partial']} monto={res['refund_amount']} "
                    f"disponible antes={line['refundable']} después={after['refundable']} "
                    f"desglose={{gravada:{tb.get('gravada')}, igv:{tb.get('igv')}, icbper:{tb.get('icbper')}}}")

        def t_pin_and_cashier():
            Users = env['res.users'].sudo()  # noqa: F821
            with_pin = Users.search([('pos_express_pin_hash', '!=', False), ('company_ids', 'in', company.id)])
            managers = with_pin.filtered(lambda u: u.has_group('sofia_pos_express.group_pos_express_manager'))
            return (f"usuarios con PIN={len(with_pin)} (supervisores={len(managers)}). "
                    + ('' if managers else 'AVISO: asigna un PIN a un Administrador POS para autorizar NC/descuentos.'))

        if 'data' in state:
            check('Devolución parcial + desglose de impuestos', t_partial_refund)
        check('PIN de supervisor configurado', t_pin_and_cashier)

        # ---- Fase 3: precios por cliente, crédito, peso, imágenes y resumen ----
        def t_phase3_catalog():
            data = state['data']
            weighted = [p['name'] for p in data['catalog'] if p.get('is_weighted')]
            with_img = sum(1 for p in data['catalog'] if p.get('has_image'))
            credit = any(m['code'] == 'credit' for m in data['payment_methods'])
            prices = S.customer_prices(session.id, False)
            return (f"por peso={weighted or 'ninguno'}, con imagen={with_img}, crédito habilitado={credit}, "
                    f"listas de precios={data.get('use_pricelists')} ({prices.get('pricelist') or 'sin lista'}), "
                    f"prefijo balanza={data.get('scale_barcode_prefix') or '-'}")

        def t_images():
            ids = [p['id'] for p in state['data']['catalog'] if p.get('has_image')][:5]
            res = S.product_images(ids)
            assert res.get('success'), res
            return f"{len(res['images'])} miniaturas de {len(ids)} pedidas"

        def t_dashboard():
            res = S.day_dashboard(session.id)
            assert res.get('success'), res
            return (f"neta={res['net_total']} comprobantes={res['sales_count']} promedio={res['avg_ticket']} "
                    f"horas={len(res['by_hour'])} top={[p['name'] for p in res['top_products'][:3]]}")

        if 'data' in state:
            check('Catálogo Fase 3 (peso, imágenes, crédito, listas)', t_phase3_catalog)
            check('Imágenes de productos', t_images)
        check('Resumen del turno', t_dashboard)
finally:
    if _original_edi:
        AccountMove._l10n_pe_edi_post_invoice = _original_edi
    env.cr.rollback()  # noqa: F821

print('\n========== POS EXPRESS SMOKE TEST (sin cambios en la base) ==========')
for status, name, detail in RESULTS:
    print(f'[{status}] {name}: {detail}')
print('======================================================================')
