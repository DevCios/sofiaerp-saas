"""Flujo OAuth 2.0 de Mercado Pago («Conectar con Mercado Pago») y Consola Admin (/admin) de SOFIA PAY.

Permite operar SOFIA PAY como Orquestador Tecnológico SaaS:
- Alta rápida de negocios (consumer_apps) con API Key y Events Secret cifrado en BD.
- Conexión en 1 clic de la cuenta propia de Mercado Pago de cada negocio vía OAuth 2.0.
- Monitor en vivo de órdenes de pago recientes.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import logging
import re
import secrets
import time
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import services
from app.brand import sofia_pay_logo_html
from app.config import Settings
from app.crypto import CryptoError, decrypt_secret, encrypt_secret
from app.db import aware, utcnow
from app.merchant_portal import current_merchant_id
from app.models import ConsumerApp, PaymentAccount, PaymentOrder, PaymentProvider, Transaction
from app.split import VALID_FEE_MODES

_logger = logging.getLogger("sofia.pay.oauth")
router = APIRouter()

ADMIN_COOKIE = "sp_admin"
SESSION_TTL_SECONDS = 8 * 3600
STATE_TTL_SECONDS = 15 * 60
_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}$")
OAUTH_REFRESH_MARGIN_DAYS = 7


async def ensure_fresh_oauth_token(
    session: AsyncSession,
    account: PaymentAccount,
    settings: Settings,
    http: httpx.AsyncClient,
) -> bool:
    """Renueva automáticamente access_token y refresh_token OAuth si caduca en < 7 días.

    Devuelve True si renovó el token, False si seguía vigente o no aplica.
    """
    if not account.oauth_access_token_enc or not account.oauth_refresh_token_enc:
        return False
    if not account.oauth_expires_at:
        return False
    if aware(account.oauth_expires_at) > utcnow() + timedelta(days=OAUTH_REFRESH_MARGIN_DAYS):
        return False
    if not settings.MP_OAUTH_CLIENT_ID.strip() or not settings.MP_OAUTH_CLIENT_SECRET.strip():
        return False
    if len(settings.SOFIA_PAY_MASTER_KEY.strip()) < 16:
        return False

    try:
        current_refresh = decrypt_secret(account.oauth_refresh_token_enc, settings.SOFIA_PAY_MASTER_KEY)
    except CryptoError as exc:
        _logger.error("No se pudo descifrar refresh_token de cuenta %s: %s", account.id, exc)
        return False

    try:
        resp = await http.post(
            f"{settings.MP_API_BASE.rstrip('/')}/oauth/token",
            json={
                "client_secret": settings.MP_OAUTH_CLIENT_SECRET.strip(),
                "client_id": settings.MP_OAUTH_CLIENT_ID.strip(),
                "grant_type": "refresh_token",
                "refresh_token": current_refresh,
            },
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
    except httpx.HTTPError as exc:
        _logger.warning("Error de red renovando OAuth de cuenta %s: %s", account.id, exc)
        return False

    if resp.status_code >= 400:
        _logger.warning("Mercado Pago rechazó refresh_token de cuenta %s (HTTP %s)", account.id, resp.status_code)
        return False

    data = resp.json()
    new_access = str(data.get("access_token") or "").strip()
    new_refresh = str(data.get("refresh_token") or "").strip()
    if not new_access:
        return False

    account.oauth_access_token_enc = encrypt_secret(new_access, settings.SOFIA_PAY_MASTER_KEY)
    if new_refresh:
        account.oauth_refresh_token_enc = encrypt_secret(new_refresh, settings.SOFIA_PAY_MASTER_KEY)
    if data.get("public_key"):
        account.oauth_public_key = str(data["public_key"]).strip()
    expires_in = int(data.get("expires_in") or 15552000)
    account.oauth_expires_at = utcnow() + timedelta(seconds=expires_in)
    await services.audit(
        session,
        "system",
        "oauth.mercadopago.refreshed",
        "payment_account",
        account.id,
        after={"expires_at": account.oauth_expires_at.isoformat()},
    )
    await session.commit()
    return True


def _state(request: Request):
    return request.app.state


async def _get_session(request: Request):
    async with _state(request).db.sessionmaker() as session:
        yield session


def _signing_key(settings: Settings) -> str:
    return (settings.SOFIA_PAY_MASTER_KEY or settings.ADMIN_PASSWORD or "").strip()


def _sign_token(payload: str, key: str) -> str:
    return hmac.new(key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _make_admin_cookie(settings: Settings) -> str:
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    body = f"admin.{ts}.{nonce}"
    sig = _sign_token(body, _signing_key(settings))
    return f"{body}.{sig}"


def _is_admin_authenticated(request: Request, settings: Settings) -> bool:
    if len((settings.ADMIN_PASSWORD or "").strip()) < 12:
        return False
    raw = request.cookies.get(ADMIN_COOKIE) or ""
    parts = raw.split(".")
    if len(parts) != 4 or parts[0] != "admin":
        return False
    _, ts_str, nonce, sig = parts
    try:
        ts = int(ts_str)
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > SESSION_TTL_SECONDS:
        return False
    expected = _sign_token(f"admin.{ts_str}.{nonce}", _signing_key(settings))
    return hmac.compare_digest(expected, sig)


def _make_oauth_state(consumer_id: str, dest: str, settings: Settings) -> str:
    safe_dest = "portal" if dest == "portal" else "admin"
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    body = f"{consumer_id}.{safe_dest}.{ts}.{nonce}"
    sig = _sign_token(body, _signing_key(settings))
    return f"{body}.{sig}"


def _verify_oauth_state(state: str, settings: Settings) -> tuple[str, str] | None:
    parts = (state or "").split(".")
    if len(parts) != 5:
        return None
    consumer_id, dest, ts_str, nonce, sig = parts
    if dest not in ("admin", "portal"):
        return None
    try:
        ts = int(ts_str)
    except ValueError:
        return None
    if abs(int(time.time()) - ts) > STATE_TTL_SECONDS:
        return None
    expected = _sign_token(f"{consumer_id}.{dest}.{ts_str}.{nonce}", _signing_key(settings))
    if not hmac.compare_digest(expected, sig):
        return None
    return consumer_id, dest


def _admin_disabled_page() -> HTMLResponse:
    body = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SOFIA PAY · Consola no configurada</title>
    <style>body{font-family:Inter,system-ui,sans-serif;background:#F1F5F9;color:#0F172A;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}
    main{background:#fff;border:1px solid #E2E8F0;border-radius:14px;padding:32px;max-width:480px}code{background:#F1F5F9;padding:2px 6px;border-radius:5px;font-size:13px}</style></head>
    <body><main><h1 style="margin-top:0;font-size:20px">Consola SOFIA PAY deshabilitada</h1>
    <p>Por seguridad, define <code>ADMIN_PASSWORD</code> (mínimo 12 caracteres) y <code>SOFIA_PAY_MASTER_KEY</code> en <code>/etc/sofia/pay.env</code> y reinicia <code>sofia-pay</code>.</p>
    <p><a href="/" style="color:#2563EB;font-weight:600;text-decoration:none">← Volver a SOFIA PAY</a></p></main></body></html>"""
    return HTMLResponse(body, status_code=503)


def _login_page(error: str = "") -> HTMLResponse:
    err_html = f'<div class="err">{html.escape(error)}</div>' if error else ""
    body = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta name="robots" content="noindex,nofollow"><title>SOFIA PAY · Acceso Consola</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
      body{{font-family:'Inter',system-ui,sans-serif;background:#F1F5F9;color:#0F172A;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}}
      .card{{background:#fff;border:1px solid #E2E8F0;border-radius:16px;padding:32px;width:100%;max-width:400px;box-shadow:0 8px 24px -10px rgba(15,23,42,.1)}}
      h1{{font-size:20px;margin:0 0 6px;color:#0B2545;text-align:center}} p{{font-size:13.5px;color:#64748B;margin:0 0 22px;text-align:center}}
      label{{display:block;font-size:13px;font-weight:500;margin-bottom:6px;color:#334155}}
      input{{width:100%;box-sizing:border-box;padding:11px 13px;border:1px solid #CBD5E1;border-radius:10px;font-size:14px;margin-bottom:16px}}
      button{{width:100%;padding:12px;border:none;border-radius:10px;background:#2563EB;color:#fff;font-size:14.5px;font-weight:600;cursor:pointer}}
      button:hover{{background:#1D4ED8}} .err{{background:#FEF2F2;border:1px solid #FECACA;color:#DC2626;padding:10px 12px;border-radius:8px;font-size:13px;margin-bottom:14px}}
    </style></head><body><div class="card">
      <a href="/" style="display:flex;justify-content:center;margin:0 auto 18px">{sofia_pay_logo_html(44)}</a>
      <h1>Consola Administrativa</h1>
      <p>Ingresa tu contraseña de administrador para gestionar negocios y cuentas OAuth.</p>
      {err_html}
      <form method="post" action="/admin/login">
        <label for="pw">Contraseña de administrador</label>
        <input id="pw" name="password" type="password" required autofocus autocomplete="current-password">
        <button type="submit">Ingresar a la consola</button>
      </form>
    </div></body></html>"""
    return HTMLResponse(body)


@router.get("/admin/login", response_class=HTMLResponse, include_in_schema=False)
async def admin_login_get(request: Request):
    settings: Settings = _state(request).settings
    if len((settings.ADMIN_PASSWORD or "").strip()) < 12:
        return _admin_disabled_page()
    if _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin", status_code=303)
    return _login_page()


@router.post("/admin/login", include_in_schema=False)
async def admin_login_post(request: Request, password: str = Form(...)):
    settings: Settings = _state(request).settings
    if len((settings.ADMIN_PASSWORD or "").strip()) < 12:
        return _admin_disabled_page()
    if not hmac.compare_digest(password.strip(), settings.ADMIN_PASSWORD.strip()):
        return _login_page("Contraseña incorrecta.")
    resp = RedirectResponse("/admin", status_code=303)
    resp.set_cookie(
        ADMIN_COOKIE,
        _make_admin_cookie(settings),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=settings.PUBLIC_BASE_URL.startswith("https://"),
        samesite="lax",
    )
    return resp


@router.post("/admin/logout", include_in_schema=False)
async def admin_logout():
    resp = RedirectResponse("/admin/login", status_code=303)
    resp.delete_cookie(ADMIN_COOKIE)
    return resp


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
async def admin_dashboard(request: Request, session: AsyncSession = Depends(_get_session)):
    settings: Settings = _state(request).settings
    if len((settings.ADMIN_PASSWORD or "").strip()) < 12:
        return _admin_disabled_page()
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)

    consumers = (await session.execute(select(ConsumerApp).order_by(ConsumerApp.created_at.desc()))).scalars().all()
    accounts = {
        a.id: a
        for a in (await session.execute(select(PaymentAccount))).scalars().all()
    }
    orders = (await session.execute(select(PaymentOrder).order_by(PaymentOrder.created_at.desc()).limit(25))).scalars().all()
    order_ids = [o.id for o in orders]
    tx_by_order: dict[str, Transaction] = {}
    if order_ids:
        txs = (
            await session.execute(
                select(Transaction).where(Transaction.payment_order_id.in_(order_ids)).order_by(Transaction.created_at)
            )
        ).scalars().all()
        for t in txs:
            if t.payment_order_id not in tx_by_order or t.status == "approved":
                tx_by_order[t.payment_order_id] = t

    oauth_ready = bool(
        settings.MP_OAUTH_CLIENT_ID.strip()
        and settings.MP_OAUTH_CLIENT_SECRET.strip()
        and len(settings.SOFIA_PAY_MASTER_KEY.strip()) >= 16
    )
    redirect_uri = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/oauth/mercadopago/callback"

    msg = request.query_params.get("msg") or ""
    msg_code = html.escape(request.query_params.get("code") or "")
    banner_html = ""
    if msg == "oauth_ok":
        banner_html = f'<div class="banner ok">Cuenta de Mercado Pago conectada con éxito para <strong>{msg_code}</strong>. Los pagos de este negocio irán directo a su cuenta bancaria.</div>'
    elif msg == "split_ok":
        banner_html = f'<div class="banner ok">Regla de comisión Split 1:1 actualizada para <strong>{msg_code}</strong>.</div>'
    elif msg == "updated_ok":
        banner_html = f'<div class="banner ok">Negocio <strong>{msg_code}</strong> actualizado correctamente.</div>'
    elif msg == "deleted_ok":
        banner_html = f'<div class="banner ok">Negocio <strong>{msg_code}</strong> eliminado correctamente.</div>'
    elif msg == "deactivated_ok":
        banner_html = f'<div class="banner ok"><strong>{msg_code}</strong> tiene pagos históricos, por lo que fue desactivado (no se borró su historial).</div>'
    elif msg == "oauth_err":
        detail = html.escape(request.query_params.get("detail") or "No se pudo completar OAuth.")
        banner_html = f'<div class="banner err">Error al conectar Mercado Pago: {detail}</div>'
    elif msg == "created_err":
        detail = html.escape(request.query_params.get("detail") or "Revisa los datos ingresados.")
        banner_html = f'<div class="banner err">{detail}</div>'

    consumer_rows = []
    for c in consumers:
        acc = accounts.get(c.payment_account_id) if c.payment_account_id else None
        same_as_integrator = bool(acc and acc.oauth_user_id and settings.MP_COLLECTOR_ID and acc.oauth_user_id == settings.MP_COLLECTOR_ID)
        if acc and acc.oauth_access_token_enc:
            env_badge = "PROD" if acc.environment == "prod" else "TEST"
            self_warn = '<div class="sub" style="color:#B45309;font-weight:600">Mismo User ID que integrador (Split no aplica)</div>' if same_as_integrator else ""
            mp_cell = (
                f'<span class="pill pill-ok">OAuth conectado ({env_badge})</span>'
                f'<div class="sub">User ID: {html.escape(acc.oauth_user_id or "—")}</div>{self_warn}'
            )
            btn_label = "Reconectar MP"
        else:
            mp_cell = '<span class="pill pill-muted">Cuenta global por defecto</span>'
            btn_label = "Conectar con Mercado Pago"

        pct_display = f"{(c.fee_percent * Decimal('100')):.2f}" if c.fee_percent is not None else "0.00"
        fixed_display = f"{c.fee_fixed:.2f}" if c.fee_fixed is not None else "0.00"
        mode_val = c.fee_mode or "none"
        checked_attr = "checked" if c.split_enabled else ""
        split_form = (
            f'<form method="post" action="/admin/consumers/{html.escape(c.id, quote=True)}/split" '
            f'style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">'
            f'<label style="display:inline-flex;align-items:center;gap:4px;margin:0;font-size:12px">'
            f'<input type="checkbox" name="split_enabled" value="1" {checked_attr} style="width:auto"> Split</label>'
            f'<select name="fee_mode" style="padding:5px 7px;border:1px solid #CBD5E1;border-radius:7px;font-size:12px">'
            f'<option value="none" {"selected" if mode_val == "none" else ""}>Sin comisión</option>'
            f'<option value="percent" {"selected" if mode_val == "percent" else ""}>%</option>'
            f'<option value="fixed" {"selected" if mode_val == "fixed" else ""}>S/ fijo</option>'
            f'<option value="percent_plus_fixed" {"selected" if mode_val == "percent_plus_fixed" else ""}>% + S/</option>'
            f'</select>'
            f'<input name="fee_percent_pct" value="{pct_display}" title="% comisión" style="width:62px;padding:5px 6px;font-size:12px" placeholder="%">'
            f'<input name="fee_fixed" value="{fixed_display}" title="S/ fijo" style="width:66px;padding:5px 6px;font-size:12px" placeholder="S/">'
            f'<button class="btn-ghost" type="submit" style="padding:5px 9px;font-size:12px">Guardar</button>'
            f'</form>'
        )

        oauth_btn = (
            f'<a class="btn-mp" href="/oauth/mercadopago/connect?consumer_id={html.escape(c.id, quote=True)}">{btn_label}</a>'
            if oauth_ready
            else '<span class="sub">Configura MP_OAUTH_* en pay.env</span>'
        )
        hosts_str = ", ".join(c.allowed_return_hosts or [])
        inactive_pill = ' <span class="pill pill-err" style="margin-left:4px">Inactivo</span>' if not c.is_active else ""
        cid_esc = html.escape(c.id, quote=True)
        code_esc = html.escape(c.code)
        edit_and_actions = (
            f'<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:6px">'
            f'<details style="display:inline-block">'
            f'<summary style="cursor:pointer;font-size:12px;font-weight:600;color:#2563EB;list-style:none">Editar</summary>'
            f'<form method="post" action="/admin/consumers/{cid_esc}/update" style="margin-top:8px;padding:10px;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;min-width:260px">'
            f'<label style="font-size:11px;margin-bottom:2px">Webhook URL (https://)</label>'
            f'<input name="webhook_url" value="{html.escape(c.webhook_url, quote=True)}" required style="font-size:12px;padding:6px 8px;margin-bottom:6px">'
            f'<label style="font-size:11px;margin-bottom:2px">Dominios permitidos (separados por coma)</label>'
            f'<input name="allowed_hosts" value="{html.escape(hosts_str, quote=True)}" required style="font-size:12px;padding:6px 8px;margin-bottom:8px">'
            f'<button class="btn-ghost" type="submit" style="padding:5px 10px;font-size:12px">Guardar cambios</button>'
            f'</form></details>'
            f'<form method="post" action="/admin/consumers/{cid_esc}/rotate" style="display:inline" onsubmit="return confirm(\'¿Rotar API Key y Webhook Secret de {code_esc}? Las llaves anteriores dejarán de funcionar.\')">'
            f'<button type="submit" style="background:none;border:none;padding:0;font-size:12px;font-weight:600;color:#475569;cursor:pointer">Rotar llaves</button></form>'
            f'<form method="post" action="/admin/consumers/{cid_esc}/delete" style="display:inline" onsubmit="return confirm(\'¿Eliminar el negocio {code_esc}? Si no tiene órdenes se borrará permanentemente.\')">'
            f'<button type="submit" style="background:none;border:none;padding:0;font-size:12px;font-weight:600;color:#DC2626;cursor:pointer">Eliminar</button></form>'
            f'</div>'
        )
        consumer_rows.append(
            f"<tr>"
            f"<td><strong>{code_esc}</strong>{inactive_pill}"
            f"<div class='sub'>{html.escape(c.webhook_url)}</div>"
            f"<div class='sub'>Dominios: {html.escape(hosts_str or '—')}</div>"
            f"{edit_and_actions}</td>"
            f"<td>{mp_cell}</td>"
            f"<td>{split_form}</td>"
            f"<td style='text-align:right'>{oauth_btn}</td>"
            f"</tr>"
        )

    order_rows = []
    for o in orders:
        st_cls = {
            "approved": "pill-ok",
            "pending": "pill-warn",
            "rejected": "pill-err",
            "refunded": "pill-muted",
            "cancelled": "pill-muted",
        }.get(o.status, "pill-muted")
        created_txt = o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "—"
        tx = tx_by_order.get(o.id)
        mp_fee_txt = f"S/ {tx.mp_fee_amount:.2f}" if (tx and tx.mp_fee_amount is not None) else (f"S/ {tx.fee_amount:.2f}" if (tx and tx.fee_amount is not None) else "—")
        app_fee_val = tx.application_fee_amount if (tx and tx.application_fee_amount is not None) else o.application_fee_planned
        app_fee_txt = f"S/ {app_fee_val:.2f}" if app_fee_val is not None else "—"
        net_txt = f"S/ {tx.net_amount:.2f}" if (tx and tx.net_amount is not None) else "—"
        order_rows.append(
            f"<tr>"
            f"<td><code>{html.escape(o.id)}</code><div class='sub'>{html.escape(o.consumer_order_ref)}</div></td>"
            f"<td>{html.escape(o.concept)}<div class='sub'>{html.escape(o.product_code)}</div></td>"
            f"<td class='num'><strong>S/ {o.amount:.2f}</strong></td>"
            f"<td class='num sub'>{mp_fee_txt}</td>"
            f"<td class='num' style='color:#2563EB;font-weight:600'>{app_fee_txt}</td>"
            f"<td class='num' style='color:#059669;font-weight:600'>{net_txt}</td>"
            f"<td><span class='pill {st_cls}'>{html.escape(o.status)}</span></td>"
            f"<td class='sub'>{created_txt}</td>"
            f"</tr>"
        )

    oauth_status_html = (
        f'<span class="pill pill-ok">OAuth Mercado Pago activo (App {html.escape(settings.MP_OAUTH_CLIENT_ID)})</span>'
        if oauth_ready
        else '<span class="pill pill-warn">Falta configurar MP_OAUTH_CLIENT_ID, MP_OAUTH_CLIENT_SECRET y SOFIA_PAY_MASTER_KEY en /etc/sofia/pay.env</span>'
    )

    page = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="robots" content="noindex,nofollow">
  <title>SOFIA PAY · Consola de Negocios</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{ --bg:#F1F5F9; --surface:#fff; --ink:#0F172A; --muted:#64748B; --border:#E2E8F0; --primary:#2563EB; --navy:#0B2545; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font-family:'Inter',system-ui,sans-serif; background:var(--bg); color:var(--ink); }}
    header {{ background:#fff; border-bottom:1px solid var(--border); padding:14px 24px; display:flex; align-items:center; justify-content:space-between; gap:16px; flex-wrap:wrap; }}
    .brand {{ font-size:18px; font-weight:700; color:var(--navy); text-decoration:none; }}
    .brand span {{ color:var(--primary); }}
    .nav-actions {{ display:flex; align-items:center; gap:12px; }}
    .nav-link {{ font-size:13px; font-weight:500; color:var(--muted); text-decoration:none; }}
    .nav-link:hover {{ color:var(--ink); }}
    .btn-ghost {{ background:#F8FAFC; border:1px solid var(--border); border-radius:8px; padding:7px 12px; font-size:13px; font-weight:500; cursor:pointer; color:var(--ink); }}
    .wrap {{ max-width:1120px; margin:24px auto; padding:0 18px 48px; display:flex; flex-direction:column; gap:20px; }}
    .banner {{ padding:13px 16px; border-radius:10px; font-size:13.5px; }}
    .banner.ok {{ background:#ECFDF5; border:1px solid #A7F3D0; color:#065F46; }}
    .banner.err {{ background:#FEF2F2; border:1px solid #FECACA; color:#991B1B; }}
    .card {{ background:var(--surface); border:1px solid var(--border); border-radius:14px; padding:22px 24px; }}
    .card h2 {{ font-size:16px; margin:0 0 4px; }}
    .card-sub {{ font-size:13px; color:var(--muted); margin:0 0 16px; }}
    .grid-form {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; align-items:end; }}
    label {{ display:block; font-size:12.5px; font-weight:500; color:#334155; margin-bottom:5px; }}
    input {{ width:100%; padding:10px 12px; border:1px solid #CBD5E1; border-radius:9px; font-size:13.5px; font-family:inherit; }}
    .btn-primary {{ background:var(--primary); color:#fff; border:none; border-radius:9px; padding:10px 16px; font-size:13.5px; font-weight:600; cursor:pointer; }}
    .btn-primary:hover {{ background:#1D4ED8; }}
    .btn-mp {{ display:inline-block; background:#009EE3; color:#fff; text-decoration:none; border-radius:8px; padding:8px 13px; font-size:12.5px; font-weight:600; white-space:nowrap; }}
    .btn-mp:hover {{ background:#007EB5; }}
    .table-wrap {{ overflow-x:auto; }}
    table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
    th {{ text-align:left; font-size:11.5px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); padding:10px 12px; border-bottom:1px solid var(--border); }}
    td {{ padding:12px; border-bottom:1px solid #F1F5F9; vertical-align:middle; }}
    .sub {{ font-size:12px; color:var(--muted); margin-top:2px; }}
    .num {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
    .pill {{ display:inline-block; padding:3px 9px; border-radius:999px; font-size:11.5px; font-weight:600; }}
    .pill-ok {{ background:#DCFCE7; color:#166534; }}
    .pill-warn {{ background:#FEF3C7; color:#92400E; }}
    .pill-err {{ background:#FEE2E2; color:#991B1B; }}
    .pill-muted {{ background:#F1F5F9; color:#475569; }}
    code {{ background:#F1F5F9; padding:2px 6px; border-radius:5px; font-size:12px; }}
  </style>
</head>
<body>
  <header>
    <a class="brand" href="/admin" style="display:inline-flex;align-items:center;gap:12px;">{sofia_pay_logo_html(34)} <span style="font-size:14px;font-weight:600;color:#475569;border-left:1px solid #E2E8F0;padding-left:12px;">Consola Admin</span></a>
    <div class="nav-actions">
      <a class="nav-link" href="/">Portada</a>
      <a class="nav-link" href="/docs">Docs API</a>
      <form method="post" action="/admin/logout" style="margin:0">
        <button class="btn-ghost" type="submit">Cerrar sesión</button>
      </form>
    </div>
  </header>

  <div class="wrap">
    {banner_html}

    <section class="card">
      <h2>Conexión OAuth con Mercado Pago (1 clic por negocio)</h2>
      <p class="card-sub">Cada comercio conecta su propia cuenta de Mercado Pago; el dinero va directo a su banco sin intermediación.</p>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
        <div>{oauth_status_html}</div>
        <div class="sub">Redirect URI en Mercado Pago Developers: <code>{html.escape(redirect_uri)}</code></div>
      </div>
    </section>

    <section class="card">
      <h2>Registrar nuevo negocio</h2>
      <p class="card-sub">Genera su API Key y secreto de webhooks al instante sin tocar el servidor.</p>
      <form class="grid-form" method="post" action="/admin/consumers">
        <div>
          <label for="c-code">Código del negocio (slug)</label>
          <input id="c-code" name="code" placeholder="ej. eventos-hyo" required pattern="[a-z0-9][a-z0-9_-]{{1,38}}">
        </div>
        <div>
          <label for="c-wh">Webhook URL (HTTPS)</label>
          <input id="c-wh" name="webhook_url" type="url" placeholder="https://negocio.com/sofia-pay/events" required>
        </div>
        <div>
          <label for="c-hosts">Dominios permitidos (separados por coma)</label>
          <input id="c-hosts" name="allowed_hosts" placeholder="negocio.com, www.negocio.com" required>
        </div>
        <div>
          <button class="btn-primary" type="submit" style="width:100%">+ Crear negocio</button>
        </div>
      </form>
    </section>

    <section class="card">
      <h2>Negocios registrados ({len(consumers)})</h2>
      <p class="card-sub">Conecta la cuenta de Mercado Pago de cada negocio con OAuth y configura su regla de comisión Split 1:1 (nunca se suma al comprador).</p>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Negocio / Webhook</th><th>Cuenta Mercado Pago</th><th>Split 1:1 (Comisión SOFIA PAY)</th><th style="text-align:right">OAuth</th></tr></thead>
          <tbody>{''.join(consumer_rows) or '<tr><td colspan="4" class="sub">Sin negocios registrados aún.</td></tr>'}</tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <h2>Últimas órdenes de pago ({len(orders)})</h2>
      <p class="card-sub">Desglose real reportado por Mercado Pago: Cobrado, Tarifa MP, Comisión SOFIA PAY y Neto del vendedor.</p>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Orden</th><th>Concepto</th><th>Cobrado</th><th>Tarifa MP</th><th>SOFIA PAY</th><th>Neto vendedor</th><th>Estado</th><th>Fecha (UTC)</th></tr></thead>
          <tbody>{''.join(order_rows) or '<tr><td colspan="8" class="sub">Aún no hay órdenes registradas.</td></tr>'}</tbody>
        </table>
      </div>
    </section>
  </div>
</body>
</html>"""
    return HTMLResponse(page)


@router.post("/admin/consumers", response_class=HTMLResponse, include_in_schema=False)
async def admin_create_consumer(
    request: Request,
    code: str = Form(...),
    webhook_url: str = Form(...),
    allowed_hosts: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)

    clean_code = code.strip().lower()
    if not _CODE_RE.match(clean_code):
        return RedirectResponse("/admin?msg=created_err&detail=Codigo+invalido+(solo+minusculas,+numeros+y+guiones)", status_code=303)
    clean_wh = webhook_url.strip()
    if not clean_wh.startswith("https://"):
        return RedirectResponse("/admin?msg=created_err&detail=Webhook+URL+debe+usar+https://", status_code=303)
    hosts = [h.strip().lower() for h in allowed_hosts.split(",") if h.strip()]
    if not hosts:
        return RedirectResponse("/admin?msg=created_err&detail=Ingresa+al+menos+un+dominio+permitido", status_code=303)
    if len(settings.SOFIA_PAY_MASTER_KEY.strip()) < 16:
        return RedirectResponse("/admin?msg=created_err&detail=Configura+SOFIA_PAY_MASTER_KEY+en+/etc/sofia/pay.env+primero", status_code=303)

    existing = (await session.execute(select(ConsumerApp).where(ConsumerApp.code == clean_code))).scalar_one_or_none()
    if existing:
        return RedirectResponse("/admin?msg=created_err&detail=Ya+existe+un+negocio+con+ese+codigo", status_code=303)

    key_id = secrets.token_hex(6)
    raw_secret = secrets.token_urlsafe(32)
    api_key = f"spk_{key_id}_{raw_secret}"
    api_key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    events_secret = secrets.token_hex(32)
    events_secret_enc = encrypt_secret(events_secret, settings.SOFIA_PAY_MASTER_KEY)

    consumer = ConsumerApp(
        code=clean_code,
        api_key_id=key_id,
        api_key_hash=api_key_hash,
        webhook_url=clean_wh,
        webhook_secret_ref=f"{clean_code.upper().replace('-', '_')}_EVENTS_SECRET",
        webhook_secret_enc=events_secret_enc,
        allowed_return_hosts=hosts,
        scopes=["orders:write", "refunds:write"],
        is_active=True,
    )
    session.add(consumer)
    await session.flush()
    await services.audit(session, "admin", "consumer.created", "consumer_app", consumer.id, after={"code": clean_code})
    await session.commit()

    connect_url = f"/oauth/mercadopago/connect?consumer_id={html.escape(consumer.id, quote=True)}"
    body = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SOFIA PAY · Credenciales generadas</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
      body{{font-family:'Inter',system-ui,sans-serif;background:#F1F5F9;color:#0F172A;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}}
      .card{{background:#fff;border:1px solid #E2E8F0;border-radius:16px;padding:30px;max-width:580px;width:100%}}
      .warn{{background:#FEF3C7;border:1px solid #FDE68A;color:#92400E;padding:11px 14px;border-radius:9px;font-size:13px;margin:14px 0 18px}}
      label{{display:block;font-size:12.5px;font-weight:600;color:#475569;margin-bottom:4px}}
      .box{{background:#F8FAFC;border:1px solid #CBD5E1;border-radius:8px;padding:10px 12px;font-family:monospace;font-size:12.5px;word-break:break-all;margin-bottom:14px}}
      .actions{{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}}
      a{{text-decoration:none;padding:11px 16px;border-radius:9px;font-size:13.5px;font-weight:600}}
      .mp{{background:#009EE3;color:#fff}} .back{{background:#F1F5F9;color:#0F172A}}
    </style></head><body><div class="card">
      <h1 style="margin:0 0 6px;font-size:20px">Negocio <code>{html.escape(clean_code)}</code> creado</h1>
      <div class="warn"><strong>Guarda estas credenciales ahora:</strong> por seguridad, la API Key y el Events Secret no se volverán a mostrar.</div>
      <label>SOFIA_PAY_URL</label><div class="box">{html.escape(settings.PUBLIC_BASE_URL.rstrip('/'))}</div>
      <label>SOFIA_PAY_API_KEY</label><div class="box">{html.escape(api_key)}</div>
      <label>SOFIA_PAY_EVENTS_SECRET</label><div class="box">{html.escape(events_secret)}</div>
      <div class="actions">
        <a class="mp" href="{connect_url}">Conectar con Mercado Pago (OAuth) →</a>
        <a class="back" href="/admin">Volver a la consola</a>
      </div>
    </div></body></html>"""
    return HTMLResponse(body)


@router.post("/admin/consumers/{consumer_id}/split", include_in_schema=False)
async def admin_update_consumer_split(
    consumer_id: str,
    request: Request,
    split_enabled: str | None = Form(default=None),
    fee_mode: str = Form(default="none"),
    fee_percent_pct: str = Form(default="0"),
    fee_fixed: str = Form(default="0"),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)

    consumer = await session.get(ConsumerApp, consumer_id)
    if consumer is None:
        return RedirectResponse("/admin?msg=created_err&detail=Negocio+no+encontrado", status_code=303)

    clean_mode = (fee_mode or "none").strip().lower()
    if clean_mode not in VALID_FEE_MODES:
        return RedirectResponse("/admin?msg=created_err&detail=Modo+de+comision+invalido", status_code=303)

    try:
        pct_human = Decimal((fee_percent_pct or "0").strip() or "0")
        fixed_dec = Decimal((fee_fixed or "0").strip() or "0")
    except InvalidOperation:
        return RedirectResponse("/admin?msg=created_err&detail=Valores+de+comision+invalidos", status_code=303)

    if pct_human < 0 or pct_human > Decimal("50") or fixed_dec < 0:
        return RedirectResponse("/admin?msg=created_err&detail=Comision+fuera+de+rango+permitido", status_code=303)

    before = {
        "split_enabled": consumer.split_enabled,
        "fee_mode": consumer.fee_mode,
        "fee_percent": str(consumer.fee_percent),
        "fee_fixed": str(consumer.fee_fixed),
    }
    consumer.split_enabled = bool(split_enabled)
    consumer.fee_mode = clean_mode
    consumer.fee_percent = (pct_human / Decimal("100")).quantize(Decimal("0.0001")) if pct_human > 0 else None
    consumer.fee_fixed = fixed_dec.quantize(Decimal("0.01")) if fixed_dec > 0 else None

    await services.audit(
        session,
        "admin",
        "consumer.split_updated",
        "consumer_app",
        consumer.id,
        before=before,
        after={
            "split_enabled": consumer.split_enabled,
            "fee_mode": consumer.fee_mode,
            "fee_percent": str(consumer.fee_percent),
            "fee_fixed": str(consumer.fee_fixed),
        },
    )
    await session.commit()
    return RedirectResponse(f"/admin?msg=split_ok&code={html.escape(consumer.code)}", status_code=303)


@router.post("/admin/consumers/{consumer_id}/update", include_in_schema=False)
async def admin_update_consumer(
    consumer_id: str,
    request: Request,
    webhook_url: str = Form(...),
    allowed_hosts: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)

    consumer = (await session.execute(select(ConsumerApp).where(ConsumerApp.id == consumer_id))).scalar_one_or_none()
    if not consumer:
        return RedirectResponse("/admin?msg=created_err&detail=Negocio+no+encontrado", status_code=303)

    clean_wh = webhook_url.strip()
    if not clean_wh.startswith("https://"):
        return RedirectResponse("/admin?msg=created_err&detail=Webhook+URL+debe+usar+https://", status_code=303)
    hosts = [h.strip().lower() for h in allowed_hosts.split(",") if h.strip()]
    if not hosts:
        return RedirectResponse("/admin?msg=created_err&detail=Ingresa+al+menos+un+dominio+permitido", status_code=303)

    before = {"webhook_url": consumer.webhook_url, "allowed_return_hosts": consumer.allowed_return_hosts}
    consumer.webhook_url = clean_wh
    consumer.allowed_return_hosts = hosts
    consumer.is_active = True
    await services.audit(
        session,
        "admin",
        "consumer.updated",
        "consumer_app",
        consumer.id,
        before=before,
        after={"webhook_url": clean_wh, "allowed_return_hosts": hosts},
    )
    await session.commit()
    return RedirectResponse(f"/admin?msg=updated_ok&code={html.escape(consumer.code)}", status_code=303)


@router.post("/admin/consumers/{consumer_id}/rotate", response_class=HTMLResponse, include_in_schema=False)
async def admin_rotate_consumer_keys(
    consumer_id: str,
    request: Request,
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)
    if len(settings.SOFIA_PAY_MASTER_KEY.strip()) < 16:
        return RedirectResponse("/admin?msg=created_err&detail=Falta+SOFIA_PAY_MASTER_KEY+en+pay.env", status_code=303)

    consumer = (await session.execute(select(ConsumerApp).where(ConsumerApp.id == consumer_id))).scalar_one_or_none()
    if not consumer:
        return RedirectResponse("/admin?msg=created_err&detail=Negocio+no+encontrado", status_code=303)

    key_id = secrets.token_hex(6)
    raw_secret = secrets.token_urlsafe(32)
    api_key = f"spk_{key_id}_{raw_secret}"
    api_key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    events_secret = secrets.token_hex(32)
    events_secret_enc = encrypt_secret(events_secret, settings.SOFIA_PAY_MASTER_KEY)

    consumer.api_key_id = key_id
    consumer.api_key_hash = api_key_hash
    consumer.webhook_secret_enc = events_secret_enc
    await services.audit(session, "admin", "consumer.keys_rotated", "consumer_app", consumer.id, after={"api_key_id": key_id})
    await session.commit()

    body = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SOFIA PAY · Llaves rotadas</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
      body{{font-family:'Inter',system-ui,sans-serif;background:#F1F5F9;color:#0F172A;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}}
      .card{{background:#fff;border:1px solid #E2E8F0;border-radius:16px;padding:30px;max-width:580px;width:100%}}
      .warn{{background:#FEF3C7;border:1px solid #FDE68A;color:#92400E;padding:11px 14px;border-radius:9px;font-size:13px;margin:14px 0 18px}}
      label{{display:block;font-size:12.5px;font-weight:600;color:#475569;margin-bottom:4px}}
      .box{{background:#F8FAFC;border:1px solid #CBD5E1;border-radius:8px;padding:10px 12px;font-family:monospace;font-size:12.5px;word-break:break-all;margin-bottom:14px}}
      a{{text-decoration:none;padding:11px 16px;border-radius:9px;font-size:13.5px;font-weight:600;background:#0F172A;color:#fff;display:inline-block;margin-top:8px}}
    </style></head><body><div class="card">
      <h1 style="margin:0 0 6px;font-size:20px">Nuevas credenciales para <code>{html.escape(consumer.code)}</code></h1>
      <div class="warn"><strong>Guarda estas credenciales ahora:</strong> las anteriores fueron revocadas y estas no se volverán a mostrar.</div>
      <label>SOFIA_PAY_URL</label><div class="box">{html.escape(settings.PUBLIC_BASE_URL.rstrip('/'))}</div>
      <label>SOFIA_PAY_API_KEY (PAY_SOFIA_API_TOKEN)</label><div class="box">{html.escape(api_key)}</div>
      <label>SOFIA_PAY_EVENTS_SECRET (PAY_SOFIA_WEBHOOK_SECRET)</label><div class="box">{html.escape(events_secret)}</div>
      <a href="/admin">Volver a la consola</a>
    </div></body></html>"""
    return HTMLResponse(body)


@router.post("/admin/consumers/{consumer_id}/delete", include_in_schema=False)
async def admin_delete_consumer(
    consumer_id: str,
    request: Request,
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if not _is_admin_authenticated(request, settings):
        return RedirectResponse("/admin/login", status_code=303)

    consumer = (await session.execute(select(ConsumerApp).where(ConsumerApp.id == consumer_id))).scalar_one_or_none()
    if not consumer:
        return RedirectResponse("/admin?msg=created_err&detail=Negocio+no+encontrado", status_code=303)

    code = consumer.code
    has_orders = (
        await session.execute(select(PaymentOrder.id).where(PaymentOrder.consumer_app_id == consumer.id).limit(1))
    ).scalar_one_or_none()
    if has_orders:
        consumer.is_active = False
        await services.audit(session, "admin", "consumer.deactivated", "consumer_app", consumer.id, after={"code": code})
        await session.commit()
        return RedirectResponse(f"/admin?msg=deactivated_ok&code={html.escape(code)}", status_code=303)

    await services.audit(session, "admin", "consumer.deleted", "consumer_app", consumer.id, before={"code": code, "webhook_url": consumer.webhook_url})
    await session.delete(consumer)
    await session.commit()
    return RedirectResponse(f"/admin?msg=deleted_ok&code={html.escape(code)}", status_code=303)


@router.get("/oauth/mercadopago/connect", include_in_schema=False)
async def mp_oauth_connect(consumer_id: str, request: Request, next: str = "admin", session: AsyncSession = Depends(_get_session)):
    settings: Settings = _state(request).settings
    is_admin = _is_admin_authenticated(request, settings)
    merchant_id = current_merchant_id(request, settings)
    dest = "portal" if (next == "portal" or (merchant_id and not is_admin)) else "admin"
    base_dest = "/portal" if dest == "portal" else "/admin"

    if not is_admin and not merchant_id:
        return RedirectResponse("/portal/login" if dest == "portal" else "/admin/login", status_code=303)
    if not settings.MP_OAUTH_CLIENT_ID.strip() or not settings.MP_OAUTH_CLIENT_SECRET.strip():
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Falta+MP_OAUTH_CLIENT_ID+o+MP_OAUTH_CLIENT_SECRET", status_code=303)
    if len(settings.SOFIA_PAY_MASTER_KEY.strip()) < 16:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Falta+SOFIA_PAY_MASTER_KEY", status_code=303)

    consumer = await session.get(ConsumerApp, consumer_id)
    if consumer is None:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Negocio+no+encontrado", status_code=303)
    if not is_admin and consumer.merchant_id != merchant_id:
        return RedirectResponse("/portal?msg=oauth_err&detail=Sin+permiso+sobre+esta+pagina", status_code=303)

    state = _make_oauth_state(consumer.id, dest, settings)
    redirect_uri = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/oauth/mercadopago/callback"
    params = urlencode({
        "client_id": settings.MP_OAUTH_CLIENT_ID.strip(),
        "response_type": "code",
        "platform_id": "mp",
        "state": state,
        "redirect_uri": redirect_uri,
    })
    return RedirectResponse(f"https://auth.mercadopago.com.pe/authorization?{params}", status_code=302)


@router.get("/oauth/mercadopago/callback", include_in_schema=False)
async def mp_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    verified = _verify_oauth_state(state or "", settings) if state else None
    base_dest = "/portal" if (verified and verified[1] == "portal") else "/admin"

    if error:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail={html.escape(error)}", status_code=303)
    if not code or not verified:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Estado+OAuth+invalido+o+expirado", status_code=303)

    consumer_id, dest = verified
    base_dest = "/portal" if dest == "portal" else "/admin"

    consumer = await session.get(ConsumerApp, consumer_id)
    if consumer is None:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Negocio+no+encontrado", status_code=303)

    redirect_uri = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/oauth/mercadopago/callback"
    http: httpx.AsyncClient = _state(request).http
    try:
        resp = await http.post(
            f"{settings.MP_API_BASE.rstrip('/')}/oauth/token",
            json={
                "client_secret": settings.MP_OAUTH_CLIENT_SECRET.strip(),
                "client_id": settings.MP_OAUTH_CLIENT_ID.strip(),
                "grant_type": "authorization_code",
                "code": code.strip(),
                "redirect_uri": redirect_uri,
            },
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
    except httpx.HTTPError as exc:
        _logger.warning("Mercado Pago OAuth token exchange failed: %s", exc)
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Error+de+red+con+Mercado+Pago", status_code=303)

    if resp.status_code >= 400:
        _logger.warning("Mercado Pago OAuth HTTP %s: %s", resp.status_code, resp.text[:300])
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Mercado+Pago+rechazo+HTTP+{resp.status_code}", status_code=303)

    token_data = resp.json()
    access_token = str(token_data.get("access_token") or "").strip()
    refresh_token = str(token_data.get("refresh_token") or "").strip()
    public_key = str(token_data.get("public_key") or "").strip()
    user_id = str(token_data.get("user_id") or "").strip()
    live_mode = bool(token_data.get("live_mode", True))
    expires_in = int(token_data.get("expires_in") or 15552000)

    if not access_token:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail=Respuesta+OAuth+sin+access_token", status_code=303)

    try:
        access_enc = encrypt_secret(access_token, settings.SOFIA_PAY_MASTER_KEY)
        refresh_enc = encrypt_secret(refresh_token, settings.SOFIA_PAY_MASTER_KEY) if refresh_token else None
    except CryptoError as exc:
        return RedirectResponse(f"{base_dest}?msg=oauth_err&detail={html.escape(str(exc))}", status_code=303)

    mp_provider = (await session.execute(select(PaymentProvider).where(PaymentProvider.code == "mercadopago"))).scalar_one()
    env_val = "prod" if live_mode else "test"

    account = await session.get(PaymentAccount, consumer.payment_account_id) if consumer.payment_account_id else None
    if account is None or account.is_default:
        account = PaymentAccount(
            provider_id=mp_provider.id,
            environment=env_val,
            label=f"OAuth · {consumer.code}",
            credentials_ref=f"OAUTH_{consumer.code.upper()[:45]}",
            is_default=False,
        )
        session.add(account)
        await session.flush()

    account.environment = env_val
    account.oauth_access_token_enc = access_enc
    account.oauth_refresh_token_enc = refresh_enc
    account.oauth_public_key = public_key or None
    account.oauth_user_id = user_id or None
    account.oauth_live_mode = live_mode
    account.oauth_expires_at = utcnow() + timedelta(seconds=expires_in)
    consumer.payment_account_id = account.id

    await services.audit(
        session,
        f"merchant:{consumer.merchant_id}" if dest == "portal" and consumer.merchant_id else "admin",
        "oauth.mercadopago.connected",
        "consumer_app",
        consumer.id,
        after={"payment_account_id": account.id, "oauth_user_id": user_id, "live_mode": live_mode},
    )
    await session.commit()
    return RedirectResponse(f"{base_dest}?msg=oauth_ok&code={html.escape(consumer.code)}", status_code=303)
