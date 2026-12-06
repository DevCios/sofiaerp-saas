"""Checkout hospedado de SOFIA PAY (https://sofiapay.app/pagar/{order_id}).

Layout fintech de 2 columnas estilo Stripe Checkout:
- Columna izquierda: identidad SOFIA PAY · Pago Seguro, comercio, monto destacado,
  resumen del pedido y bloque de confianza (PCI-DSS, cifrado TLS, compra protegida).
- Columna derecha: selector segmentado de 3 métodos (Tarjeta abierta de inmediato,
  Yape instantáneo con OTP, y PagoEfectivo / Bancos / Mercado Pago Wallet) +
  Status Screen Brick para códigos CIP sin salir de sofiapay.app.
"""
from __future__ import annotations

import base64
import html
import json
from functools import lru_cache
from pathlib import Path

from app.models import PaymentOrder


@lru_cache(maxsize=1)
def _yape_logo_data_uri() -> str:
    path = Path(__file__).resolve().parent / "assets" / "yape_logo.png"
    if not path.is_file():
        return ""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def render_checkout_page(
    order: PaymentOrder,
    public_key: str,
    environment: str,
    preference_id: str | None = None,
) -> str:
    """Devuelve el HTML del checkout hospedado de SOFIA PAY."""
    amount_str = f"{order.amount:.2f}"
    currency = (order.currency or "PEN").upper()
    symbol = "S/" if currency == "PEN" else currency
    raw_concept = (order.concept or "Pago en línea").strip()
    if "·" in raw_concept:
        merchant_raw, item_raw = [p.strip() for p in raw_concept.split("·", 1)]
    else:
        merchant_raw = (order.product_code or "SOFIA ERP").replace("-", " ").title()
        item_raw = raw_concept
    merchant_name = html.escape(merchant_raw)
    item_label = html.escape(item_raw)
    back_url = html.escape(order.return_url or "https://sofiaerp.com", quote=True)
    is_test = environment != "prod"
    payer_email_val = html.escape(order.payer_email or "", quote=True)
    yape_uri = _yape_logo_data_uri()
    yape_tile_icon = (
        f'<img src="{yape_uri}" alt="Yape" width="32" height="32" style="width:32px;height:32px;border-radius:8px;display:block;object-fit:cover;">'
        if yape_uri
        else '<span class="sp-tile-icon sp-icon-yape" aria-hidden="true">Y</span>'
    )
    yape_mini_icon = (
        f'<img src="{yape_uri}" alt="" width="24" height="24" style="width:24px;height:24px;border-radius:6px;flex-shrink:0;object-fit:cover;">'
        if yape_uri
        else ""
    )

    config_json = json.dumps({
        "publicKey": public_key,
        "amount": float(order.amount),
        "orderId": order.id,
        "payerEmail": order.payer_email or "",
        "preferenceId": preference_id or "",
        "processUrl": f"/pagar/{order.id}/process",
        "returnUrl": order.return_url,
        "amountLabel": f"{symbol} {amount_str}",
        "isTest": is_test,
    })

    test_banner = (
        '<div class="sp-test-banner" role="status">'
        'Modo de pruebas — usa tarjetas o cuentas de prueba de Mercado Pago (sin cobro real)'
        '</div>'
        if is_test
        else ""
    )

    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <title>SOFIA PAY · Pago Seguro</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <script src="https://sdk.mercadopago.com/js/v2"></script>
  <style>
    :root {{
      --sp-bg: #F1F5F9;
      --sp-left: #F8FAFC;
      --sp-surface: #FFFFFF;
      --sp-ink: #0F172A;
      --sp-ink-2: #334155;
      --sp-muted: #64748B;
      --sp-border: #E2E8F0;
      --sp-primary: #2563EB;
      --sp-primary-hover: #1D4ED8;
      --sp-navy: #0B2545;
      --sp-ok: #059669;
      --sp-err: #DC2626;
      --sp-yape: #742284;
      --sp-yape-hover: #5E1B6B;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      min-height: 100%;
      width: 100%;
      overflow-x: hidden;
      font-family: 'Inter', system-ui, -apple-system, sans-serif;
      background: var(--sp-bg);
      color: var(--sp-ink);
      -webkit-font-smoothing: antialiased;
    }}
    .sp-test-banner {{
      width: 100%;
      background: #FEF3C7;
      color: #92400E;
      border-bottom: 1px solid #FDE68A;
      text-align: center;
      font-size: 12px;
      font-weight: 500;
      padding: 7px 14px;
    }}
    .sp-page {{
      min-height: calc(100vh - 34px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 28px 20px 44px;
    }}
    .sp-shell {{
      width: 100%;
      max-width: 940px;
      background: var(--sp-surface);
      border: 1px solid var(--sp-border);
      border-radius: 18px;
      overflow: hidden;
      display: grid;
      grid-template-columns: minmax(310px, 370px) minmax(0, 1fr);
      box-shadow: 0 12px 32px -12px rgba(15, 23, 42, 0.12), 0 2px 6px rgba(15, 23, 42, 0.04);
    }}

    /* --- Columna izquierda: Resumen y Confianza --- */
    .sp-aside {{
      min-width: 0;
      background: var(--sp-left);
      border-right: 1px solid var(--sp-border);
      padding: 34px 30px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 28px;
    }}
    .sp-aside-top {{
      display: flex;
      flex-direction: column;
      align-items: flex-start;
    }}
    .sp-back {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 13px;
      font-weight: 500;
      color: var(--sp-muted);
      text-decoration: none;
      margin-bottom: 22px;
      transition: color 150ms ease;
    }}
    .sp-back:hover {{ color: var(--sp-ink); }}
    .sp-brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 26px;
    }}
    .sp-wordmark {{
      display: flex;
      flex-direction: column;
      line-height: 1.05;
    }}
    .sp-wordmark-main {{
      font-size: 20px;
      font-weight: 700;
      letter-spacing: -0.025em;
      color: var(--sp-navy);
    }}
    .sp-wordmark-main span {{ color: var(--sp-primary); }}
    .sp-wordmark-sub {{
      font-size: 9.5px;
      font-weight: 600;
      letter-spacing: 0.16em;
      color: var(--sp-navy);
      margin-top: 2px;
    }}
    .sp-merchant-tag {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      font-weight: 500;
      color: var(--sp-ink-2);
      margin-bottom: 6px;
    }}
    .sp-verified-dot {{
      width: 15px;
      height: 15px;
      border-radius: 50%;
      background: #DCFCE7;
      color: var(--sp-ok);
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }}
    .sp-total-label {{
      font-size: 12.5px;
      color: var(--sp-muted);
      margin: 0 0 4px;
    }}
    .sp-total-amount {{
      font-size: 36px;
      font-weight: 700;
      letter-spacing: -0.03em;
      color: var(--sp-ink);
      font-variant-numeric: tabular-nums;
      line-height: 1.1;
      margin: 0 0 22px;
    }}
    .sp-summary-box {{
      border-top: 1px solid var(--sp-border);
      border-bottom: 1px solid var(--sp-border);
      padding: 14px 0;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .sp-summary-row {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      font-size: 13.5px;
    }}
    .sp-summary-row-k {{ color: var(--sp-ink-2); }}
    .sp-summary-row-v {{
      font-weight: 600;
      color: var(--sp-ink);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}
    .sp-summary-row-free {{
      font-weight: 600;
      color: var(--sp-ok);
      font-size: 12.5px;
    }}
    .sp-trust-list {{
      list-style: none;
      padding: 0;
      margin: 0;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .sp-trust-item {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      font-size: 12px;
      line-height: 1.45;
      color: var(--sp-muted);
    }}
    .sp-trust-item strong {{
      color: var(--sp-ink-2);
      font-weight: 600;
      display: block;
    }}
    .sp-trust-ico {{
      flex-shrink: 0;
      width: 24px;
      height: 24px;
      border-radius: 7px;
      background: #FFFFFF;
      border: 1px solid var(--sp-border);
      color: var(--sp-navy);
      display: flex;
      align-items: center;
      justify-content: center;
      margin-top: 1px;
    }}
    .sp-brands-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      padding-top: 14px;
      border-top: 1px solid var(--sp-border);
    }}
    .sp-chip {{
      font-size: 11px;
      font-weight: 600;
      color: var(--sp-ink-2);
      background: #FFFFFF;
      border: 1px solid var(--sp-border);
      border-radius: 6px;
      padding: 3px 8px;
      letter-spacing: -0.01em;
    }}

    /* --- Columna derecha: Formulario de pago --- */
    .sp-main {{
      min-width: 0;
      padding: 34px 36px;
      display: flex;
      flex-direction: column;
    }}
    #cardPaymentBrick_container,
    #otherPaymentBrick_container,
    #statusScreenBrick_container {{
      width: 100%;
      max-width: 100%;
      min-width: 0;
    }}
    #cardPaymentBrick_container button[type="submit"],
    #otherPaymentBrick_container button[type="submit"] {{
      width: 100% !important;
    }}
    .sp-main-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 18px;
    }}
    .sp-main-title {{
      font-size: 18px;
      font-weight: 600;
      letter-spacing: -0.015em;
      color: var(--sp-ink);
      margin: 0;
    }}
    .sp-ssl-badge {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 11.5px;
      font-weight: 500;
      color: var(--sp-ok);
      background: #ECFDF5;
      border: 1px solid #D1FAE5;
      border-radius: 999px;
      padding: 3px 10px;
    }}
    .sp-tiles {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin-bottom: 20px;
    }}
    .sp-tile {{
      position: relative;
      appearance: none;
      background: #FFFFFF;
      border: 1.5px solid var(--sp-border);
      border-radius: 11px;
      padding: 12px 10px;
      font-family: inherit;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 6px;
      color: var(--sp-ink);
      transition: border-color 150ms ease, background-color 150ms ease, box-shadow 150ms ease;
    }}
    .sp-tile:hover {{
      border-color: #CBD5E1;
      background: #F8FAFC;
    }}
    .sp-tile[aria-selected="true"] {{
      border-color: var(--sp-primary);
      background: #EFF6FF;
      box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.10);
    }}
    .sp-tile.sp-tile-yape[aria-selected="true"] {{
      border-color: var(--sp-yape);
      background: #FAF5FF;
      box-shadow: 0 0 0 3px rgba(116, 34, 132, 0.10);
    }}
    .sp-tile-icon {{
      width: 32px;
      height: 32px;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 14px;
      font-weight: 700;
    }}
    .sp-icon-card {{ background: #DBEAFE; color: var(--sp-primary); }}
    .sp-icon-yape {{ background: var(--sp-yape); color: #FFFFFF; }}
    .sp-icon-cip {{ background: #ECFDF5; color: var(--sp-ok); }}
    .sp-tile-title {{
      font-size: 13px;
      font-weight: 600;
      line-height: 1.1;
    }}
    .sp-tile-sub {{
      font-size: 11px;
      color: var(--sp-muted);
      line-height: 1.1;
    }}
    .sp-alert {{
      display: none;
      padding: 12px 14px;
      border-radius: 10px;
      font-size: 13px;
      margin-bottom: 16px;
      line-height: 1.45;
    }}
    .sp-alert-error {{
      background: #FEF2F2;
      color: var(--sp-err);
      border: 1px solid #FECACA;
    }}
    .sp-alert-ok {{
      background: #ECFDF5;
      color: #065F46;
      border: 1px solid #A7F3D0;
    }}
    .sp-panel {{ display: none; }}
    .sp-panel.is-active {{ display: block; }}
    .sp-yape-tip {{
      background: #FAF5FF;
      border: 1px solid #E9D5FF;
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 12.5px;
      color: #581C87;
      margin-bottom: 16px;
      line-height: 1.45;
      display: flex;
      align-items: center;
      gap: 10px;
    }}
    .sp-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }}
    .sp-field {{ margin-bottom: 14px; }}
    .sp-field label {{
      display: block;
      font-size: 13px;
      font-weight: 500;
      color: var(--sp-ink-2);
      margin-bottom: 6px;
    }}
    .sp-field input {{
      width: 100%;
      padding: 11px 13px;
      font-size: 14px;
      font-family: inherit;
      color: var(--sp-ink);
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 10px;
      outline: none;
      transition: border-color 150ms ease, box-shadow 150ms ease;
    }}
    .sp-field input:focus {{
      border-color: var(--sp-yape);
      box-shadow: 0 0 0 3px rgba(116, 34, 132, 0.14);
    }}
    .sp-btn-yape {{
      width: 100%;
      padding: 13px 16px;
      border: none;
      border-radius: 10px;
      background: var(--sp-yape);
      color: #FFFFFF;
      font-family: inherit;
      font-size: 14.5px;
      font-weight: 600;
      cursor: pointer;
      transition: background-color 150ms ease;
    }}
    .sp-btn-yape:hover {{ background: var(--sp-yape-hover); }}
    .sp-btn-yape:disabled {{ opacity: 0.65; cursor: not-allowed; }}
    .sp-cip-tip {{
      background: #ECFDF5;
      border: 1px solid #A7F3D0;
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 12.5px;
      color: #065F46;
      margin-bottom: 16px;
      line-height: 1.45;
    }}
    .sp-btn-cip {{
      width: 100%;
      padding: 13px 16px;
      border: none;
      border-radius: 10px;
      background: var(--sp-primary);
      color: #FFFFFF;
      font-family: inherit;
      font-size: 14.5px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      transition: background-color 150ms ease;
    }}
    .sp-btn-cip:hover {{ background: var(--sp-primary-hover); }}
    .sp-btn-cip:disabled {{ opacity: 0.65; cursor: not-allowed; }}
    .sp-btn-card {{
      margin-top: 14px;
    }}
    .sp-divider {{
      display: flex;
      align-items: center;
      gap: 12px;
      margin: 18px 0 14px;
      font-size: 12px;
      color: var(--sp-muted);
    }}
    .sp-divider::before,
    .sp-divider::after {{
      content: "";
      flex: 1;
      height: 1px;
      background: var(--sp-border);
    }}
    #walletBrick_container {{
      width: 100%;
    }}
    .sp-hint {{
      margin: 12px 0 0;
      font-size: 12px;
      color: var(--sp-muted);
      text-align: center;
      line-height: 1.4;
    }}
    #statusScreenBrick_container {{ display: none; }}
    .sp-main-footer {{
      margin-top: auto;
      padding-top: 20px;
      font-size: 11.5px;
      color: var(--sp-muted);
      text-align: center;
    }}

    /* Responsive tablet y móvil (100% fluido desde 320px) */
    @media (max-width: 860px) {{
      .sp-page {{ padding: 16px 14px 32px; align-items: flex-start; }}
      .sp-shell {{ grid-template-columns: 1fr; border-radius: 14px; max-width: 560px; }}
      .sp-aside {{
        border-right: none;
        border-bottom: 1px solid var(--sp-border);
        padding: 18px 20px;
        gap: 12px;
      }}
      .sp-aside-top {{
        flex-direction: row;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        margin-bottom: 12px;
      }}
      .sp-back {{ margin-bottom: 0; order: 2; font-size: 12.5px; }}
      .sp-brand {{ margin-bottom: 0; order: 1; }}
      .sp-total-wrap {{
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 12px;
        padding-top: 10px;
        border-top: 1px solid var(--sp-border);
      }}
      .sp-total-label {{ margin: 0; font-size: 13px; }}
      .sp-total-amount {{ font-size: 24px; margin: 0; }}
      .sp-summary-box, .sp-trust-list, .sp-brands-strip {{ display: none; }}
      .sp-main {{ padding: 20px 20px 24px; }}
      .sp-main-head {{ margin-bottom: 14px; }}
      .sp-tiles {{ gap: 8px; margin-bottom: 16px; }}
    }}
    @media (max-width: 520px) {{
      .sp-page {{ padding: 0; background: var(--sp-surface); }}
      .sp-shell {{
        border: none;
        border-radius: 0;
        box-shadow: none;
        max-width: 100%;
      }}
      .sp-aside {{ padding: 14px 16px; }}
      .sp-main {{ padding: 18px 16px 28px; }}
      .sp-tile {{ padding: 10px 6px; min-height: 72px; }}
      .sp-tile-title {{ font-size: 12px; }}
      .sp-tile-sub {{ font-size: 10px; }}
      .sp-row {{ grid-template-columns: 1fr; gap: 0; }}
      .sp-field input {{ font-size: 16px; padding: 12px; }}
      .sp-btn-yape {{ font-size: 15px; padding: 14px 16px; }}
    }}
    @media (max-width: 380px) {{
      .sp-tile-sub {{ display: none; }}
      .sp-tile {{ min-height: 62px; }}
      .sp-ssl-badge {{ display: none; }}
    }}
  </style>
</head>
<body>
  {test_banner}
  <div class="sp-page">
    <div class="sp-shell">

      <!-- Columna izquierda: Resumen de compra y respaldo SOFIA PAY -->
      <aside class="sp-aside">
        <div>
          <div class="sp-aside-top">
            <a class="sp-back" href="{back_url}">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>
              Volver
            </a>

            <div class="sp-brand">
              <svg width="32" height="36" viewBox="0 0 36 40" fill="none" aria-hidden="true">
                <path d="M18 2L4 8V19C4 28.5 10.2 35.6 18 38C25.8 35.6 32 28.5 32 19V8L18 2Z" fill="#FFFFFF" stroke="#0B2545" stroke-width="2.6" stroke-linejoin="round"/>
                <rect x="11.5" y="17.5" width="13" height="10.5" rx="2.5" fill="#2563EB"/>
                <path d="M14 17.5V14.5C14 12.3 15.8 10.5 18 10.5C20.2 10.5 22 12.3 22 14.5V17.5" stroke="#2563EB" stroke-width="2.4" stroke-linecap="round"/>
                <path d="M15.2 22.8L17.1 24.7L21 20.8" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
              <div class="sp-wordmark">
                <span class="sp-wordmark-main">SOFIA <span>PAY</span></span>
                <span class="sp-wordmark-sub">PAGO SEGURO</span>
              </div>
            </div>
          </div>

          <div class="sp-merchant-tag">
            <span class="sp-verified-dot" aria-hidden="true">
              <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>
            </span>
            Comercio verificado · {merchant_name}
          </div>
          <div class="sp-total-wrap">
            <p class="sp-total-label">{item_label}</p>
            <p class="sp-total-amount">{symbol} {amount_str}</p>
          </div>

          <div class="sp-summary-box">
            <div class="sp-summary-row">
              <span class="sp-summary-row-k">{item_label}</span>
              <span class="sp-summary-row-v">{symbol} {amount_str}</span>
            </div>
            <div class="sp-summary-row">
              <span class="sp-summary-row-k">Protección SOFIA PAY</span>
              <span class="sp-summary-row-free">Incluida</span>
            </div>
          </div>
        </div>

        <div>
          <ul class="sp-trust-list">
            <li class="sp-trust-item">
              <span class="sp-trust-ico" aria-hidden="true">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
              </span>
              <span><strong>Cifrado bancario PCI-DSS</strong>Tus datos de tarjeta se tokenizan directo en servidores certificados.</span>
            </li>
            <li class="sp-trust-item">
              <span class="sp-trust-ico" aria-hidden="true">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
              </span>
              <span><strong>Confirmación inmediata</strong>Tu pedido se valida al instante y recibes tu comprobante.</span>
            </li>
          </ul>
          <div class="sp-brands-strip" aria-label="Medios aceptados">
            <span class="sp-chip">Visa</span>
            <span class="sp-chip">Mastercard</span>
            <span class="sp-chip">Yape</span>
            <span class="sp-chip">PagoEfectivo</span>
            <span class="sp-chip">Plin (CIP)</span>
          </div>
        </div>
      </aside>

      <!-- Columna derecha: Selector y Formulario -->
      <main class="sp-main">
        <div class="sp-main-head">
          <h1 class="sp-main-title">Método de pago</h1>
          <span class="sp-ssl-badge">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
            SSL 256-bit
          </span>
        </div>

        <div id="sp-selector-wrap">
          <div class="sp-tiles" role="tablist" aria-label="Método de pago">
            <button type="button" id="tile-card" class="sp-tile" role="tab" aria-selected="true" aria-controls="panel-card">
              <span class="sp-tile-icon sp-icon-card" aria-hidden="true">
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>
              </span>
              <span class="sp-tile-title">Tarjeta</span>
              <span class="sp-tile-sub">Crédito / Débito</span>
            </button>

            <button type="button" id="tile-yape" class="sp-tile sp-tile-yape" role="tab" aria-selected="false" aria-controls="panel-yape">
              {yape_tile_icon}
              <span class="sp-tile-title">Yape</span>
              <span class="sp-tile-sub">Al instante</span>
            </button>

            <button type="button" id="tile-other" class="sp-tile" role="tab" aria-selected="false" aria-controls="panel-other">
              <span class="sp-tile-icon sp-icon-cip" aria-hidden="true">
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><path d="M14 14h3v3h-3zM20 14v3h-3M14 20h6"/></svg>
              </span>
              <span class="sp-tile-title">Efectivo / MP</span>
              <span class="sp-tile-sub">Bancos · Plin · CIP</span>
            </button>
          </div>
        </div>

        <div id="sp-alert" class="sp-alert" role="alert"></div>

        <!-- 1. Tarjeta abierta de inmediato -->
        <div id="panel-card" class="sp-panel is-active" role="tabpanel" aria-labelledby="tile-card">
          <div id="cardPaymentBrick_container"></div>
          <button id="sp-card-submit" type="button" class="sp-btn-cip sp-btn-card" disabled>
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
            <span id="sp-card-submit-label">Pagar {symbol} {amount_str}</span>
          </button>
        </div>

        <!-- 2. Yape directo en 2 campos -->
        <div id="panel-yape" class="sp-panel" role="tabpanel" aria-labelledby="tile-yape">
          <div class="sp-yape-tip">
            {yape_mini_icon}
            <span>Abre tu app <strong>Yape</strong> → Menú (☰) → <strong>Aprobar compras</strong> y copia el código de 6 dígitos.</span>
          </div>
          <form id="sp-yape-form" novalidate>
            <div class="sp-row">
              <div class="sp-field">
                <label for="yape-phone">Celular Yape</label>
                <input id="yape-phone" name="phoneNumber" type="tel" inputmode="numeric" maxlength="9" placeholder="987654321" autocomplete="tel-national" required>
              </div>
              <div class="sp-field">
                <label for="yape-otp">Código (6 dígitos)</label>
                <input id="yape-otp" name="otp" type="text" inputmode="numeric" maxlength="6" placeholder="123456" autocomplete="one-time-code" required>
              </div>
            </div>
            <div class="sp-field">
              <label for="yape-email">Correo para tu comprobante</label>
              <input id="yape-email" name="email" type="email" value="{payer_email_val}" placeholder="tucorreo@ejemplo.com" autocomplete="email" required>
            </div>
            <button id="sp-yape-submit" type="submit" class="sp-btn-yape">
              Pagar {symbol} {amount_str} con Yape
            </button>
          </form>
        </div>

        <!-- 3. PagoEfectivo (código CIP para bancos, agentes y Plin) + Mercado Pago Wallet -->
        <div id="panel-other" class="sp-panel" role="tabpanel" aria-labelledby="tile-other">
          <div class="sp-cip-tip">
            Genera tu <strong>código CIP de PagoEfectivo</strong> y págalo desde <strong>BCP, BBVA, Interbank, Scotiabank, Plin</strong> o cualquier agente autorizado.
          </div>
          <form id="sp-cip-form" novalidate>
            <div class="sp-row">
              <div class="sp-field">
                <label for="cip-dni">DNI (8 dígitos)</label>
                <input id="cip-dni" name="dni" type="text" inputmode="numeric" maxlength="8" placeholder="12345678" required>
              </div>
              <div class="sp-field">
                <label for="cip-email">Correo para tu código CIP</label>
                <input id="cip-email" name="email" type="email" value="{payer_email_val}" placeholder="tucorreo@ejemplo.com" autocomplete="email" required>
              </div>
            </div>
            <button id="sp-cip-submit" type="submit" class="sp-btn-cip">
              Generar código CIP · {symbol} {amount_str}
            </button>
          </form>

          <div id="sp-wallet-section" style="display:none;">
            <div class="sp-divider">o paga con tu cuenta</div>
            <div id="walletBrick_container"></div>
          </div>
        </div>

        <div id="statusScreenBrick_container"></div>

        <div class="sp-main-footer">
          Procesado con seguridad por <strong>SOFIA PAY</strong> · Tecnología Mercado Pago
        </div>
      </main>

    </div>
  </div>

  <script>
    const SP_CFG = {config_json};
    const alertBox = document.getElementById("sp-alert");
    const selectorWrap = document.getElementById("sp-selector-wrap");
    const tiles = {{
      card: document.getElementById("tile-card"),
      yape: document.getElementById("tile-yape"),
      other: document.getElementById("tile-other"),
    }};
    const panels = {{
      card: document.getElementById("panel-card"),
      yape: document.getElementById("panel-yape"),
      other: document.getElementById("panel-other"),
    }};
    const statusContainer = document.getElementById("statusScreenBrick_container");

    const BRICK_STYLE = {{
      theme: "default",
      customVariables: {{
        baseColor: "#2563EB",
        textPrimaryColor: "#0F172A",
        textSecondaryColor: "#475569",
        inputBackgroundColor: "#FFFFFF",
        formBackgroundColor: "#FFFFFF",
        outlinePrimaryColor: "#2563EB",
        outlineSecondaryColor: "#CBD5E1",
        borderRadiusMedium: "10px",
        borderRadiusLarge: "10px",
        fontSizeSmall: "13px",
        fontSizeMedium: "14px",
        fontSizeLarge: "15px",
        formPadding: "0px",
      }},
    }};

    let mpInstance = null;
    let bricksBuilder = null;
    let cardBrickController = null;
    let otherBrickMounted = false;

    function showAlert(kind, msg) {{
      alertBox.className = "sp-alert " + (kind === "ok" ? "sp-alert-ok" : "sp-alert-error");
      alertBox.textContent = msg;
      alertBox.style.display = "block";
    }}

    function clearAlert() {{ alertBox.style.display = "none"; }}

    function selectTile(key) {{
      clearAlert();
      Object.keys(tiles).forEach((k) => {{
        const active = k === key;
        tiles[k].setAttribute("aria-selected", active ? "true" : "false");
        panels[k].classList.toggle("is-active", active);
      }});
      if (key === "other" && !otherBrickMounted && bricksBuilder) {{
        mountOtherPaymentBrick();
      }}
    }}

    tiles.card.addEventListener("click", () => selectTile("card"));
    tiles.yape.addEventListener("click", () => selectTile("yape"));
    tiles.other.addEventListener("click", () => selectTile("other"));

    async function showPendingStatusBrick(paymentId, fallbackUrl) {{
      if (!bricksBuilder || !paymentId) {{
        setTimeout(() => {{ window.location.href = fallbackUrl || SP_CFG.returnUrl; }}, 1200);
        return;
      }}
      selectorWrap.style.display = "none";
      Object.values(panels).forEach((p) => p.classList.remove("is-active"));
      statusContainer.style.display = "block";
      try {{
        await bricksBuilder.create("statusScreen", "statusScreenBrick_container", {{
          initialization: {{ paymentId: String(paymentId) }},
          customization: {{
            backUrls: {{ error: SP_CFG.returnUrl, return: SP_CFG.returnUrl }},
          }},
          callbacks: {{
            onReady: () => {{}},
            onError: () => {{ window.location.href = fallbackUrl || SP_CFG.returnUrl; }},
          }},
        }});
      }} catch (_e) {{
        window.location.href = fallbackUrl || SP_CFG.returnUrl;
      }}
    }}

    async function submitPaymentPayload(payload) {{
      clearAlert();
      const res = await fetch(SP_CFG.processUrl, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "Accept": "application/json" }},
        body: JSON.stringify(payload),
      }});
      const data = await res.json().catch(() => ({{}}));
      if (!res.ok) {{
        showAlert("error", data.detail || "No se pudo procesar el pago. Verifica los datos e intenta nuevamente.");
        return {{ ok: false }};
      }}
      if (data.status === "approved") {{
        showAlert("ok", "Pago aprobado. Redirigiendo a tu comercio...");
        setTimeout(() => {{ window.location.href = data.redirect_url || SP_CFG.returnUrl; }}, 800);
        return {{ ok: true }};
      }}
      if (data.status === "pending" || data.status === "in_process" || data.status === "authorized") {{
        showAlert("ok", "Código de pago generado. Completa tu pago con las instrucciones de abajo.");
        await showPendingStatusBrick(data.payment_id, data.redirect_url);
        return {{ ok: true }};
      }}
      showAlert("error", data.message || "El pago fue rechazado. Puedes intentar con otra tarjeta o medio de pago.");
      return {{ ok: false }};
    }}

    async function mountOtherPaymentBrick() {{
      otherBrickMounted = true;
      if (!SP_CFG.preferenceId) return;
      const walletSection = document.getElementById("sp-wallet-section");
      walletSection.style.display = "block";
      try {{
        await bricksBuilder.create("wallet", "walletBrick_container", {{
          initialization: {{
            preferenceId: SP_CFG.preferenceId,
            redirectMode: "self",
          }},
          customization: {{
            texts: {{
              action: "pay",
              valueProp: "security_details",
            }},
          }},
        }});
      }} catch (err) {{
        console.error("SOFIA PAY Wallet Brick error:", err);
        walletSection.style.display = "none";
      }}
    }}

    // Flujo PagoEfectivo Perú (código CIP directo vía pagoefectivo_atm)
    document.getElementById("sp-cip-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const btn = document.getElementById("sp-cip-submit");
      const dni = document.getElementById("cip-dni").value.replace(/\\D/g, "");
      const email = document.getElementById("cip-email").value.trim();

      if (dni.length !== 8) {{
        showAlert("error", "Ingresa un número de DNI válido de 8 dígitos.");
        return;
      }}
      if (!email || !email.includes("@")) {{
        showAlert("error", "Ingresa un correo electrónico válido para recibir tu código CIP.");
        return;
      }}

      btn.disabled = true;
      btn.textContent = "Generando código CIP...";
      try {{
        await submitPaymentPayload({{
          payment_method_id: "pagoefectivo_atm",
          payer: {{
            email,
            identification: {{ type: "DNI", number: dni }},
          }},
        }});
      }} catch (err) {{
        console.error("SOFIA PAY CIP error:", err);
        showAlert("error", "No se pudo generar el código CIP. Intenta nuevamente.");
      }} finally {{
        btn.disabled = false;
        btn.textContent = "Generar código CIP · " + SP_CFG.amountLabel;
      }}
    }});

    document.getElementById("sp-yape-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      if (!mpInstance) {{
        showAlert("error", "La pasarela aún está cargando. Intenta en un segundo.");
        return;
      }}
      const btn = document.getElementById("sp-yape-submit");
      const phone = document.getElementById("yape-phone").value.replace(/\\D/g, "");
      const otp = document.getElementById("yape-otp").value.replace(/\\D/g, "");
      const email = document.getElementById("yape-email").value.trim();

      if (phone.length !== 9) {{
        showAlert("error", "Ingresa tu número de celular Yape de 9 dígitos.");
        return;
      }}
      if (otp.length !== 6) {{
        showAlert("error", "Ingresa el código de aprobación Yape de 6 dígitos.");
        return;
      }}
      if (!email || !email.includes("@")) {{
        showAlert("error", "Ingresa un correo electrónico válido.");
        return;
      }}

      btn.disabled = true;
      btn.textContent = "Procesando Yape...";
      try {{
        const yape = mpInstance.yape({{ otp, phoneNumber: phone }});
        const yapeToken = await yape.create();
        if (!yapeToken || !yapeToken.id) {{
          throw new Error("Token Yape vacío");
        }}
        await submitPaymentPayload({{
          payment_method_id: "yape",
          token: yapeToken.id,
          installments: 1,
          payer: {{ email }},
        }});
      }} catch (err) {{
        console.error("SOFIA PAY Yape error:", err);
        showAlert("error", "Código Yape inválido o vencido. Genera uno nuevo en tu app Yape e intenta otra vez.");
      }} finally {{
        btn.disabled = false;
        btn.textContent = "Pagar " + SP_CFG.amountLabel + " con Yape";
      }}
    }});

    const cardSubmitBtn = document.getElementById("sp-card-submit");
    const cardSubmitLabel = document.getElementById("sp-card-submit-label");

    cardSubmitBtn.addEventListener("click", async () => {{
      if (!cardBrickController) {{
        showAlert("error", "El formulario de tarjeta aún está cargando. Intenta en un segundo.");
        return;
      }}
      clearAlert();
      cardSubmitBtn.disabled = true;
      cardSubmitLabel.textContent = "Procesando pago...";
      try {{
        const cardFormData = await cardBrickController.getFormData();
        await submitPaymentPayload(cardFormData);
      }} catch (err) {{
        console.error("SOFIA PAY Card submit error:", err);
        if (alertBox.style.display === "none") {{
          showAlert("error", "Revisa los datos de tu tarjeta e intenta nuevamente.");
        }}
      }} finally {{
        cardSubmitBtn.disabled = false;
        cardSubmitLabel.textContent = "Pagar " + SP_CFG.amountLabel;
      }}
    }});

    (async function initSofiaPay() {{
      if (typeof MercadoPago === "undefined") {{
        showAlert("error", "No se pudo cargar la pasarela de pago. Recarga la página e intenta nuevamente.");
        return;
      }}
      mpInstance = new MercadoPago(SP_CFG.publicKey, {{ locale: "es-PE" }});
      bricksBuilder = mpInstance.bricks();

      cardBrickController = await bricksBuilder.create("cardPayment", "cardPaymentBrick_container", {{
        initialization: {{
          amount: SP_CFG.amount,
          payer: {{ email: SP_CFG.payerEmail || undefined }},
        }},
        customization: {{
          visual: {{
            hideFormTitle: true,
            hidePaymentButton: true,
            style: BRICK_STYLE,
          }},
          paymentMethods: {{
            maxInstallments: 12,
          }},
        }},
        callbacks: {{
          onReady: () => {{
            cardSubmitBtn.disabled = false;
          }},
          onSubmit: () => Promise.resolve(),
          onError: (err) => {{
            console.error("SOFIA PAY Card Brick error:", err);
            showAlert("error", "Error al inicializar el formulario de tarjeta.");
          }},
        }},
      }});
    }})();
  </script>
</body>
</html>"""
