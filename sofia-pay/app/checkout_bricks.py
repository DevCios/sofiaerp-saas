"""Checkout hospedado simplificado de SOFIA PAY (https://sofiapay.app/pagar/{order_id}).

Experiencia de pago en 1 paso bajo la marca SOFIA PAY · Pago Seguro:
- Tarjeta (Card Payment Brick abierto de inmediato, sin acordeones; autodetecta Visa/Mastercard crédito/débito)
- Yape (celular + código de aprobación OTP de 6 dígitos vía SDK v2 mp.yape)
- PagoEfectivo / MP (código CIP pagable en bancos, agentes y Plin + Dinero en cuenta Mercado Pago + Status Screen Brick)
"""
from __future__ import annotations

import html
import json

from app.models import PaymentOrder


def render_checkout_page(
    order: PaymentOrder,
    public_key: str,
    environment: str,
    preference_id: str | None = None,
) -> str:
    """Devuelve el HTML completo del checkout simplificado de SOFIA PAY."""
    amount_str = f"{order.amount:.2f}"
    currency = (order.currency or "PEN").upper()
    symbol = "S/" if currency == "PEN" else currency
    concept = html.escape(order.concept or "Pago en línea")
    back_url = html.escape(order.return_url or "https://sofiaerp.com", quote=True)
    is_test = environment != "prod"
    payer_email_val = html.escape(order.payer_email or "", quote=True)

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
        'Modo de pruebas activo — usa tarjetas de prueba de Mercado Pago (sin cobro real)'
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
      --sp-bg: #F7F7F5;
      --sp-surface: #FFFFFF;
      --sp-ink: #0F172A;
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
    body {{
      margin: 0;
      font-family: 'Inter', system-ui, -apple-system, sans-serif;
      background: var(--sp-bg);
      color: var(--sp-ink);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 0 16px 36px;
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
      padding: 7px 12px;
    }}
    .sp-wrap {{
      width: 100%;
      max-width: 500px;
      margin-top: 20px;
    }}
    .sp-brand-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 14px;
      padding: 0 2px;
    }}
    .sp-brand {{
      display: inline-flex;
      align-items: center;
      gap: 9px;
    }}
    .sp-wordmark {{
      display: flex;
      flex-direction: column;
      line-height: 1.05;
    }}
    .sp-wordmark-main {{
      font-size: 19px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: var(--sp-navy);
    }}
    .sp-wordmark-main span {{ color: var(--sp-primary); }}
    .sp-wordmark-sub {{
      font-size: 9.5px;
      font-weight: 600;
      letter-spacing: 0.14em;
      color: var(--sp-navy);
      margin-top: 2px;
    }}
    .sp-back {{
      font-size: 13px;
      font-weight: 500;
      color: var(--sp-muted);
      text-decoration: none;
    }}
    .sp-back:hover {{ color: var(--sp-ink); }}
    .sp-card {{
      background: var(--sp-surface);
      border: 1px solid var(--sp-border);
      border-radius: 14px;
      overflow: hidden;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
    }}
    .sp-summary {{
      padding: 16px 22px;
      border-bottom: 1px solid var(--sp-border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      background: #FAFAF9;
    }}
    .sp-concept {{
      font-size: 14.5px;
      font-weight: 600;
      color: var(--sp-ink);
      margin: 0;
    }}
    .sp-amount {{
      font-size: 21px;
      font-weight: 700;
      color: var(--sp-ink);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}
    .sp-section-label {{
      font-size: 12px;
      font-weight: 600;
      color: var(--sp-muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
      padding: 16px 22px 8px;
    }}
    .sp-tiles {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      padding: 0 22px;
    }}
    .sp-tile {{
      appearance: none;
      background: #FFFFFF;
      border: 1.5px solid var(--sp-border);
      border-radius: 10px;
      padding: 11px 8px;
      font-family: inherit;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 6px;
      color: var(--sp-ink);
      transition: border-color 150ms ease, background-color 150ms ease;
    }}
    .sp-tile:hover {{
      border-color: #CBD5E1;
      background: #F8FAFC;
    }}
    .sp-tile[aria-selected="true"] {{
      border-color: var(--sp-primary);
      background: #EFF6FF;
    }}
    .sp-tile.sp-tile-yape[aria-selected="true"] {{
      border-color: var(--sp-yape);
      background: #FAF5FF;
    }}
    .sp-tile-icon {{
      width: 30px;
      height: 30px;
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
      font-size: 12.5px;
      font-weight: 600;
      line-height: 1.1;
    }}
    .sp-tile-sub {{
      font-size: 10.5px;
      color: var(--sp-muted);
      line-height: 1.1;
    }}
    .sp-body {{
      padding: 16px 22px 22px;
    }}
    .sp-alert {{
      display: none;
      padding: 11px 13px;
      border-radius: 8px;
      font-size: 13px;
      margin-bottom: 14px;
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
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 12px;
      color: #581C87;
      margin-bottom: 14px;
      line-height: 1.4;
    }}
    .sp-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }}
    .sp-field {{
      margin-bottom: 12px;
    }}
    .sp-field label {{
      display: block;
      font-size: 12.5px;
      font-weight: 500;
      color: var(--sp-ink);
      margin-bottom: 5px;
    }}
    .sp-field input {{
      width: 100%;
      padding: 10px 12px;
      font-size: 14px;
      font-family: inherit;
      color: var(--sp-ink);
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 8px;
      outline: none;
    }}
    .sp-field input:focus {{
      border-color: var(--sp-yape);
      box-shadow: 0 0 0 3px rgba(116, 34, 132, 0.14);
    }}
    .sp-btn-yape {{
      width: 100%;
      padding: 12px 16px;
      border: none;
      border-radius: 8px;
      background: var(--sp-yape);
      color: #FFFFFF;
      font-family: inherit;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
    }}
    .sp-btn-yape:hover {{ background: var(--sp-yape-hover); }}
    .sp-btn-yape:disabled {{ opacity: 0.65; cursor: not-allowed; }}
    .sp-hint {{
      margin: 10px 0 0;
      font-size: 11.5px;
      color: var(--sp-muted);
      text-align: center;
    }}
    #statusScreenBrick_container {{ display: none; }}
    .sp-footer {{
      margin-top: 14px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      font-size: 12px;
      color: var(--sp-muted);
    }}
    .sp-dot {{
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--sp-ok);
      display: inline-block;
    }}
    @media (max-width: 460px) {{
      .sp-summary {{ padding: 14px 16px; }}
      .sp-section-label {{ padding: 14px 16px 8px; }}
      .sp-tiles {{ padding: 0 16px; gap: 6px; }}
      .sp-body {{ padding: 14px 16px 18px; }}
      .sp-row {{ grid-template-columns: 1fr; gap: 0; }}
    }}
  </style>
</head>
<body>
  {test_banner}
  <div class="sp-wrap">
    <div class="sp-brand-bar">
      <div class="sp-brand">
        <svg width="30" height="34" viewBox="0 0 36 40" fill="none" aria-hidden="true">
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
      <a class="sp-back" href="{back_url}">Volver</a>
    </div>

    <div class="sp-card">
      <div class="sp-summary">
        <h1 class="sp-concept">{concept}</h1>
        <div class="sp-amount">{symbol} {amount_str}</div>
      </div>

      <div id="sp-selector-wrap">
        <div class="sp-section-label">Elige cómo pagar</div>
        <div class="sp-tiles" role="tablist" aria-label="Método de pago">
          <button type="button" id="tile-card" class="sp-tile" role="tab" aria-selected="true" aria-controls="panel-card">
            <span class="sp-tile-icon sp-icon-card" aria-hidden="true">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>
            </span>
            <span class="sp-tile-title">Tarjeta</span>
            <span class="sp-tile-sub">Crédito / Débito</span>
          </button>

          <button type="button" id="tile-yape" class="sp-tile sp-tile-yape" role="tab" aria-selected="false" aria-controls="panel-yape">
            <span class="sp-tile-icon sp-icon-yape" aria-hidden="true">Y</span>
            <span class="sp-tile-title">Yape</span>
            <span class="sp-tile-sub">Al instante</span>
          </button>

          <button type="button" id="tile-other" class="sp-tile" role="tab" aria-selected="false" aria-controls="panel-other">
            <span class="sp-tile-icon sp-icon-cip" aria-hidden="true">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><path d="M14 14h3v3h-3zM20 14v3h-3M14 20h6"/></svg>
            </span>
            <span class="sp-tile-title">PagoEfectivo</span>
            <span class="sp-tile-sub">Bancos · Plin · MP</span>
          </button>
        </div>
      </div>

      <div class="sp-body">
        <div id="sp-alert" class="sp-alert" role="alert"></div>

        <!-- 1. Tarjeta abierta de inmediato (sin acordeón extra) -->
        <div id="panel-card" class="sp-panel is-active" role="tabpanel" aria-labelledby="tile-card">
          <div id="cardPaymentBrick_container"></div>
        </div>

        <!-- 2. Yape directo en 2 campos -->
        <div id="panel-yape" class="sp-panel" role="tabpanel" aria-labelledby="tile-yape">
          <div class="sp-yape-tip">
            Abre tu app <strong>Yape</strong> → Menú (☰) → <strong>Aprobar compras</strong> y copia el código de 6 dígitos.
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

        <!-- 3. PagoEfectivo (código CIP para bancos, agentes y Plin) + Dinero en cuenta MP -->
        <div id="panel-other" class="sp-panel" role="tabpanel" aria-labelledby="tile-other">
          <div id="otherPaymentBrick_container"></div>
          <p class="sp-hint">Genera tu código CIP para pagar desde BCP, BBVA, Interbank, Scotiabank, Plin o agentes.</p>
        </div>

        <div id="statusScreenBrick_container"></div>
      </div>
    </div>

    <div class="sp-footer">
      <span class="sp-dot"></span>
      <span>Pago seguro encriptado · SOFIA PAY</span>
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

    let mpInstance = null;
    let bricksBuilder = null;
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
      const initConfig = {{
        amount: SP_CFG.amount,
        payer: {{ email: SP_CFG.payerEmail || undefined }},
      }};
      const paymentMethods = {{
        ticket: "all",
        atm: "all",
        bankTransfer: "all",
      }};
      if (SP_CFG.preferenceId) {{
        initConfig.preferenceId = SP_CFG.preferenceId;
        paymentMethods.mercadoPago = "all";
      }}
      try {{
        await bricksBuilder.create("payment", "otherPaymentBrick_container", {{
          initialization: initConfig,
          customization: {{
            visual: {{
              hideFormTitle: true,
              style: {{
                theme: "default",
                customVariables: {{
                  baseColor: "#2563EB",
                  borderRadiusMedium: "8px",
                  formPadding: "0px",
                }},
              }},
            }},
            paymentMethods: paymentMethods,
          }},
          callbacks: {{
            onReady: () => {{}},
            onSubmit: ({{ formData }}) => {{
              return new Promise((resolve, reject) => {{
                submitPaymentPayload(formData)
                  .then((r) => (r.ok ? resolve() : reject()))
                  .catch(() => {{
                    showAlert("error", "Error de conexión con SOFIA PAY. Intenta nuevamente.");
                    reject();
                  }});
              }});
            }},
            onError: (err) => {{
              console.error("SOFIA PAY Other Brick error:", err);
              showAlert("error", "No hay otros medios locales disponibles en modo prueba. En producción se habilitan PagoEfectivo y Dinero en cuenta.");
            }},
          }},
        }});
      }} catch (_e) {{
        showAlert("error", "No se pudo cargar PagoEfectivo en este momento.");
      }}
    }}

    // Flujo Yape Perú (SDK v2 mp.yape)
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

    (async function initSofiaPay() {{
      if (typeof MercadoPago === "undefined") {{
        showAlert("error", "No se pudo cargar la pasarela de pago. Recarga la página e intenta nuevamente.");
        return;
      }}
      mpInstance = new MercadoPago(SP_CFG.publicKey, {{ locale: "es-PE" }});
      bricksBuilder = mpInstance.bricks();

      // Card Payment Brick abierto de inmediato: cero clics extra para desplegar campos
      await bricksBuilder.create("cardPayment", "cardPaymentBrick_container", {{
        initialization: {{
          amount: SP_CFG.amount,
          payer: {{ email: SP_CFG.payerEmail || undefined }},
        }},
        customization: {{
          visual: {{
            hideFormTitle: true,
            texts: {{
              formSubmit: "Pagar " + SP_CFG.amountLabel,
            }},
            style: {{
              theme: "default",
              customVariables: {{
                baseColor: "#2563EB",
                borderRadiusMedium: "8px",
                formPadding: "0px",
              }},
            }},
          }},
          paymentMethods: {{
            maxInstallments: 12,
          }},
        }},
        callbacks: {{
          onReady: () => {{}},
          onSubmit: (cardFormData) => {{
            return new Promise((resolve, reject) => {{
              submitPaymentPayload(cardFormData)
                .then((r) => (r.ok ? resolve() : reject()))
                .catch(() => {{
                  showAlert("error", "Error de conexión con SOFIA PAY. Intenta nuevamente.");
                  reject();
                }});
            }});
          }},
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
