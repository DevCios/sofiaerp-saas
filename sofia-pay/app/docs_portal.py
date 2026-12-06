"""Portal de Documentación para Desarrolladores de SOFIA PAY (/docs).

Diseño unificado con la identidad fintech de SOFIA PAY (#0B2545 Navy, #2563EB Primary,
#059669 Emerald, fondo #F8FAFC y superficies #FFFFFF). Solo lectura pública; los endpoints /v1/*
permanecen protegidos por lista blanca de IPs en Nginx y Bearer API Key.
"""

DOCS_HTML = """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>SOFIA PAY — Documentación API para Desarrolladores</title>
  <link rel="preconnect" href="https://fonts.googleapis.com"/>
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet"/>
  <style>
    :root {
      --navy: #0B2545;
      --primary: #2563EB;
      --primary-hover: #1D4ED8;
      --emerald: #059669;
      --emerald-soft: #ECFDF5;
      --bg: #F8FAFC;
      --surface: #FFFFFF;
      --border: #E2E8F0;
      --text: #0F172A;
      --text-2: #334155;
      --muted: #64748B;
      --code-bg: #0F172A;
      --code-fg: #E2E8F0;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }
    header {
      background: rgba(255,255,255,0.94);
      backdrop-filter: blur(8px);
      color: var(--navy);
      padding: 13px 24px;
      position: sticky;
      top: 0;
      z-index: 20;
      border-bottom: 1px solid var(--border);
    }
    .nav-inner {
      max-width: 1120px;
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
    }
    .brand {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
      color: var(--navy);
    }
    .wordmark { display: flex; flex-direction: column; line-height: 1.05; }
    .wordmark-main { font-size: 18px; font-weight: 700; letter-spacing: -0.025em; color: var(--navy); }
    .wordmark-main span { color: var(--primary); }
    .wordmark-sub { font-size: 9px; font-weight: 600; letter-spacing: 0.16em; color: var(--navy); margin-top: 2px; }
    .brand-pill {
      background: #EFF6FF;
      color: var(--primary);
      border: 1px solid #DBEAFE;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 0.72rem;
      font-weight: 600;
    }
    .nav-actions {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 9px;
      font-size: 0.83rem;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid transparent;
      transition: background-color 150ms ease, border-color 150ms ease;
    }
    .btn-light {
      background: #FFFFFF;
      color: var(--text-2);
      border-color: var(--border);
    }
    .btn-light:hover { background: #F8FAFC; border-color: #CBD5E1; color: var(--text); }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover { background: var(--primary-hover); }
    main {
      max-width: 1120px;
      margin: 24px auto 64px;
      padding: 0 20px;
      display: grid;
      grid-template-columns: 230px minmax(0, 1fr);
      gap: 24px;
    }
    @media (max-width: 860px) {
      main { grid-template-columns: 1fr; }
      aside { position: static !important; }
    }
    aside {
      position: sticky;
      top: 76px;
      align-self: start;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
    }
    aside h3 {
      margin: 4px 8px 10px;
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
    }
    aside a {
      display: block;
      padding: 7px 10px;
      border-radius: 8px;
      color: var(--text-2);
      text-decoration: none;
      font-size: 0.86rem;
      font-weight: 500;
    }
    aside a:hover { background: #EFF6FF; color: var(--primary); }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 26px 28px;
      margin-bottom: 20px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
    }
    h1 { margin: 0 0 8px; font-size: 1.55rem; color: var(--navy); letter-spacing: -0.025em; }
    h2 { margin: 0 0 12px; font-size: 1.15rem; color: var(--navy); border-bottom: 1px solid var(--border); padding-bottom: 10px; }
    h3 { margin: 18px 0 8px; font-size: 0.96rem; color: var(--text); }
    p { margin: 0 0 12px; color: var(--text-2); font-size: 0.92rem; }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 12px;
      margin-top: 16px;
    }
    .kpi {
      border-radius: 10px;
      padding: 13px 15px;
      border: 1px solid var(--border);
    }
    .kpi-navy { background: #F8FAFC; border-color: #CBD5E1; }
    .kpi-emerald { background: var(--emerald-soft); border-color: #A7F3D0; }
    .kpi-blue { background: #EFF6FF; border-color: #BFDBFE; }
    .kpi-label { font-size: 0.72rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
    .kpi-val { font-size: 0.93rem; font-weight: 700; color: var(--text); margin-top: 4px; word-break: break-word; }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.74rem;
      font-weight: 700;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      vertical-align: middle;
    }
    .b-post { background: #ECFDF5; color: var(--emerald); }
    .b-get { background: #EFF6FF; color: #1D4ED8; }
    .b-ok { background: #DCFCE7; color: #166534; }
    .b-warn { background: #FEF3C7; color: #92400E; }
    .b-err { background: #FEE2E2; color: #991B1B; }
    code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.84em;
      background: #F1F5F9;
      padding: 1px 5px;
      border-radius: 5px;
      color: #0F172A;
    }
    .code-wrap { position: relative; margin: 10px 0 16px; }
    pre {
      margin: 0;
      background: var(--code-bg);
      color: var(--code-fg);
      padding: 14px 16px;
      border-radius: 10px;
      overflow-x: auto;
      font-size: 0.82rem;
      line-height: 1.5;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    .copy-btn {
      position: absolute;
      top: 8px;
      right: 8px;
      background: rgba(255,255,255,0.12);
      color: #E2E8F0;
      border: 1px solid rgba(255,255,255,0.2);
      border-radius: 6px;
      padding: 3px 9px;
      font-size: 0.74rem;
      font-weight: 600;
      cursor: pointer;
    }
    .copy-btn:hover { background: rgba(255,255,255,0.24); }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.87rem;
      margin: 10px 0 14px;
    }
    th, td {
      text-align: left;
      padding: 9px 10px;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }
    th {
      background: #F9FAFB;
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
    }
    .note {
      background: #FFFBEB;
      border: 1px solid #FDE68A;
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 0.87rem;
      color: #78350F;
      margin: 12px 0;
    }
  </style>
</head>
<body>
  <header>
    <div class="nav-inner">
      <a class="brand" href="/">
        <svg width="28" height="32" viewBox="0 0 36 40" fill="none" aria-hidden="true">
          <path d="M18 2L4 8V19C4 28.5 10.2 35.6 18 38C25.8 35.6 32 28.5 32 19V8L18 2Z" fill="#FFFFFF" stroke="#0B2545" stroke-width="2.6" stroke-linejoin="round"/>
          <rect x="11.5" y="17.5" width="13" height="10.5" rx="2.5" fill="#2563EB"/>
          <path d="M14 17.5V14.5C14 12.3 15.8 10.5 18 10.5C20.2 10.5 22 12.3 22 14.5V17.5" stroke="#2563EB" stroke-width="2.4" stroke-linecap="round"/>
          <path d="M15.2 22.8L17.1 24.7L21 20.8" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <div class="wordmark">
          <span class="wordmark-main">SOFIA <span>PAY</span></span>
          <span class="wordmark-sub">DEVELOPERS</span>
        </div>
        <span class="brand-pill">API v1 · OpenAPI 3.1</span>
      </a>
      <div class="nav-actions">
        <a class="btn btn-light" href="/">Portada</a>
        <a class="btn btn-light" href="/portal">Portal Clientes</a>
        <a class="btn btn-light" href="/openapi.json" target="_blank">openapi.json</a>
        <a class="btn btn-primary" href="/swagger" target="_blank">Swagger UI</a>
      </div>
    </div>
  </header>

  <main>
    <aside>
      <h3>Contenido</h3>
      <a href="#resumen">1. Resumen y URL base</a>
      <a href="#auth">2. Autenticación e Idempotencia</a>
      <a href="#crear-orden">3. Crear Orden de Pago</a>
      <a href="#otros-endpoints">4. Consultar, Reintentar y Reembolsar</a>
      <a href="#webhooks">5. Webhooks Firmados (HMAC)</a>
      <a href="#estados">6. Estados y Transiciones</a>
      <a href="#errores">7. Códigos HTTP (RFC 9457)</a>
    </aside>

    <div>
      <section class="card" id="resumen">
        <h1>Documentación API — SOFIA PAY</h1>
        <p>
          <strong>SOFIA PAY</strong> es la plataforma de orquestación de pagos para comercios, tiendas online y aplicaciones SaaS en Perú.
          Con una sola integración aceptas <strong>Tarjetas (Visa/Mastercard), Yape OTP, PagoEfectivo (bancos, agentes y Plin vía CIP) y Mercado Pago Wallet</strong>
          en un checkout hospedado seguro (PCI-DSS SAQ-A), conectando la cuenta propia de cada negocio en 1 clic vía <strong>OAuth 2.0</strong>
          para que el dinero llegue directo a su banco sin intermediación.
        </p>
        <div class="kpi-grid">
          <div class="kpi kpi-navy">
            <div class="kpi-label">URL Base</div>
            <div class="kpi-val">https://sofiapay.app</div>
          </div>
          <div class="kpi kpi-emerald">
            <div class="kpi-label">Medios en Perú (PEN)</div>
            <div class="kpi-val">Tarjetas · Yape · PagoEfectivo · MP</div>
          </div>
          <div class="kpi kpi-blue">
            <div class="kpi-label">Seguridad API &amp; Webhooks</div>
            <div class="kpi-val">Bearer spk_... · HMAC-SHA256</div>
          </div>
        </div>
      </section>

      <section class="card" id="auth">
        <h2>2. Autenticación e <code>Idempotency-Key</code></h2>
        <p>Toda llamada a <code>/v1/*</code> pasa por dos capas obligatorias:</p>
        <table>
          <thead><tr><th>Capa</th><th>Detalle</th><th>Si falla</th></tr></thead>
          <tbody>
            <tr><td><strong>1. Lista blanca de IP</strong></td><td>Solo las IPs públicas registradas de tu servidor pueden acceder a <code>/v1/*</code>.</td><td><code>403 Forbidden</code></td></tr>
            <tr><td><strong>2. API Key Bearer</strong></td><td>Cabecera <code>Authorization: Bearer spk_&lt;key_id_12hex&gt;_&lt;secreto&gt;</code>. Cada consumidor solo ve sus propias órdenes.</td><td><code>401 Unauthorized</code></td></tr>
            <tr><td><strong>3. Permisos (scopes)</strong></td><td><code>orders:write</code> por defecto (crear, consultar, reintentar, cancelar). <code>refunds:write</code> solo si está habilitado.</td><td><code>403 Forbidden</code></td></tr>
          </tbody>
        </table>
        <h3>Requisitos de <code>Idempotency-Key</code></h3>
        <p>
          Es <strong>obligatoria</strong> en <code>POST /v1/payment-orders</code>, <code>POST /v1/payment-orders/{id}/attempts</code>
          y <code>POST /v1/payment-orders/{id}/refunds</code>. Debe tener entre <strong>8 y 128 caracteres</strong>.
        </p>
        <ul>
          <li>Misma <code>Idempotency-Key</code> + <strong>mismo cuerpo JSON</strong> (mismo SHA-256) → devuelve la <strong>misma orden</strong> sin duplicar cobros.</li>
          <li>Misma <code>Idempotency-Key</code> + <strong>cuerpo diferente</strong> → <code>409 Conflict</code>.</li>
          <li>Si recibes <code>502</code> o timeout de red, reintenta siempre usando la <strong>misma</strong> <code>Idempotency-Key</code>.</li>
        </ul>
      </section>

      <section class="card" id="crear-orden">
        <h2>3. Crear Orden de Pago</h2>
        <p><span class="badge b-post">POST</span> <code>https://sofiapay.app/v1/payment-orders</code></p>
        <p>No se admiten campos adicionales (<code>additionalProperties: false</code>). El importe debe enviarse como texto con exactamente 2 decimales (<code>^[0-9]{1,10}\.[0-9]{2}$</code>).</p>

        <h3>Ejemplo Request (<code>curl</code>)</h3>
        <div class="code-wrap">
          <button class="copy-btn" onclick="copyCode(this)">Copiar</button>
          <pre>curl -X POST https://sofiapay.app/v1/payment-orders \\
  -H "Authorization: Bearer spk_xxxxxxxxxxxx_tu_secreto" \\
  -H "Idempotency-Key: order-APP-ORD-000123" \\
  -H "Content-Type: application/json" \\
  -d '{
    "consumer_order_ref": "APP-ORD-000123",
    "product_code": "MI-APP",
    "organization_ref": "org-42",
    "customer_ref": "cust-99",
    "payer_email": "cliente@empresa.pe",
    "concept": "Suscripción Plan Pro — 1 mes",
    "currency": "PEN",
    "amount": "29.90",
    "return_url": "https://miapp.com/pagos/retorno?ref=APP-ORD-000123",
    "expires_in_minutes": 1440,
    "correlation_id": "req-abc-123"
  }'</pre>
        </div>

        <table>
          <thead><tr><th>Campo</th><th>Tipo</th><th>Req.</th><th>Reglas</th></tr></thead>
          <tbody>
            <tr><td><code>consumer_order_ref</code></td><td>string</td><td>Sí</td><td>1–64 chars. Único por consumidor.</td></tr>
            <tr><td><code>product_code</code></td><td>string</td><td>Sí</td><td>1–40 chars (ej. <code>MI-APP</code>).</td></tr>
            <tr><td><code>organization_ref</code></td><td>string</td><td>Sí</td><td>1–64 chars (empresa/workspace).</td></tr>
            <tr><td><code>concept</code></td><td>string</td><td>Sí</td><td>1–120 chars. Descripción visible en checkout.</td></tr>
            <tr><td><code>currency</code></td><td>string</td><td>Sí</td><td><code>"PEN"</code></td></tr>
            <tr><td><code>amount</code></td><td>string</td><td>Sí</td><td>Decimal positivo con 2 decimales (ej. <code>"29.90"</code>).</td></tr>
            <tr><td><code>return_url</code></td><td>string</td><td>Sí</td><td>HTTPS y dominio dentro de <code>allowed_return_hosts</code> (máx. 500).</td></tr>
            <tr><td><code>payer_email</code></td><td>email</td><td>No</td><td>Opcional. Precarga el correo del comprador.</td></tr>
            <tr><td><code>customer_ref</code></td><td>string</td><td>No</td><td>Máx. 64 chars.</td></tr>
            <tr><td><code>expires_in_minutes</code></td><td>integer</td><td>No</td><td><code>15..4320</code> (default <code>1440</code> = 24h).</td></tr>
            <tr><td><code>correlation_id</code></td><td>string</td><td>No</td><td>Máx. 64 chars. Se reenvía en el webhook.</td></tr>
          </tbody>
        </table>

        <h3>Respuesta (<span class="badge b-ok">201 Created</span>)</h3>
        <div class="code-wrap">
          <button class="copy-btn" onclick="copyCode(this)">Copiar</button>
          <pre>{
  "id": "po_000VcZPS6g7r0R9KGn3sNyWn",
  "status": "pending",
  "consumer_order_ref": "APP-ORD-000123",
  "product_code": "MI-APP",
  "organization_ref": "org-42",
  "concept": "Suscripción Plan Pro — 1 mes",
  "currency": "PEN",
  "amount": "29.90",
  "amount_refunded": "0.00",
  "checkout_url": "https://sofiapay.app/pagar/po_000VcZPS6g7r0R9KGn3sNyWn",
  "expires_at": "2026-12-02T19:00:00Z",
  "provider": "mercadopago",
  "transactions": [],
  "created_at": "2026-12-01T19:00:00Z",
  "updated_at": "2026-12-01T19:00:00Z"
}</pre>
        </div>
        <p>Redirige al comprador a <code>checkout_url</code>. Solo viene poblado mientras <code>status</code> sea <code>pending</code> o <code>rejected</code>.</p>
      </section>

      <section class="card" id="otros-endpoints">
        <h2>4. Consultar, Reintentar, Cancelar y Reembolsar</h2>
        <table>
          <thead><tr><th>Método</th><th>Ruta</th><th>Uso</th><th>Headers extra</th></tr></thead>
          <tbody>
            <tr><td><span class="badge b-get">GET</span></td><td><code>/v1/payment-orders/{id}</code></td><td>Consulta estado real y arreglo <code>transactions[]</code> (respaldo del webhook).</td><td><code>Authorization</code></td></tr>
            <tr><td><span class="badge b-post">POST</span></td><td><code>/v1/payment-orders/{id}/attempts</code></td><td>Genera nuevo <code>checkout_url</code> tras rechazo o vencimiento sin duplicar la orden.</td><td><code>Authorization</code> + <code>Idempotency-Key</code></td></tr>
            <tr><td><span class="badge b-post">POST</span></td><td><code>/v1/payment-orders/{id}/cancel</code></td><td>Cancela una orden pendiente (<code>409</code> si ya no está pendiente).</td><td><code>Authorization</code></td></tr>
            <tr><td><span class="badge b-post">POST</span></td><td><code>/v1/payment-orders/{id}/refunds</code></td><td>Reembolso total (omitir <code>amount</code>) o parcial. Body: <code>{"amount":"10.00","reason":"..."}</code>. Requiere scope <code>refunds:write</code>.</td><td><code>Authorization</code> + <code>Idempotency-Key</code></td></tr>
            <tr><td><span class="badge b-get">GET</span></td><td><code>/health</code></td><td>Estado público del servicio (<code>{"status":"ok"}</code>).</td><td>Ninguno</td></tr>
          </tbody>
        </table>
      </section>

      <section class="card" id="webhooks">
        <h2>5. Webhooks de Confirmación Firmados (HMAC-SHA256)</h2>
        <p>
          Cuando Mercado Pago confirma un pago, la Outbox de SOFIA PAY verifica el pago contra la API de Mercado Pago
          y envía un <code>POST</code> HTTPS a tu <code>webhook_url</code> con entrega <strong>al menos una vez</strong>
          (reintentos: <code>1m, 5m, 30m, 2h, 6h, 12h</code> hasta 12 intentos si no respondes <code>2xx</code>).
        </p>
        <div class="note">
          <strong>Regla crítica:</strong> nunca actives un pedido leyendo parámetros de la URL de retorno. Activa únicamente
          al recibir un evento <code>payment.approved</code> con firma HMAC válida o tras confirmar <code>status == "approved"</code>
          en <code>GET /v1/payment-orders/{id}</code>.
        </div>

        <h3>Cabeceras y Payload JSON (<code>payment.approved</code>)</h3>
        <div class="code-wrap">
          <button class="copy-btn" onclick="copyCode(this)">Copiar</button>
          <pre>POST https://miapp.com/api/sofia-pay/events
Content-Type: application/json
X-Sofia-Event-Id: evt_01J...
X-Sofia-Timestamp: 1764615600
X-Sofia-Signature: sha256=&lt;hmac_sha256_hex&gt;

{
  "event_id": "evt_01J...",
  "type": "payment.approved",
  "occurred_at": "2026-12-01T19:01:12.345678+00:00",
  "source": "sofia-pay",
  "correlation_id": "req-abc-123",
  "data": {
    "payment_order_id": "po_000VcZPS6g7r0R9KGn3sNyWn",
    "consumer_order_ref": "APP-ORD-000123",
    "amount": "29.90",
    "currency": "PEN",
    "provider_payment_id": "191600091883",
    "approved_at": "2026-12-01T19:01:10+00:00"
  }
}</pre>
        </div>

        <h3>Verificación de firma en Python y Node.js</h3>
        <div class="code-wrap">
          <button class="copy-btn" onclick="copyCode(this)">Copiar</button>
          <pre># Python
import hashlib, hmac, time

def verify_sofia_signature(secret: str, raw_body: bytes, ts_header: str, sig_header: str) -&gt; bool:
    if not secret or not ts_header or not sig_header:
        return False
    ts = int(ts_header)
    if abs(time.time() - ts) &gt; 300:  # ventana máxima 5 min
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        f"{ts}.".encode("utf-8") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, sig_header.strip())</pre>
        </div>

        <div class="code-wrap">
          <button class="copy-btn" onclick="copyCode(this)">Copiar</button>
          <pre>// Node.js / TypeScript
import crypto from "crypto";

export function verifySofiaSignature(secret: string, rawBody: Buffer, tsHeader: string, sigHeader: string): boolean {
  const ts = Number(tsHeader);
  if (!secret || !Number.isFinite(ts) || Math.abs(Date.now() / 1000 - ts) &gt; 300) return false;
  const payload = Buffer.concat([Buffer.from(`${ts}.`, "utf8"), rawBody]);
  const expected = "sha256=" + crypto.createHmac("sha256", secret).update(payload).digest("hex");
  const a = Buffer.from(expected, "utf8");
  const b = Buffer.from((sigHeader || "").trim(), "utf8");
  return a.length === b.length &amp;&amp; crypto.timingSafeEqual(a, b);
}</pre>
        </div>
        <p>Tipos de evento posibles: <code>payment.approved</code>, <code>payment.rejected</code>, <code>payment.cancelled</code>, <code>payment.refunded</code>, <code>payment.partially_refunded</code>, <code>payment.disputed</code>. Responde <code>204 No Content</code> (incluso si el <code>event_id</code> ya fue procesado).</p>
      </section>

      <section class="card" id="estados">
        <h2>6. Estados de Orden y Transacciones</h2>
        <table>
          <thead><tr><th>Estado</th><th>Significado</th><th>Transiciones válidas</th></tr></thead>
          <tbody>
            <tr><td><span class="badge b-warn">pending</span></td><td>Creada o pago en proceso / pendiente (ej. PagoEfectivo).</td><td><code>approved</code>, <code>rejected</code>, <code>cancelled</code></td></tr>
            <tr><td><span class="badge b-err">rejected</span></td><td>Intento rechazado; permite nuevo intento con <code>POST /attempts</code>.</td><td><code>pending</code>, <code>approved</code>, <code>cancelled</code></td></tr>
            <tr><td><span class="badge b-ok">approved</span></td><td>Pago verificado (importe, moneda, referencia y cuenta receptora).</td><td><code>refunded</code>, <code>disputed</code></td></tr>
            <tr><td><span class="badge">cancelled</span></td><td>Cancelada por el consumidor o vencida por <code>expires_at</code>.</td><td><code>approved</code> <em>(si el pago entró antes de vencer el checkout)</em></td></tr>
            <tr><td><span class="badge b-err">disputed</span></td><td>Contracargo o mediación en curso.</td><td><code>approved</code>, <code>refunded</code></td></tr>
            <tr><td><span class="badge">refunded</span></td><td>Reembolso total aprobado (<code>amount_refunded &gt;= amount</code>).</td><td><em>Estado terminal</em></td></tr>
          </tbody>
        </table>
        <p>Cada objeto en <code>transactions[]</code> expone: <code>id</code>, <code>provider_payment_id</code>, <code>status</code>, <code>status_detail</code>, <code>amount</code>, <code>amount_refunded</code>, <code>fee_amount</code>, <code>net_amount</code>, <code>payment_method</code> (ej. <code>yape</code>, <code>visa</code>, <code>pagoefectivo_atm</code>) y <code>approved_at</code>.</p>
      </section>

      <section class="card" id="errores">
        <h2>7. Códigos HTTP (RFC 9457 — <code>application/problem+json</code>)</h2>
        <table>
          <thead><tr><th>HTTP</th><th>Causa</th><th>Acción recomendada</th></tr></thead>
          <tbody>
            <tr><td><code>400</code></td><td>Falta <code>Idempotency-Key</code> o longitud fuera de 8–128 chars.</td><td>Corregir cabecera.</td></tr>
            <tr><td><code>401</code></td><td>API key inválida o faltante.</td><td>Revisar <code>Authorization: Bearer spk_...</code>.</td></tr>
            <tr><td><code>403</code></td><td>IP no autorizada en Nginx o falta scope (ej. <code>refunds:write</code>).</td><td>Solicitar alta de IP/scope en <code>pay-01</code>.</td></tr>
            <tr><td><code>404</code></td><td>Orden inexistente o perteneciente a otro consumidor.</td><td>Verificar <code>payment_order_id</code>.</td></tr>
            <tr><td><code>409</code></td><td><code>Idempotency-Key</code> o <code>consumer_order_ref</code> ya usado con otro cuerpo, o estado incompatible.</td><td>Usar nueva clave/referencia o consultar estado.</td></tr>
            <tr><td><code>422</code></td><td>Error de validación (<code>return_url</code> no HTTPS/no autorizado, <code>amount</code> mal formateado).</td><td>Corregir payload.</td></tr>
            <tr><td><code>429</code></td><td>Límite de tasa excedido (30 req/min).</td><td>Aplicar backoff.</td></tr>
            <tr><td><code>502</code></td><td>Mercado Pago no respondió temporalmente.</td><td>Reintentar con la <strong>misma</strong> <code>Idempotency-Key</code>.</td></tr>
          </tbody>
        </table>
      </section>
    </div>
  </main>

  <script>
    function copyCode(btn) {
      const text = btn.parentElement.querySelector('pre').innerText;
      navigator.clipboard.writeText(text).then(() => {
        const old = btn.innerText;
        btn.innerText = '¡Copiado!';
        setTimeout(() => { btn.innerText = old; }, 1400);
      });
    }
  </script>
</body>
</html>
"""
