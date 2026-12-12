# -*- coding: utf-8 -*-
"""Portada pública de apisunat.pro (ADR-022 y ADR-028). Solo anuncia funciones que el Gateway tiene hoy."""
from html import escape

from app.api.billing import PLANS_CATALOG
from app.api.web_theme import BASE_CSS, FONTS, SITE_FOOTER, site_header


def _plan_rows() -> str:
    rows = []
    for code in ("FREE", "STARTER", "PRO"):
        plan = PLANS_CATALOG[code]
        price = f"{plan['price_pen']:.2f}".removesuffix(".00")
        quota = f"Hasta {plan['monthly_quota']:,} operaciones al mes" if code != "FREE" else plan["headline"]
        features = "".join(f"<li>{escape(f)}</li>" for f in plan["features"])
        button = "Empieza gratis" if code == "FREE" else f"Elegir {plan['name']}"
        rows.append(
            f'<article class="plan"><div><h3>{escape(plan["name"])}</h3><p class="muted">{escape(quota)}</p></div>'
            f"<ul>{features}</ul>"
            f'<p class="price">S/ {price} <small>{escape(plan["period_label"])}</small></p>'
            f'<a class="btn{"" if code == "PRO" else " ghost"}" href="/app?registro=1">{escape(button)}</a>'
            "</article>"
        )
    return "".join(rows)


def render_landing() -> str:
    return (
        _PAGE.replace("<!--FONTS-->", FONTS)
        .replace("/*BASE*/", BASE_CSS)
        .replace("<!--HEADER-->", site_header())
        .replace("<!--FOOTER-->", SITE_FOOTER)
        .replace("<!--PLANES-->", _plan_rows())
    )


_PAGE = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API SUNAT: facturación electrónica por API REST y MCP</title>
<meta name="description" content="Emite facturas, boletas y notas electrónicas a SUNAT desde tu sistema, por API REST o desde tu asistente de IA.">
<!--FONTS-->
<style>
/*BASE*/
.intro{padding-top:56px;padding-bottom:28px;display:grid;grid-template-columns:1.15fr .85fr;gap:24px 56px;align-items:end}
.intro .actions{margin-top:18px}

/* Intercambio: lo que envías y lo que recibes */
.exchange{background:var(--surface);border:1px solid var(--rule);border-radius:8px;overflow:hidden}
.ex-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;padding:10px 16px;border-bottom:1px solid var(--border)}
.ex-bar p{font-size:13.5px;color:var(--muted)}
.switch{display:inline-flex;border:1px solid var(--rule);border-radius:6px;overflow:hidden}
.switch button{border:0;background:var(--surface);color:var(--muted);font:500 13.5px var(--sans);padding:7px 14px;cursor:pointer}
.switch button[aria-pressed="true"]{background:var(--primary);color:#fff}
.panes{display:grid;grid-template-columns:1fr 1fr}
.pane{min-width:0;padding:16px}
.pane + .pane{border-left:1px solid var(--border);background:#FBFBFD}
.pane h2{font-size:14px;margin-bottom:10px}
.pane pre{font:12.5px/1.65 var(--mono);white-space:pre;overflow-x:auto}
.pane .k{color:var(--primary)} .pane .v{color:var(--teal)}
.track{display:grid;grid-template-columns:repeat(4,1fr);list-style:none;border-top:1px solid var(--border)}
.track li{padding:12px 16px 14px;font-size:13.5px;border-top:4px solid var(--teal);margin-top:-1px}
.track li + li{border-left:1px solid var(--border)}
.track strong{display:block;font-weight:600}
.track span{color:var(--muted);font-size:13px}
.track li.wait{border-top-color:#D97706;background:#FFF8EE}

.band{padding-top:64px;display:grid;grid-template-columns:280px 1fr;gap:20px 56px}
.band > div:first-child p{margin-top:8px}
.steps{list-style:none;counter-reset:p}
.steps li{counter-increment:p;display:grid;grid-template-columns:34px 1fr;padding:16px 0;border-top:1px solid var(--rule)}
.steps li::before{content:counter(p);font:500 15px var(--mono);color:var(--primary);padding-top:1px}
.steps h3{grid-column:2}
.steps p{grid-column:2;font-size:14.5px;color:var(--muted);max-width:66ch}
.facts{display:grid;grid-template-columns:1fr 1fr;column-gap:32px}
.facts div{padding:14px 0;border-top:1px solid var(--rule)}
.facts dt{font-weight:600}
.facts dd{font-size:14.5px;color:var(--muted)}

.prices{padding-top:64px}
.prices > p{margin:6px 0 18px}
.plans{background:var(--surface);border:1px solid var(--rule);border-radius:8px}
.plan{display:grid;grid-template-columns:200px 1fr 170px 170px;gap:12px 24px;align-items:center;padding:20px}
.plan + .plan{border-top:1px solid var(--border)}
.plan ul{list-style:none;display:grid;grid-template-columns:1fr 1fr;gap:3px 18px;font-size:14px}
.price{font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}
.price small{display:block;font-size:13px;font-weight:400;color:var(--muted)}

@media(max-width:900px){
  .intro,.band{grid-template-columns:1fr}
  .intro{padding-top:32px}
  .band,.prices{padding-top:48px}
  .panes{grid-template-columns:1fr}
  .pane + .pane{border-left:0;border-bottom:1px solid var(--border);order:-1}
  .track{grid-template-columns:1fr 1fr}
  .plan{grid-template-columns:1fr}
}
@media(max-width:560px){.facts,.plan ul{grid-template-columns:1fr}}
</style>
</head>
<body>
<!--HEADER-->
<main>
<div class="wrap intro">
  <h1>Emite comprobantes a SUNAT desde tu propio sistema</h1>
  <div>
    <p class="lead">Envías la venta en JSON. Nosotros armamos el XML, lo firmamos, lo mandamos a SUNAT y te devolvemos la respuesta.</p>
    <div class="actions">
      <a class="btn" href="/app?registro=1">Empieza gratis</a>
      <a class="btn ghost" href="/docs-portal">Leer la documentación</a>
    </div>
  </div>
</div>

<div class="wrap">
  <div class="exchange">
    <div class="ex-bar">
      <p>Ejemplo con datos ficticios. Prueba qué pasa cuando SUNAT no contesta.</p>
      <div class="switch" role="group" aria-label="Respuesta de SUNAT en el ejemplo">
        <button type="button" data-case="ok" aria-pressed="true">SUNAT responde</button>
        <button type="button" data-case="wait" aria-pressed="false">SUNAT no responde</button>
      </div>
    </div>
    <div class="panes">
      <div class="pane">
        <h2>Tú envías</h2>
<pre>curl https://apisunat.pro/api/v1/documents/emit \
  -H "X-API-Key: $APISUNAT_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "issuer_ruc": "20000000001",
    "doc_type": "01",
    "serie": "F001",
    "correlativo": "123",
    "issue_date": "2026-12-11",
    "customer": {
      "doc_type": "6",
      "doc_number": "20000000002",
      "name": "Cliente Demo S.A.C."
    },
    "items": [{
      "description": "Servicio de consultoría",
      "quantity": 1,
      "unit_price_without_tax": 100
    }]
  }'</pre>
      </div>
      <div class="pane" aria-live="polite">
        <h2>Recibes</h2>
<pre data-show="ok">{
  <span class="k">"status"</span>: <span class="v">"ACCEPTED"</span>,
  <span class="k">"sunat_code"</span>: <span class="v">"0"</span>,
  <span class="k">"sunat_message"</span>: <span class="v">"La Factura número
    F001-00000123, ha sido aceptada"</span>,
  <span class="k">"xml_filename"</span>:
    <span class="v">"20000000001-01-F001-00000123.xml"</span>,
  <span class="k">"digest_value"</span>: <span class="v">"…"</span>,
  <span class="k">"xml_url"</span>: <span class="v">"…"</span>,
  <span class="k">"cdr_url"</span>: <span class="v">"…"</span>
}</pre>
<pre data-show="wait" class="hidden">{
  <span class="k">"status"</span>: <span class="v">"RETRY_SCHEDULED"</span>,
  <span class="k">"sunat_code"</span>: <span class="v">null</span>,
  <span class="k">"xml_filename"</span>:
    <span class="v">"20000000001-01-F001-00000123.xml"</span>,
  <span class="k">"digest_value"</span>: <span class="v">"…"</span>,
  <span class="k">"xml_url"</span>: <span class="v">"…"</span>,
  <span class="k">"status_url"</span>: <span class="v">"…"</span>
}</pre>
      </div>
    </div>
    <ol class="track">
      <li><strong>Recibido</strong><span>Revisamos los datos</span></li>
      <li><strong>Firmado</strong><span>XML UBL 2.1</span></li>
      <li><strong>Enviado</strong><span>Al servicio de SUNAT</span></li>
      <li id="last"><strong>Aceptado</strong><span>Con su constancia CDR</span></li>
    </ol>
  </div>
</div>

<section class="wrap band" id="como-funciona">
  <div><h2>De la prueba a producción</h2><p class="muted">Primero pruebas en SUNAT beta, sin efecto tributario.</p></div>
  <ol class="steps">
    <li><h3>Crea tu cuenta y añade tu RUC</h3><p>Puedes emitir comprobantes de prueba de inmediato.</p></li>
    <li><h3>Carga tus credenciales reales</h3><p>Para producción necesitas tu usuario SOL secundario y tu certificado digital. Con SOFIA ERP, el certificado se queda en tu Odoo.</p></li>
    <li><h3>Cambia a producción y emite</h3><p>Consulta el estado, descarga el XML y el CDR, o deja que un webhook firmado avise a tu sistema.</p></li>
  </ol>
</section>

<section class="wrap band">
  <div><h2>Lo que incluye</h2></div>
  <dl class="facts">
    <div><dt>Comprobantes</dt><dd>Facturas, boletas, notas de crédito y de débito, resúmenes diarios y comunicaciones de baja.</dd></div>
    <div><dt>Reintentos</dt><dd>Si SUNAT está caído, volvemos a enviar y recuperamos el CDR cuando el comprobante ya figura registrado.</dd></div>
    <div><dt>XML propio</dt><dd>También puedes enviar tu XML ya firmado.</dd></div>
    <div><dt>Consultas</dt><dd>RUC, DNI y tipo de cambio para completar tus formularios.</dd></div>
    <div><dt>Asistentes de IA</dt><dd>Servidor MCP para emitir o consultar desde Claude o ChatGPT. Puedes revocar el acceso cuando quieras.</dd></div>
    <div><dt>Consulta pública</dt><dd>Tus clientes verifican y descargan su comprobante en línea.</dd></div>
  </dl>
</section>

<section class="wrap prices" id="planes">
  <h2>Planes en soles</h2>
  <p class="muted">Empieza gratis y cambia de plan cuando lo necesites.</p>
  <div class="plans"><!--PLANES--></div>
</section>
</main>
<!--FOOTER-->
<script>
(function () {
  var buttons = document.querySelectorAll('.switch button');
  var last = document.getElementById('last');
  buttons.forEach(function (b) {
    b.addEventListener('click', function () {
      var wait = b.dataset.case === 'wait';
      buttons.forEach(function (o) { o.setAttribute('aria-pressed', String(o === b)); });
      document.querySelectorAll('[data-show]').forEach(function (p) { p.classList.toggle('hidden', p.dataset.show !== b.dataset.case); });
      last.classList.toggle('wait', wait);
      last.querySelector('strong').textContent = wait ? 'Reintento programado' : 'Aceptado';
      last.querySelector('span').textContent = wait ? 'Lo volvemos a enviar solos' : 'Con su constancia CDR';
    });
  });
})();
</script>
</body>
</html>"""
