"""Portal multi-cliente de SOFIA PAY (https://sofiapay.app/portal).

Cada comercio inicia sesión con su propio correo y contraseña (scrypt) y administra
únicamente sus páginas/apps configuradas (consumer_apps), sus API Keys, su conexión
OAuth con Mercado Pago (dinero directo a su banco) y el seguimiento de sus ventas.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import html
import io
import re
import secrets
import time
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import services
from app.brand import sofia_pay_logo_html
from app.config import Settings
from app.crypto import encrypt_secret
from app.models import ConsumerApp, Merchant, PaymentAccount, PaymentOrder, Transaction

router = APIRouter()

MERCHANT_COOKIE = "sp_merchant"
SESSION_TTL_SECONDS = 12 * 3600
_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _state(request: Request):
    return request.app.state


async def _get_session(request: Request):
    async with _state(request).db.sessionmaker() as session:
        yield session


def _signing_key(settings: Settings) -> str:
    return (settings.SOFIA_PAY_MASTER_KEY or "").strip()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = (stored or "").split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk, expected)


def _sign(payload: str, key: str) -> str:
    return hmac.new(key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _make_merchant_cookie(merchant_id: str, settings: Settings) -> str:
    ts = str(int(time.time()))
    nonce = secrets.token_hex(8)
    body = f"m.{merchant_id}.{ts}.{nonce}"
    return f"{body}.{_sign(body, _signing_key(settings))}"


def current_merchant_id(request: Request, settings: Settings) -> str | None:
    key = _signing_key(settings)
    if len(key) < 16:
        return None
    raw = request.cookies.get(MERCHANT_COOKIE) or ""
    parts = raw.split(".")
    if len(parts) != 5 or parts[0] != "m":
        return None
    _, merchant_id, ts_str, nonce, sig = parts
    try:
        ts = int(ts_str)
    except ValueError:
        return None
    if abs(int(time.time()) - ts) > SESSION_TTL_SECONDS:
        return None
    expected = _sign(f"m.{merchant_id}.{ts_str}.{nonce}", key)
    if not hmac.compare_digest(expected, sig):
        return None
    return merchant_id


async def _require_merchant(request: Request, session: AsyncSession, settings: Settings) -> Merchant | None:
    mid = current_merchant_id(request, settings)
    if not mid:
        return None
    m = await session.get(Merchant, mid)
    if m is None or not m.is_active:
        return None
    return m


def _portal_disabled_page() -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang='es'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>SOFIA PAY · Portal</title><style>body{font-family:Inter,system-ui,sans-serif;background:#F1F5F9;display:flex;"
        "min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}main{background:#fff;border:1px solid #E2E8F0;"
        "border-radius:14px;padding:30px;max-width:460px}</style></head><body><main><h1 style='margin-top:0;font-size:19px'>"
        "Portal de Clientes en configuración</h1><p>Configura <code>SOFIA_PAY_MASTER_KEY</code> en <code>/etc/sofia/pay.env</code>.</p>"
        "<p><a href='/' style='color:#2563EB;font-weight:600;text-decoration:none'>← Volver</a></p></main></body></html>",
        status_code=503,
    )


def _auth_card(title: str, subtitle: str, form_html: str, footer_html: str, error: str = "") -> HTMLResponse:
    err_html = f'<div class="err">{html.escape(error)}</div>' if error else ""
    body = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SOFIA PAY · {html.escape(title)}</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
      body{{font-family:'Inter',system-ui,sans-serif;background:#F1F5F9;color:#0F172A;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:16px}}
      .card{{background:#fff;border:1px solid #E2E8F0;border-radius:16px;padding:32px;width:100%;max-width:420px;box-shadow:0 10px 28px -12px rgba(15,23,42,.12)}}
      .brand{{display:flex;justify-content:center;align-items:center;text-decoration:none;margin:0 auto 20px;}}
      h1{{font-size:20px;margin:0 0 6px;color:#0B2545;text-align:center}} p{{font-size:13.5px;color:#64748B;margin:0 0 22px;line-height:1.5;text-align:center}}
      label{{display:block;font-size:13px;font-weight:500;margin-bottom:5px;color:#334155}}
      input{{width:100%;box-sizing:border-box;padding:11px 13px;border:1px solid #CBD5E1;border-radius:10px;font-size:14px;margin-bottom:14px;font-family:inherit}}
      button{{width:100%;padding:12px;border:none;border-radius:10px;background:#2563EB;color:#fff;font-size:14.5px;font-weight:600;cursor:pointer}}
      button:hover{{background:#1D4ED8}} .err{{background:#FEF2F2;border:1px solid #FECACA;color:#DC2626;padding:10px 12px;border-radius:8px;font-size:13px;margin-bottom:14px}}
      .foot{{margin-top:18px;text-align:center;font-size:13px;color:#64748B}} .foot a{{color:#2563EB;font-weight:600;text-decoration:none}}
    </style></head><body><div class="card">
      <a class="brand" href="/">{sofia_pay_logo_html(40)}</a>
      <h1>{html.escape(title)}</h1>
      <p>{html.escape(subtitle)}</p>
      {err_html}
      {form_html}
      <div class="foot">{footer_html}</div>
    </div></body></html>"""
    return HTMLResponse(body)


@router.get("/portal/register", response_class=HTMLResponse, include_in_schema=False)
async def portal_register_get(request: Request):
    settings: Settings = _state(request).settings
    if len(_signing_key(settings)) < 16:
        return _portal_disabled_page()
    if current_merchant_id(request, settings):
        return RedirectResponse("/portal", status_code=303)
    return _auth_card(
        "Crea tu cuenta de comercio",
        "Administra tus páginas web, conecta tu cuenta de Mercado Pago en 1 clic y sigue tus cobros en tiempo real.",
        """<form method="post" action="/portal/register">
          <label for="bname">Nombre de tu negocio</label>
          <input id="bname" name="business_name" placeholder="Ej. Boutique Andes S.A.C." required maxlength="120">
          <label for="email">Correo electrónico</label>
          <input id="email" name="email" type="email" placeholder="gerencia@tunegocio.pe" required autocomplete="email">
          <label for="pw">Contraseña (mínimo 10 caracteres)</label>
          <input id="pw" name="password" type="password" required minlength="10" autocomplete="new-password">
          <button type="submit">Crear cuenta gratis</button>
        </form>""",
        '¿Ya tienes cuenta? <a href="/portal/login">Inicia sesión</a>',
    )


@router.post("/portal/register", response_class=HTMLResponse, include_in_schema=False)
async def portal_register_post(
    request: Request,
    business_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if len(_signing_key(settings)) < 16:
        return _portal_disabled_page()

    clean_name = business_name.strip()[:120]
    clean_email = email.strip().lower()
    if len(clean_name) < 2:
        return _auth_card("Crea tu cuenta de comercio", "", "", '<a href="/portal/register">Intentar de nuevo</a>', "Ingresa el nombre de tu negocio.")
    if not _EMAIL_RE.match(clean_email):
        return _auth_card("Crea tu cuenta de comercio", "", "", '<a href="/portal/register">Intentar de nuevo</a>', "Ingresa un correo válido.")
    if len(password) < 10:
        return _auth_card("Crea tu cuenta de comercio", "", "", '<a href="/portal/register">Intentar de nuevo</a>', "La contraseña debe tener al menos 10 caracteres.")

    exists = (await session.execute(select(Merchant).where(Merchant.email == clean_email))).scalar_one_or_none()
    if exists:
        return _auth_card(
            "Crea tu cuenta de comercio",
            "Este correo ya tiene una cuenta registrada.",
            '<a href="/portal/login" style="display:block;text-align:center;background:#2563EB;color:#fff;padding:12px;border-radius:10px;text-decoration:none;font-weight:600">Ir a iniciar sesión</a>',
            '<a href="/portal/register">Usar otro correo</a>',
            "Ya existe una cuenta con ese correo electrónico.",
        )

    merchant = Merchant(
        email=clean_email,
        business_name=clean_name,
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(merchant)
    await session.flush()
    await services.audit(session, f"merchant:{merchant.id}", "merchant.registered", "merchant", merchant.id, after={"email": clean_email})
    await session.commit()

    resp = RedirectResponse("/portal?msg=welcome", status_code=303)
    resp.set_cookie(
        MERCHANT_COOKIE,
        _make_merchant_cookie(merchant.id, settings),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=settings.PUBLIC_BASE_URL.startswith("https://"),
        samesite="lax",
    )
    return resp


@router.get("/portal/login", response_class=HTMLResponse, include_in_schema=False)
async def portal_login_get(request: Request):
    settings: Settings = _state(request).settings
    if len(_signing_key(settings)) < 16:
        return _portal_disabled_page()
    if current_merchant_id(request, settings):
        return RedirectResponse("/portal", status_code=303)
    return _auth_card(
        "Portal de Clientes",
        "Inicia sesión para administrar tus páginas web, llaves API y seguimiento de cobros.",
        """<form method="post" action="/portal/login">
          <label for="email">Correo electrónico</label>
          <input id="email" name="email" type="email" required autofocus autocomplete="email">
          <label for="pw">Contraseña</label>
          <input id="pw" name="password" type="password" required autocomplete="current-password">
          <button type="submit">Ingresar a mi consola</button>
        </form>""",
        '¿Nuevo en SOFIA PAY? <a href="/portal/register">Crea tu cuenta de comercio</a>',
    )


@router.post("/portal/login", response_class=HTMLResponse, include_in_schema=False)
async def portal_login_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    if len(_signing_key(settings)) < 16:
        return _portal_disabled_page()

    clean_email = email.strip().lower()
    merchant = (await session.execute(select(Merchant).where(Merchant.email == clean_email))).scalar_one_or_none()
    if merchant is None or not merchant.is_active or not verify_password(password, merchant.password_hash):
        return _auth_card(
            "Portal de Clientes",
            "Inicia sesión para administrar tus páginas web, llaves API y seguimiento de cobros.",
            """<form method="post" action="/portal/login">
              <label for="email">Correo electrónico</label>
              <input id="email" name="email" type="email" required autocomplete="email">
              <label for="pw">Contraseña</label>
              <input id="pw" name="password" type="password" required autocomplete="current-password">
              <button type="submit">Ingresar a mi consola</button>
            </form>""",
            '¿Nuevo en SOFIA PAY? <a href="/portal/register">Crea tu cuenta de comercio</a>',
            "Correo o contraseña incorrectos.",
        )

    resp = RedirectResponse("/portal", status_code=303)
    resp.set_cookie(
        MERCHANT_COOKIE,
        _make_merchant_cookie(merchant.id, settings),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=settings.PUBLIC_BASE_URL.startswith("https://"),
        samesite="lax",
    )
    return resp


@router.post("/portal/logout", include_in_schema=False)
async def portal_logout():
    resp = RedirectResponse("/portal/login", status_code=303)
    resp.delete_cookie(MERCHANT_COOKIE)
    return resp


@router.get("/portal", response_class=HTMLResponse, include_in_schema=False)
async def portal_dashboard(request: Request, session: AsyncSession = Depends(_get_session)):
    settings: Settings = _state(request).settings
    if len(_signing_key(settings)) < 16:
        return _portal_disabled_page()
    merchant = await _require_merchant(request, session, settings)
    if merchant is None:
        return RedirectResponse("/portal/login", status_code=303)

    apps = (
        await session.execute(
            select(ConsumerApp).where(ConsumerApp.merchant_id == merchant.id).order_by(ConsumerApp.created_at.desc())
        )
    ).scalars().all()
    app_ids = [a.id for a in apps]
    account_ids = [a.payment_account_id for a in apps if a.payment_account_id]
    accounts = (
        {
            acc.id: acc
            for acc in (await session.execute(select(PaymentAccount).where(PaymentAccount.id.in_(account_ids)))).scalars().all()
        }
        if account_ids
        else {}
    )
    orders = (
        (
            await session.execute(
                select(PaymentOrder)
                .where(PaymentOrder.consumer_app_id.in_(app_ids))
                .order_by(PaymentOrder.created_at.desc())
                .limit(30)
            )
        ).scalars().all()
        if app_ids
        else []
    )

    approved_total = sum((o.amount for o in orders if o.status == "approved"), Decimal("0.00"))
    approved_count = sum(1 for o in orders if o.status == "approved")
    oauth_ready = bool(settings.MP_OAUTH_CLIENT_ID.strip() and settings.MP_OAUTH_CLIENT_SECRET.strip())

    msg = request.query_params.get("msg") or ""
    msg_code = html.escape(request.query_params.get("code") or "")
    banner = ""
    if msg == "welcome":
        banner = '<div class="banner ok">¡Bienvenido a tu consola SOFIA PAY! Registra tu primera página web y conecta tu cuenta de Mercado Pago en 1 clic.</div>'
    elif msg == "oauth_ok":
        banner = f'<div class="banner ok">Cuenta de Mercado Pago conectada para <strong>{msg_code}</strong>. Tus cobros irán directo a tu banco.</div>'
    elif msg == "oauth_err":
        detail = html.escape(request.query_params.get("detail") or "No se pudo conectar Mercado Pago.")
        banner = f'<div class="banner err">Error OAuth: {detail}</div>'
    elif msg == "updated":
        banner = '<div class="banner ok">Configuración de tu página web actualizada correctamente.</div>'
    elif msg == "err":
        detail = html.escape(request.query_params.get("detail") or "Revisa los datos ingresados.")
        banner = f'<div class="banner err">{detail}</div>'

    app_cards = []
    for a in apps:
        acc = accounts.get(a.payment_account_id) if a.payment_account_id else None
        if acc and acc.oauth_access_token_enc:
            env_lbl = "Producción" if acc.environment == "prod" else "Pruebas"
            mp_badge = f'<span class="pill pill-ok">Mercado Pago conectado ({env_lbl})</span>'
            mp_btn_txt = "Reconectar Mercado Pago"
        else:
            mp_badge = '<span class="pill pill-warn">Pendiente conectar Mercado Pago</span>'
            mp_btn_txt = "Conectar con Mercado Pago"

        oauth_link = (
            f'<a class="btn-mp" href="/oauth/mercadopago/connect?consumer_id={html.escape(a.id, quote=True)}&next=portal">{mp_btn_txt}</a>'
            if oauth_ready
            else '<span class="sub">OAuth pendiente de activación</span>'
        )
        hosts_csv = html.escape(", ".join(a.allowed_return_hosts or []), quote=True)
        app_cards.append(
            f"""<div class="site-box">
              <div class="site-head">
                <div>
                  <strong style="font-size:15px">{html.escape(a.code)}</strong>
                  <span class="sub" style="margin-left:8px">API Key ID: <code>spk_{html.escape(a.api_key_id)}_...</code></span>
                </div>
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">{mp_badge} {oauth_link}</div>
              </div>
              <form class="site-form" method="post" action="/portal/apps/{html.escape(a.id, quote=True)}/update">
                <div>
                  <label>Webhook URL (HTTPS)</label>
                  <input name="webhook_url" type="url" value="{html.escape(a.webhook_url, quote=True)}" required>
                </div>
                <div>
                  <label>Dominios permitidos (coma)</label>
                  <input name="allowed_hosts" value="{hosts_csv}" required>
                </div>
                <div style="display:flex;gap:8px;align-items:flex-end">
                  <button class="btn-outline" type="submit">Guardar cambios</button>
                </div>
              </form>
              <form method="post" action="/portal/apps/{html.escape(a.id, quote=True)}/rotate" style="margin-top:8px" onsubmit="return confirm('¿Rotar la API Key de {html.escape(a.code)}? La clave anterior dejará de funcionar de inmediato.');">
                <button class="btn-link" type="submit">Rotar API Key</button>
              </form>
            </div>"""
        )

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
            f"<td>{html.escape(o.concept)}</td>"
            f"<td class='num'><strong>S/ {o.amount:.2f}</strong></td>"
            f"<td class='num sub'>{mp_fee_txt}</td>"
            f"<td class='num' style='color:#2563EB;font-weight:600'>{app_fee_txt}</td>"
            f"<td class='num' style='color:#059669;font-weight:600'>{net_txt}</td>"
            f"<td><span class='pill {st_cls}'>{html.escape(o.status)}</span></td>"
            f"<td class='sub'>{created_txt}</td>"
            f"</tr>"
        )

    page = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <title>SOFIA PAY · Mi Consola ({html.escape(merchant.business_name)})</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{ --bg:#F8FAFC; --surface:#fff; --ink:#0F172A; --muted:#64748B; --border:#E2E8F0; --primary:#2563EB; --navy:#0B2545; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font-family:'Inter',system-ui,sans-serif; background:var(--bg); color:var(--ink); }}
    header {{ background:#fff; border-bottom:1px solid var(--border); padding:14px 24px; display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap; }}
    .brand {{ font-size:18px; font-weight:700; color:var(--navy); text-decoration:none; }}
    .brand span {{ color:var(--primary); }}
    .nav-r {{ display:flex; align-items:center; gap:14px; flex-wrap:wrap; }}
    .nav-link {{ font-size:13px; font-weight:500; color:var(--muted); text-decoration:none; }}
    .nav-link:hover {{ color:var(--ink); }}
    .wrap {{ max-width:1100px; margin:24px auto; padding:0 18px 56px; display:flex; flex-direction:column; gap:20px; }}
    .banner {{ padding:13px 16px; border-radius:10px; font-size:13.5px; }}
    .banner.ok {{ background:#ECFDF5; border:1px solid #A7F3D0; color:#065F46; }}
    .banner.err {{ background:#FEF2F2; border:1px solid #FECACA; color:#991B1B; }}
    .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:14px; }}
    .kpi {{ background:#fff; border:1px solid var(--border); border-radius:14px; padding:18px 20px; }}
    .kpi-k {{ font-size:12px; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }}
    .kpi-v {{ font-size:24px; font-weight:700; color:var(--navy); margin-top:6px; font-variant-numeric:tabular-nums; }}
    .card {{ background:#fff; border:1px solid var(--border); border-radius:14px; padding:22px 24px; }}
    .card h2 {{ font-size:16px; margin:0 0 4px; color:var(--navy); }}
    .card-sub {{ font-size:13px; color:var(--muted); margin:0 0 16px; }}
    .grid-form {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; align-items:end; }}
    label {{ display:block; font-size:12px; font-weight:500; color:#334155; margin-bottom:4px; }}
    input {{ width:100%; padding:10px 12px; border:1px solid #CBD5E1; border-radius:9px; font-size:13.5px; font-family:inherit; }}
    .btn-primary {{ background:var(--primary); color:#fff; border:none; border-radius:9px; padding:10px 16px; font-size:13.5px; font-weight:600; cursor:pointer; }}
    .btn-primary:hover {{ background:#1D4ED8; }}
    .btn-outline {{ background:#fff; color:var(--ink); border:1px solid #CBD5E1; border-radius:8px; padding:9px 14px; font-size:13px; font-weight:600; cursor:pointer; white-space:nowrap; }}
    .btn-outline:hover {{ background:#F8FAFC; }}
    .btn-mp {{ display:inline-block; background:#009EE3; color:#fff; text-decoration:none; border-radius:8px; padding:7px 13px; font-size:12.5px; font-weight:600; white-space:nowrap; }}
    .btn-mp:hover {{ background:#007EB5; }}
    .btn-link {{ background:none; border:none; padding:0; color:#DC2626; font-size:12px; font-weight:600; cursor:pointer; }}
    .site-box {{ border:1px solid var(--border); border-radius:12px; padding:16px 18px; margin-bottom:12px; background:#FAFAF9; }}
    .site-head {{ display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-bottom:12px; }}
    .site-form {{ display:grid; grid-template-columns:1fr 1fr auto; gap:10px; align-items:end; }}
    @media (max-width:760px) {{ .site-form {{ grid-template-columns:1fr; }} }}
    .table-wrap {{ overflow-x:auto; }}
    table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
    th {{ text-align:left; font-size:11.5px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); padding:10px 12px; border-bottom:1px solid var(--border); }}
    td {{ padding:12px; border-bottom:1px solid #F1F5F9; }}
    .sub {{ font-size:12px; color:var(--muted); }}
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
    <a class="brand" href="/portal" style="display:inline-flex;align-items:center;gap:12px;">{sofia_pay_logo_html(34)} <span style="font-size:14px;font-weight:600;color:#475569;border-left:1px solid #E2E8F0;padding-left:12px;">{html.escape(merchant.business_name)}</span></a>
    <div class="nav-r">
      <a class="nav-link" href="/docs">Documentación API</a>
      <span class="sub">{html.escape(merchant.email)}</span>
      <form method="post" action="/portal/logout" style="margin:0">
        <button class="btn-outline" type="submit">Cerrar sesión</button>
      </form>
    </div>
  </header>

  <div class="wrap">
    {banner}

    <div class="kpis">
      <div class="kpi"><div class="kpi-k">Páginas configuradas</div><div class="kpi-v">{len(apps)}</div></div>
      <div class="kpi"><div class="kpi-k">Cobros aprobados (recientes)</div><div class="kpi-v">{approved_count}</div></div>
      <div class="kpi"><div class="kpi-k">Monto aprobado</div><div class="kpi-v">S/ {approved_total:.2f}</div></div>
    </div>

    <section class="card">
      <h2>Agregar nueva página web / aplicación</h2>
      <p class="card-sub">Configura cuántas páginas o tiendas necesites y conecta cada una con tu cuenta de Mercado Pago.</p>
      <form class="grid-form" method="post" action="/portal/apps">
        <div>
          <label for="p-code">Nombre corto (slug)</label>
          <input id="p-code" name="code" placeholder="ej. tienda-principal" required pattern="[a-z0-9][a-z0-9_-]{{1,38}}">
        </div>
        <div>
          <label for="p-wh">Webhook URL (HTTPS)</label>
          <input id="p-wh" name="webhook_url" type="url" placeholder="https://mitienda.pe/sofia-pay/events" required>
        </div>
        <div>
          <label for="p-hosts">Dominios permitidos (separados por coma)</label>
          <input id="p-hosts" name="allowed_hosts" placeholder="mitienda.pe, www.mitienda.pe" required>
        </div>
        <div>
          <button class="btn-primary" type="submit" style="width:100%">+ Agregar página</button>
        </div>
      </form>
    </section>

    <section class="card">
      <h2>Mis páginas configuradas ({len(apps)})</h2>
      <p class="card-sub">Edita tus webhooks, dominios permitidos, rota llaves o conecta tu cuenta de Mercado Pago en 1 clic.</p>
      {''.join(app_cards) or '<p class="sub">Todavía no has configurado ninguna página web. Crea la primera arriba.</p>'}
    </section>

    <section class="card">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px">
        <div>
          <h2>Seguimiento de cobros ({len(orders)})</h2>
          <p class="card-sub" style="margin-bottom:0">Solo ves los pagos generados por tus propias páginas configuradas.</p>
        </div>
        <a class="btn-outline" href="/portal/orders.csv" style="text-decoration:none">Exportar CSV</a>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Orden</th><th>Concepto</th><th>Cobrado</th><th>Tarifa MP</th><th>SOFIA PAY</th><th>Neto recibido</th><th>Estado</th><th>Fecha (UTC)</th></tr></thead>
          <tbody>{''.join(order_rows) or '<tr><td colspan="8" class="sub">Aún no hay cobros registrados en tus páginas.</td></tr>'}</tbody>
        </table>
      </div>
    </section>
  </div>
</body>
</html>"""
    return HTMLResponse(page)


def _credentials_once_page(title: str, public_url: str, api_key: str, events_secret: str | None, connect_url: str) -> HTMLResponse:
    ev_block = (
        f'<label>SOFIA_PAY_EVENTS_SECRET</label><div class="box">{html.escape(events_secret)}</div>'
        if events_secret
        else ""
    )
    body = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SOFIA PAY · Credenciales</title>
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
      <h1 style="margin:0 0 6px;font-size:20px">{html.escape(title)}</h1>
      <div class="warn"><strong>Copia estas credenciales ahora:</strong> por seguridad no se volverán a mostrar.</div>
      <label>SOFIA_PAY_URL</label><div class="box">{html.escape(public_url)}</div>
      <label>SOFIA_PAY_API_KEY</label><div class="box">{html.escape(api_key)}</div>
      {ev_block}
      <div class="actions">
        <a class="mp" href="{connect_url}">Conectar con Mercado Pago (OAuth) →</a>
        <a class="back" href="/portal">Volver a mi consola</a>
      </div>
    </div></body></html>"""
    return HTMLResponse(body)


@router.post("/portal/apps", response_class=HTMLResponse, include_in_schema=False)
async def portal_create_app(
    request: Request,
    code: str = Form(...),
    webhook_url: str = Form(...),
    allowed_hosts: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    merchant = await _require_merchant(request, session, settings)
    if merchant is None:
        return RedirectResponse("/portal/login", status_code=303)

    clean_code = code.strip().lower()
    if not _CODE_RE.match(clean_code):
        return RedirectResponse("/portal?msg=err&detail=Nombre+corto+invalido+(solo+minusculas,+numeros+y+guiones)", status_code=303)
    clean_wh = webhook_url.strip()
    if not clean_wh.startswith("https://"):
        return RedirectResponse("/portal?msg=err&detail=Webhook+URL+debe+usar+https://", status_code=303)
    hosts = [h.strip().lower() for h in allowed_hosts.split(",") if h.strip()]
    if not hosts:
        return RedirectResponse("/portal?msg=err&detail=Ingresa+al+menos+un+dominio+permitido", status_code=303)

    exists = (await session.execute(select(ConsumerApp).where(ConsumerApp.code == clean_code))).scalar_one_or_none()
    if exists:
        return RedirectResponse("/portal?msg=err&detail=Ese+nombre+corto+ya+esta+en+uso.+Elige+otro.", status_code=303)

    key_id = secrets.token_hex(6)
    raw_secret = secrets.token_urlsafe(32)
    api_key = f"spk_{key_id}_{raw_secret}"
    api_key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    events_secret = secrets.token_hex(32)
    events_secret_enc = encrypt_secret(events_secret, settings.SOFIA_PAY_MASTER_KEY)

    app_row = ConsumerApp(
        code=clean_code,
        merchant_id=merchant.id,
        api_key_id=key_id,
        api_key_hash=api_key_hash,
        webhook_url=clean_wh,
        webhook_secret_ref=f"{clean_code.upper().replace('-', '_')}_EVENTS_SECRET",
        webhook_secret_enc=events_secret_enc,
        allowed_return_hosts=hosts,
        scopes=["orders:write", "refunds:write"],
        is_active=True,
    )
    session.add(app_row)
    await session.flush()
    await services.audit(session, f"merchant:{merchant.id}", "consumer.created", "consumer_app", app_row.id, after={"code": clean_code})
    await session.commit()

    connect_url = f"/oauth/mercadopago/connect?consumer_id={html.escape(app_row.id, quote=True)}&next=portal"
    return _credentials_once_page(
        f"Página «{clean_code}» configurada",
        settings.PUBLIC_BASE_URL.rstrip("/"),
        api_key,
        events_secret,
        connect_url,
    )


@router.post("/portal/apps/{app_id}/update", include_in_schema=False)
async def portal_update_app(
    app_id: str,
    request: Request,
    webhook_url: str = Form(...),
    allowed_hosts: str = Form(...),
    session: AsyncSession = Depends(_get_session),
):
    settings: Settings = _state(request).settings
    merchant = await _require_merchant(request, session, settings)
    if merchant is None:
        return RedirectResponse("/portal/login", status_code=303)

    app_row = (
        await session.execute(
            select(ConsumerApp).where(ConsumerApp.id == app_id, ConsumerApp.merchant_id == merchant.id)
        )
    ).scalar_one_or_none()
    if app_row is None:
        return RedirectResponse("/portal?msg=err&detail=Pagina+no+encontrada", status_code=303)

    clean_wh = webhook_url.strip()
    if not clean_wh.startswith("https://"):
        return RedirectResponse("/portal?msg=err&detail=Webhook+URL+debe+usar+https://", status_code=303)
    hosts = [h.strip().lower() for h in allowed_hosts.split(",") if h.strip()]
    if not hosts:
        return RedirectResponse("/portal?msg=err&detail=Ingresa+al+menos+un+dominio+permitido", status_code=303)

    app_row.webhook_url = clean_wh
    app_row.allowed_return_hosts = hosts
    await services.audit(session, f"merchant:{merchant.id}", "consumer.updated", "consumer_app", app_row.id, after={"hosts": hosts})
    await session.commit()
    return RedirectResponse("/portal?msg=updated", status_code=303)


@router.post("/portal/apps/{app_id}/rotate", response_class=HTMLResponse, include_in_schema=False)
async def portal_rotate_key(app_id: str, request: Request, session: AsyncSession = Depends(_get_session)):
    settings: Settings = _state(request).settings
    merchant = await _require_merchant(request, session, settings)
    if merchant is None:
        return RedirectResponse("/portal/login", status_code=303)

    app_row = (
        await session.execute(
            select(ConsumerApp).where(ConsumerApp.id == app_id, ConsumerApp.merchant_id == merchant.id)
        )
    ).scalar_one_or_none()
    if app_row is None:
        return RedirectResponse("/portal?msg=err&detail=Pagina+no+encontrada", status_code=303)

    key_id = secrets.token_hex(6)
    raw_secret = secrets.token_urlsafe(32)
    api_key = f"spk_{key_id}_{raw_secret}"
    app_row.api_key_id = key_id
    app_row.api_key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    await services.audit(session, f"merchant:{merchant.id}", "consumer.key_rotated", "consumer_app", app_row.id)
    await session.commit()

    connect_url = f"/oauth/mercadopago/connect?consumer_id={html.escape(app_row.id, quote=True)}&next=portal"
    return _credentials_once_page(
        f"Nueva API Key para «{app_row.code}»",
        settings.PUBLIC_BASE_URL.rstrip("/"),
        api_key,
        None,
        connect_url,
    )


@router.get("/portal/orders.csv", include_in_schema=False)
async def portal_export_csv(request: Request, session: AsyncSession = Depends(_get_session)):
    settings: Settings = _state(request).settings
    merchant = await _require_merchant(request, session, settings)
    if merchant is None:
        return RedirectResponse("/portal/login", status_code=303)

    app_ids = (
        await session.execute(select(ConsumerApp.id).where(ConsumerApp.merchant_id == merchant.id))
    ).scalars().all()
    orders = (
        (
            await session.execute(
                select(PaymentOrder)
                .where(PaymentOrder.consumer_app_id.in_(app_ids))
                .order_by(PaymentOrder.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
        if app_ids
        else []
    )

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

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["order_id", "consumer_order_ref", "concept", "currency", "amount", "mp_fee", "sofia_pay_fee", "net_received", "status", "created_at"])
    for o in orders:
        tx = tx_by_order.get(o.id)
        writer.writerow([
            o.id,
            o.consumer_order_ref,
            o.concept,
            o.currency,
            f"{o.amount:.2f}",
            f"{tx.mp_fee_amount:.2f}" if (tx and tx.mp_fee_amount is not None) else "",
            f"{tx.application_fee_amount:.2f}" if (tx and tx.application_fee_amount is not None) else "",
            f"{tx.net_amount:.2f}" if (tx and tx.net_amount is not None) else "",
            o.status,
            o.created_at.isoformat() if o.created_at else "",
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="sofiapay-ordenes.csv"'},
    )
