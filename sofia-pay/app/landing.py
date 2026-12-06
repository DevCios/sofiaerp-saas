"""Portada comercial pública de SOFIA PAY (https://sofiapay.app/)."""
from __future__ import annotations

LANDING_HTML = """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SOFIA PAY · Orquestador de Pagos para Negocios en Perú</title>
  <meta name="description" content="Una sola integración para cobrar con Tarjetas, Yape, PagoEfectivo y Mercado Pago en Perú. Conecta tu cuenta en 1 clic con OAuth y recibe el dinero directo en tu banco.">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #F8FAFC;
      --surface: #FFFFFF;
      --ink: #0F172A;
      --ink-2: #334155;
      --muted: #64748B;
      --border: #E2E8F0;
      --primary: #2563EB;
      --primary-hover: #1D4ED8;
      --navy: #0B2545;
      --ok: #059669;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: 'Inter', system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--ink);
      -webkit-font-smoothing: antialiased;
    }
    header {
      background: rgba(255,255,255,0.92);
      backdrop-filter: blur(8px);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 20;
    }
    .nav {
      max-width: 1100px;
      margin: 0 auto;
      padding: 14px 20px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }
    .brand {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
    }
    .wordmark { display: flex; flex-direction: column; line-height: 1.05; }
    .wordmark-main { font-size: 19px; font-weight: 700; letter-spacing: -0.025em; color: var(--navy); }
    .wordmark-main span { color: var(--primary); }
    .wordmark-sub { font-size: 9px; font-weight: 600; letter-spacing: 0.16em; color: var(--navy); margin-top: 2px; }
    .nav-links { display: flex; align-items: center; gap: 18px; }
    .nav-links a { font-size: 13.5px; font-weight: 500; color: var(--ink-2); text-decoration: none; }
    .nav-links a:hover { color: var(--ink); }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      padding: 10px 18px;
      border-radius: 9px;
      font-size: 13.5px;
      font-weight: 600;
      text-decoration: none;
      transition: background-color 150ms ease, border-color 150ms ease;
    }
    .btn-primary { background: var(--primary); color: #fff !important; }
    .btn-primary:hover { background: var(--primary-hover); }
    .btn-outline { background: #fff; color: var(--ink) !important; border: 1px solid var(--border); }
    .btn-outline:hover { border-color: #CBD5E1; background: #F8FAFC; }

    .hero {
      max-width: 1100px;
      margin: 0 auto;
      padding: 64px 20px 56px;
      display: grid;
      grid-template-columns: 1.15fr 0.85fr;
      gap: 44px;
      align-items: center;
    }
    .eyebrow {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: #EFF6FF;
      color: var(--primary);
      border: 1px solid #DBEAFE;
      border-radius: 999px;
      padding: 5px 12px;
      font-size: 12px;
      font-weight: 600;
      margin-bottom: 18px;
    }
    h1 {
      font-size: clamp(30px, 4.4vw, 44px);
      line-height: 1.12;
      letter-spacing: -0.03em;
      color: var(--navy);
      margin: 0 0 18px;
    }
    .lead {
      font-size: 16px;
      line-height: 1.6;
      color: var(--ink-2);
      margin: 0 0 28px;
      max-width: 540px;
    }
    .hero-ctas { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 26px; }
    .hero-chips { display: flex; flex-wrap: wrap; gap: 8px; }
    .chip {
      font-size: 12px;
      font-weight: 600;
      color: var(--ink-2);
      background: #fff;
      border: 1px solid var(--border);
      border-radius: 7px;
      padding: 5px 10px;
    }

    .mock-card {
      background: #fff;
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 24px;
      box-shadow: 0 16px 36px -14px rgba(15, 23, 42, 0.12);
    }
    .mock-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-bottom: 14px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 16px;
    }
    .mock-amount { font-size: 24px; font-weight: 700; font-variant-numeric: tabular-nums; }
    .mock-methods { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 16px; }
    .mock-m {
      border: 1.5px solid var(--border);
      border-radius: 9px;
      padding: 10px 6px;
      text-align: center;
      font-size: 12px;
      font-weight: 600;
      color: var(--ink-2);
    }
    .mock-m.active { border-color: var(--primary); background: #EFF6FF; color: var(--primary); }
    .mock-input {
      border: 1px solid #CBD5E1;
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 13px;
      color: var(--muted);
      margin-bottom: 10px;
      background: #FAFAF9;
    }
    .mock-btn {
      width: 100%;
      padding: 12px;
      border-radius: 9px;
      background: var(--primary);
      color: #fff;
      text-align: center;
      font-size: 13.5px;
      font-weight: 600;
      margin-top: 6px;
    }

    .section { max-width: 1100px; margin: 0 auto; padding: 36px 20px 64px; }
    .section h2 { font-size: 24px; letter-spacing: -0.02em; color: var(--navy); margin: 0 0 8px; }
    .section-sub { font-size: 14.5px; color: var(--muted); margin: 0 0 28px; }
    .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
    .feat {
      background: #fff;
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 22px;
    }
    .feat h3 { font-size: 15.5px; margin: 0 0 8px; color: var(--ink); }
    .feat p { font-size: 13.5px; line-height: 1.55; color: var(--muted); margin: 0; }

    footer {
      border-top: 1px solid var(--border);
      background: #fff;
      padding: 24px 20px;
      text-align: center;
      font-size: 12.5px;
      color: var(--muted);
    }
    @media (max-width: 860px) {
      .hero { grid-template-columns: 1fr; padding-top: 36px; gap: 28px; }
      .grid-3 { grid-template-columns: 1fr; }
      .nav-hide { display: none; }
    }
  </style>
</head>
<body>
  <header>
    <nav class="nav">
      <a class="brand" href="/">
        <svg width="30" height="34" viewBox="0 0 36 40" fill="none" aria-hidden="true">
          <path d="M18 2L4 8V19C4 28.5 10.2 35.6 18 38C25.8 35.6 32 28.5 32 19V8L18 2Z" fill="#FFFFFF" stroke="#0B2545" stroke-width="2.6" stroke-linejoin="round"/>
          <rect x="11.5" y="17.5" width="13" height="10.5" rx="2.5" fill="#2563EB"/>
          <path d="M14 17.5V14.5C14 12.3 15.8 10.5 18 10.5C20.2 10.5 22 12.3 22 14.5V17.5" stroke="#2563EB" stroke-width="2.4" stroke-linecap="round"/>
          <path d="M15.2 22.8L17.1 24.7L21 20.8" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <div class="wordmark">
          <span class="wordmark-main">SOFIA <span>PAY</span></span>
          <span class="wordmark-sub">PAGO SEGURO</span>
        </div>
      </a>
      <div class="nav-links">
        <a class="nav-hide" href="/docs">Documentación API</a>
        <a class="btn btn-outline" href="/portal/login">Iniciar sesión</a>
        <a class="btn btn-primary" href="/portal/register">Crear cuenta gratis</a>
      </div>
    </nav>
  </header>

  <section class="hero">
    <div>
      <div class="eyebrow">Orquestador de Pagos SaaS · Perú</div>
      <h1>Cobra con Tarjetas, Yape y PagoEfectivo en una sola integración.</h1>
      <p class="lead">
        Conecta la cuenta de Mercado Pago de tu negocio en <strong>1 clic vía OAuth</strong>.
        Tus clientes pagan en un checkout rápido y confiable bajo <strong>SOFIA PAY · Pago Seguro</strong>,
        y el dinero va <strong>directo a tu banco sin intermediarios</strong>.
      </p>
      <div class="hero-ctas">
        <a class="btn btn-primary" href="/portal/register">Crear cuenta de comercio →</a>
        <a class="btn btn-outline" href="/docs">Ver documentación API</a>
      </div>
      <div class="hero-chips">
        <span class="chip">Visa / Mastercard</span>
        <span class="chip">Yape OTP</span>
        <span class="chip">PagoEfectivo · Plin CIP</span>
        <span class="chip">Mercado Pago OAuth</span>
        <span class="chip">Webhooks HMAC-SHA256</span>
      </div>
    </div>

    <div class="mock-card" aria-hidden="true">
      <div class="mock-top">
        <div>
          <div style="font-size:12px;color:#059669;font-weight:600">✓ Comercio verificado</div>
          <div style="font-size:14px;font-weight:600;margin-top:2px">Pedido #S00128</div>
        </div>
        <div class="mock-amount">S/ 149.00</div>
      </div>
      <div class="mock-methods">
        <div class="mock-m active">Tarjeta</div>
        <div class="mock-m">Yape</div>
        <div class="mock-m">Efectivo / MP</div>
      </div>
      <div class="mock-input">4551 •••• •••• 0604</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
        <div class="mock-input">11 / 30</div>
        <div class="mock-input">CVV •••</div>
      </div>
      <div class="mock-btn">🔒 Pagar S/ 149.00</div>
      <div style="text-align:center;font-size:11px;color:#64748B;margin-top:10px">Cifrado SSL 256-bit · PCI-DSS SAQ-A</div>
    </div>
  </section>

  <section class="section">
    <h2>Diseñado para comercios, SaaS y marketplaces en Perú</h2>
    <p class="section-sub">Infraestructura de pagos desacoplada, auditable y lista para producción.</p>
    <div class="grid-3">
      <div class="feat">
        <h3>1 clic con OAuth (sin custodiar fondos)</h3>
        <p>Cada negocio conecta su propia cuenta de Mercado Pago con un clic. SOFIA PAY orquesta el checkout y los webhooks; el dinero llega directo al banco del comercio.</p>
      </div>
      <div class="feat">
        <h3>Checkout hospedado listo para convertir</h3>
        <p>Tarjetas abiertas al instante, Yape con código de aprobación de 6 dígitos y PagoEfectivo (código CIP compatible con bancos, agentes y Plin), 100% responsive.</p>
      </div>
      <div class="feat">
        <h3>Webhooks firmados e idempotencia estricta</h3>
        <p>Cada orden se crea con Idempotency-Key y cada evento se entrega con firma HMAC-SHA256, cola Outbox con reintentos exponenciales y conciliación automática.</p>
      </div>
    </div>
  </section>

  <footer>
    <strong>SOFIA PAY</strong> · Plataforma de Orquestación Tecnológica de Pagos · Parte del ecosistema <a href="https://sofiaerp.com" style="color:#2563EB;text-decoration:none;font-weight:600">SOFIA ERP</a>
  </footer>
</body>
</html>"""
