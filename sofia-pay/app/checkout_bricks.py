"""Página de checkout hospedado de SOFIA PAY con Mercado Pago Checkout Bricks + Yape Perú.

Permite pagar dentro de https://sofiapay.app/pagar/{order_id} bajo la marca
SOFIA PAY · Pago Seguro con TODOS los medios de pago de Perú:
- Tarjetas de crédito y débito (Payment Brick)
- PagoEfectivo / banca móvil / agentes / Plin vía código CIP (atm + Status Screen Brick)
- Dinero en cuenta de Mercado Pago (mercadoPago + preferenceId)
- Yape directo con celular + código de aprobación OTP (SDK v2 mp.yape)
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
    """Devuelve el HTML completo del checkout hospedado de SOFIA PAY."""
    amount_str = f"{order.amount:.2f}"
    currency = (order.currency or "PEN").upper()
    symbol = "S/" if currency == "PEN" else currency
    concept = html.escape(order.concept or "Pago en línea")
    order_ref = html.escape(order.consumer_order_ref or order.id)
    product_code = html.escape(order.product_code or "SOFIA")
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
        "isTest": is_test,
    })

    test_banner = (
        '<div class="sp-test-banner" role="status">'
        'Modo de pruebas activo — usa tarjetas o cuentas de prueba de Mercado Pago (sin cobro real)'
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
      padding: 0 16px 40px;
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
      padding: 8px 12px;
    }}
    .sp-wrap {{
      width: 100%;
      max-width: 540px;
      margin-top: 24px;
    }}
    .sp-brand-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 16px;
      padding: 0 4px;
    }}
    .sp-brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
    }}
    .sp-wordmark {{
      display: flex;
      flex-direction: column;
      line-height: 1.05;
    }}
    .sp-wordmark-main {{
      font-size: 20px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: var(--sp-navy);
    }}
    .sp-wordmark-main span {{
      color: var(--sp-primary);
    }}
    .sp-wordmark-sub {{
      font-size: 10px;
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
      padding: 20px 24px;
      border-bottom: 1px solid var(--sp-border);
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
      background: #FAFAF9;
    }}
    .sp-concept {{
      font-size: 15px;
      font-weight: 600;
      color: var(--sp-ink);
      margin: 0 0 4px;
    }}
    .sp-meta {{
      font-size: 12px;
      color: var(--sp-muted);
    }}
    .sp-amount {{
      font-size: 22px;
      font-weight: 600;
      color: var(--sp-ink);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
      text-align: right;
    }}
    .sp-currency {{
      display: block;
      font-size: 11px;
      font-weight: 500;
      color: var(--sp-muted);
      margin-top: 2px;
    }}
    .sp-tabs {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
      padding: 16px 24px 0;
    }}
    .sp-tab {{
      appearance: none;
      background: #F8FAFC;
      border: 1px solid var(--sp-border);
      border-radius: 10px;
      padding: 10px 12px;
      font-family: inherit;
      font-size: 13px;
      font-weight: 600;
      color: var(--sp-muted);
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      transition: border-color 150ms ease, background-color 150ms ease, color 150ms ease;
    }}
    .sp-tab:hover {{
      border-color: #CBD5E1;
      color: var(--sp-ink);
    }}
    .sp-tab[aria-selected="true"] {{
      background: #EFF6FF;
      border-color: var(--sp-primary);
      color: var(--sp-primary);
    }}
    .sp-tab.sp-tab-yape[aria-selected="true"] {{
      background: #FAF5FF;
      border-color: var(--sp-yape);
      color: var(--sp-yape);
    }}
    .sp-yape-pill {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 20px;
      height: 20px;
      border-radius: 6px;
      background: var(--sp-yape);
      color: #FFFFFF;
      font-size: 11px;
      font-weight: 700;
    }}
    .sp-body {{
      padding: 18px 24px 24px;
    }}
    .sp-alert {{
      display: none;
      padding: 12px 14px;
      border-radius: 8px;
      font-size: 13px;
      margin-bottom: 16px;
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
    .sp-yape-panel {{
      display: none;
    }}
    .sp-yape-panel.is-active {{
      display: block;
    }}
    .sp-yape-info {{
      background: #FAF5FF;
      border: 1px solid #E9D5FF;
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 12.5px;
      color: #581C87;
      margin-bottom: 16px;
      line-height: 1.45;
    }}
    .sp-field {{
      margin-bottom: 14px;
    }}
    .sp-field label {{
      display: block;
      font-size: 13px;
      font-weight: 500;
      color: var(--sp-ink);
      margin-bottom: 6px;
    }}
    .sp-field input {{
      width: 100%;
      padding: 11px 12px;
      font-size: 14px;
      font-family: inherit;
      color: var(--sp-ink);
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 8px;
      outline: none;
      transition: border-color 150ms ease, box-shadow 150ms ease;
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
      transition: background-color 150ms ease;
    }}
    .sp-btn-yape:hover {{ background: var(--sp-yape-hover); }}
    .sp-btn-yape:disabled {{ opacity: 0.65; cursor: not-allowed; }}
    .sp-hint {{
      margin-top: 12px;
      font-size: 11.5px;
      color: var(--sp-muted);
      text-align: center;
    }}
    #statusScreenBrick_container {{
      display: none;
    }}
    .sp-footer {{
      margin-top: 16px;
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
    @media (max-width: 480px) {{
      .sp-summary {{ flex-direction: column; gap: 8px; padding: 16px; }}
      .sp-tabs {{ padding: 14px 16px 0; }}
      .sp-body {{ padding: 16px; }}
      .sp-amount {{ text-align: left; }}
    }}
  </style>
</head>
<body>
  {test_banner}
  <div class="sp-wrap">
    <div class="sp-brand-bar">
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
      <a class="sp-back" href="{back_url}">Cancelar y volver</a>
    </div>

    <div class="sp-card">
      <div class="sp-summary">
        <div>
          <h1 class="sp-concept">{concept}</h1>
          <div class="sp-meta">{product_code} · Ref. {order_ref}</div>
        </div>
        <div class="sp-amount">
          {symbol} {amount_str}
          <span class="sp-currency">{html.escape(currency)}</span>
        </div>
      </div>

      <div id="sp-tabs" class="sp-tabs" role="tablist" aria-label="Medios de pago">
        <button type="button" id="tab-brick" class="sp-tab" role="tab" aria-selected="true" aria-controls="panel-brick">
          Tarjetas · PagoEfectivo · MP
        </button>
        <button type="button" id="tab-yape" class="sp-tab sp-tab-yape" role="tab" aria-selected="false" aria-controls="panel-yape">
          <span class="sp-yape-pill">Y</span> Yape
        </button>
      </div>

      <div class="sp-body">
        <div id="sp-alert" class="sp-alert" role="alert"></div>

        <div id="panel-brick" role="tabpanel" aria-labelledby="tab-brick">
          <div id="paymentBrick_container"></div>
          <p class="sp-hint">Acepta Visa, Mastercard, Dinero en cuenta, PagoEfectivo y Plin vía código CIP.</p>
        </div>

        <div id="panel-yape" class="sp-yape-panel" role="tabpanel" aria-labelledby="tab-yape">
          <div class="sp-yape-info">
            <strong>¿Cómo obtener tu código de aprobación en Yape?</strong><br>
            Abre tu app <strong>Yape</strong> → Menú (☰) → <strong>Aprobar compras</strong> y copia el código de 6 dígitos.
          </div>
          <form id="sp-yape-form" novalidate>
            <div class="sp-field">
              <label for="yape-phone">Número de celular Yape</label>
              <input id="yape-phone" name="phoneNumber" type="tel" inputmode="numeric" maxlength="9" placeholder="987654321" autocomplete="tel-national" required>
            </div>
            <div class="sp-field">
              <label for="yape-otp">Código de aprobación (6 dígitos)</label>
              <input id="yape-otp" name="otp" type="text" inputmode="numeric" maxlength="6" placeholder="123456" autocomplete="one-time-code" required>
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

        <div id="statusScreenBrick_container"></div>
      </div>
    </div>

    <div class="sp-footer">
      <span class="sp-dot"></span>
      <span>Conexión cifrada SSL · Procesado por SOFIA PAY sobre Mercado Pago</span>
    </div>
  </div>

  <script>
    const SP_CFG = {config_json};
    const alertBox = document.getElementById("sp-alert");
    const tabsBar = document.getElementById("sp-tabs");
    const tabBrick = document.getElementById("tab-brick");
    const tabYape = document.getElementById("tab-yape");
    const panelBrick = document.getElementById("panel-brick");
    const panelYape = document.getElementById("panel-yape");
    const statusContainer = document.getElementById("statusScreenBrick_container");

    function showAlert(kind, msg) {{
      alertBox.className = "sp-alert " + (kind === "ok" ? "sp-alert-ok" : "sp-alert-error");
      alertBox.textContent = msg;
      alertBox.style.display = "block";
    }}

    function clearAlert() {{
      alertBox.style.display = "none";
    }}

    function selectTab(which) {{
      clearAlert();
      const isYape = which === "yape";
      tabBrick.setAttribute("aria-selected", isYape ? "false" : "true");
      tabYape.setAttribute("aria-selected", isYape ? "true" : "false");
      panelBrick.style.display = isYape ? "none" : "block";
      panelYape.classList.toggle("is-active", isYape);
    }}

    tabBrick.addEventListener("click", () => selectTab("brick"));
    tabYape.addEventListener("click", () => selectTab("yape"));

    let mpInstance = null;
    let bricksBuilder = null;

    async function showPendingStatusBrick(paymentId, fallbackUrl) {{
      if (!bricksBuilder || !paymentId) {{
        setTimeout(() => {{ window.location.href = fallbackUrl || SP_CFG.returnUrl; }}, 1200);
        return;
      }}
      tabsBar.style.display = "none";
      panelBrick.style.display = "none";
      panelYape.style.display = "none";
      statusContainer.style.display = "block";
      try {{
        await bricksBuilder.create("statusScreen", "statusScreenBrick_container", {{
          initialization: {{ paymentId: String(paymentId) }},
          customization: {{
            backUrls: {{
              error: SP_CFG.returnUrl,
              return: SP_CFG.returnUrl,
            }},
          }},
          callbacks: {{
            onReady: () => {{}},
            onError: () => {{
              window.location.href = fallbackUrl || SP_CFG.returnUrl;
            }},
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
        setTimeout(() => {{ window.location.href = data.redirect_url || SP_CFG.returnUrl; }}, 900);
        return {{ ok: true }};
      }}
      if (data.status === "pending" || data.status === "in_process" || data.status === "authorized") {{
        showAlert("ok", "Instrucciones de pago generadas. Completa tu pago con el código mostrado abajo.");
        await showPendingStatusBrick(data.payment_id, data.redirect_url);
        return {{ ok: true }};
      }}
      showAlert("error", data.message || "El pago fue rechazado. Puedes intentar con otra tarjeta o medio de pago.");
      return {{ ok: false }};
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
        showAlert("error", "Ingresa un número de celular Yape válido de 9 dígitos.");
        return;
      }}
      if (otp.length !== 6) {{
        showAlert("error", "Ingresa el código de aprobación Yape de 6 dígitos.");
        return;
      }}
      if (!email || !email.includes("@")) {{
        showAlert("error", "Ingresa un correo electrónico válido para tu comprobante.");
        return;
      }}

      btn.disabled = true;
      btn.textContent = "Procesando Yape...";
      try {{
        const yape = mpInstance.yape({{ otp, phoneNumber: phone }});
        const yapeToken = await yape.create();
        if (!yapeToken || !yapeToken.id) {{
          throw new Error("No se pudo validar el código Yape");
        }}
        await submitPaymentPayload({{
          payment_method_id: "yape",
          token: yapeToken.id,
          installments: 1,
          payer: {{ email }},
        }});
      }} catch (err) {{
        console.error("SOFIA PAY Yape error:", err);
        showAlert("error", "No se pudo validar tu código Yape. Verifica que el celular y código de 6 dígitos sean vigentes.");
      }} finally {{
        btn.disabled = false;
        btn.textContent = "Pagar {symbol} {amount_str} con Yape";
      }}
    }});

    (async function initSofiaPayBrick() {{
      if (typeof MercadoPago === "undefined") {{
        showAlert("error", "No se pudo cargar la pasarela de pago. Recarga la página e intenta nuevamente.");
        return;
      }}
      mpInstance = new MercadoPago(SP_CFG.publicKey, {{ locale: "es-PE" }});
      bricksBuilder = mpInstance.bricks();

      const initConfig = {{
        amount: SP_CFG.amount,
        payer: {{
          email: SP_CFG.payerEmail || undefined,
        }},
      }};
      const paymentMethods = {{
        creditCard: "all",
        debitCard: "all",
        ticket: "all",
        atm: "all",
        bankTransfer: "all",
        maxInstallments: 12,
      }};
      if (SP_CFG.preferenceId) {{
        initConfig.preferenceId = SP_CFG.preferenceId;
        paymentMethods.mercadoPago = "all";
      }}

      await bricksBuilder.create("payment", "paymentBrick_container", {{
        initialization: initConfig,
        customization: {{
          visual: {{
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
                .then((result) => (result.ok ? resolve() : reject()))
                .catch(() => {{
                  showAlert("error", "Error de conexión con SOFIA PAY. Intenta nuevamente.");
                  reject();
                }});
            }});
          }},
          onError: (err) => {{
            console.error("SOFIA PAY Brick error:", err);
            showAlert("error", "Error al inicializar el formulario de pago.");
          }},
        }},
      }});
    }})();
  </script>
</body>
</html>"""
