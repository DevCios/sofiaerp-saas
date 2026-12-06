"""Checkout hospedado de SOFIA PAY con Mercado Pago Payment Brick (sofiapay.app/pagar/{order_id})."""
import html
import json

from app.models import PaymentOrder
from app.services import money_str

_CURRENCY_SYMBOL = {"PEN": "S/", "USD": "US$"}


def render_checkout_page(order: PaymentOrder, public_key: str, environment: str) -> str:
    """Renderiza el checkout hospedado de SOFIA PAY con Payment Brick embebido (PCI SAQ-A)."""
    symbol = _CURRENCY_SYMBOL.get((order.currency or "PEN").upper(), order.currency or "PEN")
    amount_str = money_str(order.amount)
    amount_num = float(order.amount)
    concept = html.escape(order.concept or "Pago en línea")
    product_code = html.escape(order.product_code or "SOFIA")
    order_ref = html.escape(order.consumer_order_ref or order.id)
    back_url = html.escape(order.return_url or "/", quote=True)
    is_test = environment.lower() == "test"

    brick_config = {
        "orderId": order.id,
        "publicKey": public_key,
        "amount": amount_num,
        "payerEmail": order.payer_email or "",
        "processUrl": f"/pagar/{order.id}/process",
        "returnUrl": order.return_url,
    }
    config_json = json.dumps(brick_config).replace("</", "<\\/")
    test_banner = (
        '<div class="sp-test-banner">Modo de pruebas activo — usa tarjetas de prueba de Mercado Pago (sin cobro real)</div>'
        if is_test else ""
    )

    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <meta name="robots" content="noindex, nofollow"/>
  <title>Pagar {symbol} {amount_str} · SOFIA PAY</title>
  <link rel="preconnect" href="https://fonts.googleapis.com"/>
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"/>
  <script src="https://sdk.mercadopago.com/js/v2"></script>
  <style>
    :root {{
      --sp-canvas: #F7F7F5;
      --sp-surface: #FFFFFF;
      --sp-ink: #111827;
      --sp-body: #374151;
      --sp-muted: #6B7280;
      --sp-accent: #2563EB;
      --sp-accent-hover: #1D4ED8;
      --sp-ok: #059669;
      --sp-err: #B91C1C;
      --sp-hairline: rgba(17, 24, 39, 0.09);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--sp-canvas);
      color: var(--sp-body);
      font-size: 14px;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }}
    .sp-test-banner {{
      background: #FEF3C7;
      color: #92400E;
      border-bottom: 1px solid #FDE68A;
      text-align: center;
      padding: 8px 16px;
      font-size: 12.5px;
      font-weight: 500;
    }}
    .sp-wrap {{
      max-width: 520px;
      margin: 0 auto;
      padding: 24px 16px 40px;
    }}
    .sp-brand-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 16px;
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
      line-height: 1.1;
    }}
    .sp-wordmark-main {{
      font-size: 17px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: #0B2545;
    }}
    .sp-wordmark-main span {{
      color: var(--sp-accent);
    }}
    .sp-wordmark-sub {{
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.08em;
      color: #4B5563;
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
      border: 1px solid var(--sp-hairline);
      border-radius: 16px;
      box-shadow: 0 2px 8px rgba(17, 24, 39, 0.04);
      overflow: hidden;
    }}
    .sp-summary {{
      padding: 20px 24px;
      border-bottom: 1px solid var(--sp-hairline);
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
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
    .sp-body {{
      padding: 20px 24px 24px;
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
          <span class="sp-currency">{html.escape((order.currency or 'PEN').upper())}</span>
        </div>
      </div>
      <div class="sp-body">
        <div id="sp-alert" class="sp-alert" role="alert"></div>
        <div id="paymentBrick_container"></div>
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

    function showAlert(kind, msg) {{
      alertBox.className = "sp-alert " + (kind === "ok" ? "sp-alert-ok" : "sp-alert-error");
      alertBox.textContent = msg;
      alertBox.style.display = "block";
    }}

    (async function initSofiaPayBrick() {{
      if (typeof MercadoPago === "undefined") {{
        showAlert("error", "No se pudo cargar la pasarela de pago. Recarga la página e intenta nuevamente.");
        return;
      }}
      const mp = new MercadoPago(SP_CFG.publicKey, {{ locale: "es-PE" }});
      const bricksBuilder = mp.bricks();
      await bricksBuilder.create("payment", "paymentBrick_container", {{
        initialization: {{
          amount: SP_CFG.amount,
          payer: {{
            email: SP_CFG.payerEmail || undefined,
          }},
        }},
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
          paymentMethods: {{
            creditCard: "all",
            debitCard: "all",
            ticket: "all",
            bankTransfer: "all",
            maxInstallments: 12,
          }},
        }},
        callbacks: {{
          onReady: () => {{}},
          onSubmit: ({{ formData }}) => {{
            alertBox.style.display = "none";
            return new Promise((resolve, reject) => {{
              fetch(SP_CFG.processUrl, {{
                method: "POST",
                headers: {{ "Content-Type": "application/json", "Accept": "application/json" }},
                body: JSON.stringify(formData),
              }})
                .then(async (res) => {{
                  const data = await res.json().catch(() => ({{}}));
                  if (!res.ok) {{
                    showAlert("error", data.detail || "No se pudo procesar el pago. Verifica los datos e intenta nuevamente.");
                    reject();
                    return;
                  }}
                  if (data.status === "approved") {{
                    showAlert("ok", "Pago aprobado. Redirigiendo a tu comercio...");
                    resolve();
                    setTimeout(() => {{ window.location.href = data.redirect_url || SP_CFG.returnUrl; }}, 900);
                    return;
                  }}
                  if (data.status === "pending" || data.status === "in_process") {{
                    showAlert("ok", "Pago registrado en verificación. Redirigiendo...");
                    resolve();
                    setTimeout(() => {{ window.location.href = data.redirect_url || SP_CFG.returnUrl; }}, 1200);
                    return;
                  }}
                  showAlert("error", data.message || "El pago fue rechazado. Puedes intentar con otra tarjeta o medio de pago.");
                  reject();
                }})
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
