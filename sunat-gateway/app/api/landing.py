# -*- coding: utf-8 -*-
"""Portada pública de apisunat.pro (ADR-022). Solo anuncia funciones que el Gateway tiene hoy."""
from html import escape

from app.api.billing import PLANS_CATALOG


def _plan_cards() -> str:
    cards = []
    for code in ("FREE", "STARTER", "PRO"):
        plan = PLANS_CATALOG[code]
        price = f"{plan['price_pen']:.2f}".removesuffix(".00")
        quota = f"Hasta {plan['monthly_quota']:,} operaciones al mes" if code != "FREE" else plan["headline"]
        features = "".join(f"<li>{escape(f)}</li>" for f in plan["features"])
        button = "Empieza gratis" if code == "FREE" else f"Elegir {plan['name']}"
        cards.append(
            f'<article class="card plan{" featured" if code == "PRO" else ""}">'
            f"<h3>{escape(plan['name'])}</h3>"
            f'<p class="price">S/ {price} <small>{escape(plan["period_label"])}</small></p>'
            f'<p class="muted">{escape(quota)}</p><ul>{features}</ul>'
            f'<a class="btn{"" if code == "PRO" else " ghost"}" href="/app?registro=1">{escape(button)}</a>'
            "</article>"
        )
    return "".join(cards)


def render_landing() -> str:
    return _PAGE.replace("<!--PLANES-->", _plan_cards())


_PAGE = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API SUNAT: facturación electrónica por API REST y MCP</title>
<meta name="description" content="Emite facturas, boletas y notas electrónicas a SUNAT desde tu sistema, por API REST o desde tu asistente de IA.">
<style>
:root{--nav:#66598F;--primary:#714B67;--primary-hover:#5C3B53;--soft:#EAE6F8;--teal:#017E84;--teal-soft:#D9F2EE;
  --bg:#F6F7F9;--surface:#fff;--border:#E2E5EC;--text:#1F2937;--muted:#6B7280}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--text);line-height:1.55}
a{color:var(--teal)}
.wrap{max-width:1080px;margin:0 auto;padding:0 20px}
header{background:var(--nav);color:#fff;position:sticky;top:0;z-index:5}
header .wrap{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:60px}
.brand{font-weight:800;color:#fff;text-decoration:none;font-size:18px;white-space:nowrap}
nav{display:flex;align-items:center;gap:18px}
nav a{color:#fff;text-decoration:none;font-size:14px}
.btn{display:inline-block;background:var(--primary);color:#fff;text-decoration:none;font-weight:600;padding:11px 20px;border-radius:6px;border:1px solid var(--primary);text-align:center}
.btn:hover{background:var(--primary-hover)}
.btn.ghost{background:var(--surface);color:var(--primary)}
.btn.ghost:hover{background:var(--soft)}
.hero{display:grid;grid-template-columns:1.1fr .9fr;gap:40px;align-items:center;padding-top:64px;padding-bottom:64px}
h1{font-size:42px;line-height:1.12;letter-spacing:-.02em;margin-bottom:16px}
h1 em{font-style:normal;color:var(--primary)}
h2{font-size:28px;text-align:center;margin-bottom:8px}
h3{font-size:17px;margin-bottom:6px}
.lead{font-size:18px;color:var(--muted);margin-bottom:24px}
.actions{display:flex;flex-wrap:wrap;gap:12px}
.muted{color:var(--muted);font-size:14px}
section{padding:48px 0}
section > .wrap > .muted{text-align:center;margin-bottom:28px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:22px;min-width:0}
.card p{font-size:14px;color:var(--muted)}
.step{display:inline-grid;place-items:center;width:32px;height:32px;border-radius:50%;background:var(--soft);color:var(--primary);font-weight:800;margin-bottom:12px}
.invoice{box-shadow:0 18px 40px rgba(102,89,143,.18)}
.invoice .row{display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid var(--border);font-size:14px}
.badge{display:inline-block;background:var(--teal-soft);color:#0F766E;border-radius:20px;padding:3px 12px;font-size:12px;font-weight:700}
pre{background:#1F2937;color:#E5E7EB;border-radius:10px;padding:20px;overflow-x:auto;font-size:13px;line-height:1.6;max-width:760px;margin:0 auto}
.plan{display:flex;flex-direction:column;gap:10px}
.plan.featured{border:2px solid var(--primary)}
.plan ul{list-style:none;font-size:14px;flex:1}
.plan li{padding:5px 0;border-bottom:1px solid var(--border)}
.card .price{font-size:32px;font-weight:800;color:var(--text)}
.card .price small{font-size:14px;font-weight:500;color:var(--muted)}
footer{border-top:1px solid var(--border);padding:28px 0;font-size:13px;color:var(--muted)}
@media(max-width:820px){.hero,.grid{grid-template-columns:1fr}.hero{padding-top:36px;padding-bottom:36px}h1{font-size:32px}nav .opt{display:none}}
</style>
</head>
<body>
<header><div class="wrap">
  <a class="brand" href="/">API SUNAT</a>
  <nav>
    <a class="opt" href="#como-funciona">Cómo funciona</a>
    <a class="opt" href="#planes">Planes</a>
    <a class="opt" href="/docs-portal">Documentación</a>
    <a class="opt" href="/consulta">Consultar comprobante</a>
    <a href="/app">Ingresar</a>
  </nav>
</div></header>

<main>
<div class="wrap hero">
  <div>
    <h1>Tu sistema emite a <em>SUNAT</em> con una sola API</h1>
    <p class="lead">Facturas, boletas y notas electrónicas desde tu aplicación, desde SOFIA ERP o desde tu asistente de IA. Con reintentos cuando SUNAT no responde y un webhook cuando contesta.</p>
    <div class="actions">
      <a class="btn" href="/app?registro=1">Empieza gratis</a>
      <a class="btn ghost" href="/docs-portal">Leer la documentación</a>
    </div>
  </div>
  <div class="card invoice" aria-label="Ejemplo con datos ficticios">
    <p class="muted">Ejemplo con datos ficticios</p>
    <h3>Factura F001-00000123</h3>
    <div class="row"><span>Cliente</span><strong>Cliente Demo S.A.C.</strong></div>
    <div class="row"><span>Valor de venta</span><span>S/ 100.00</span></div>
    <div class="row"><span>IGV 18%</span><span>S/ 18.00</span></div>
    <div class="row"><span>Total</span><strong>S/ 118.00</strong></div>
    <p style="margin-top:14px"><span class="badge">Aceptada por SUNAT</span> &nbsp;XML · CDR</p>
  </div>
</div>

<section id="como-funciona"><div class="wrap">
  <h2>Cómo funciona</h2>
  <p class="muted">Primero pruebas en SUNAT beta, después pasas a producción.</p>
  <div class="grid">
    <article class="card"><span class="step">1</span><h3>Registra tu RUC</h3><p>Crea tu cuenta, añade tu empresa y prueba al instante. Para producción necesitas tu usuario SOL secundario y tu certificado digital; con SOFIA ERP, el certificado se queda en tu Odoo.</p></article>
    <article class="card"><span class="step">2</span><h3>Envía tu venta</h3><p>Mandas los datos en JSON y armamos el XML UBL 2.1, lo firmamos y lo enviamos. También puedes enviar tu propio XML ya firmado.</p></article>
    <article class="card"><span class="step">3</span><h3>Recibe la respuesta</h3><p>Consulta el estado, descarga el XML y el CDR, o deja que un webhook firmado avise a tu sistema.</p></article>
  </div>
</div></section>

<section><div class="wrap">
  <h2>Lo que incluye</h2>
  <p class="muted">Funciones disponibles hoy.</p>
  <div class="grid">
    <article class="card"><h3>Comprobantes</h3><p>Facturas, boletas, notas de crédito y de débito, resúmenes diarios y comunicaciones de baja.</p></article>
    <article class="card"><h3>Cola de contingencia</h3><p>Si SUNAT está caído, reintentamos el envío y recuperamos el CDR cuando el comprobante ya figura registrado.</p></article>
    <article class="card"><h3>Consultas</h3><p>RUC, DNI y tipo de cambio para completar tus formularios.</p></article>
    <article class="card"><h3>Asistentes de IA</h3><p>Servidor MCP para conectar Claude o ChatGPT y emitir o consultar conversando. Puedes revocar el acceso cuando quieras.</p></article>
    <article class="card"><h3>Consulta pública</h3><p>Tus clientes verifican y descargan su comprobante en línea.</p></article>
    <article class="card"><h3>SOFIA ERP</h3><p>Integración con Odoo: facturas desde tu ERP sin entregar el certificado a un tercero.</p></article>
  </div>
</div></section>

<section><div class="wrap">
  <h2>Una petición para emitir</h2>
  <p class="muted">Tu clave va en la cabecera <code>X-API-Key</code>.</p>
<pre>curl -X POST https://apisunat.pro/api/v1/documents/emit \
  -H "X-API-Key: $APISUNAT_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "issuer_ruc": "20000000001",
    "doc_type": "01",
    "serie": "F001",
    "correlativo": "123",
    "issue_date": "2026-12-11",
    "customer": {"doc_type": "6", "doc_number": "20000000002", "name": "Cliente Demo S.A.C."},
    "items": [{"description": "Servicio de consultoría", "quantity": 1, "unit_price_without_tax": 100}]
  }'</pre>
</div></section>

<section id="planes"><div class="wrap">
  <h2>Planes en soles</h2>
  <p class="muted">Empieza gratis y cambia de plan cuando lo necesites.</p>
  <div class="grid"><!--PLANES--></div>
</div></section>
</main>

<footer><div class="wrap">
  API SUNAT es un servicio independiente de SOFIA ERP. No es un sitio oficial de la SUNAT.
  &nbsp;·&nbsp; <a href="/docs-portal">Documentación</a> &nbsp;·&nbsp; <a href="/consulta">Consultar comprobante</a>
</div></footer>
</body>
</html>"""
