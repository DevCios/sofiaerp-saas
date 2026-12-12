# -*- coding: utf-8 -*-
"""
Portal de Documentación Interactiva estilo heyo-docs para API SUNAT (/docs-portal).
Sigue el Design System oficial SOFIA / Odoo 20 y carga dinámicamente /openapi-ai.json.
"""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.api.web_theme import BASE_CSS, FONTS, SITE_FOOTER, site_header

router = APIRouter()

DOCS_PORTAL_HTML = r"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Documentación — API SUNAT API &amp; MCP</title>
<!--FONTS-->
  <style>
/*BASE*/
    .subnav{background:var(--surface);border-bottom:1px solid var(--border);position:sticky;top:0;z-index:20}
    .subnav .wrap{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 20px}
    .nav-tabs{display:flex;flex-wrap:wrap;gap:22px}
    .nav-tab{background:none;border:0;border-bottom:3px solid transparent;padding:13px 0 10px;color:var(--muted);font:500 14.5px var(--sans);cursor:pointer}
    .nav-tab:hover{color:var(--text)}
    .nav-tab.active{color:var(--primary);border-bottom-color:var(--primary);font-weight:600}
    .subnav a{font-size:14px}
    .layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:48px;padding-top:32px}
    .sidebar{position:sticky;top:72px;align-self:start}
    .side-group{font-size:13.5px;font-weight:600;margin:20px 0 6px}
    .side-group:first-child{margin-top:0}
    .side-link{display:block;padding:5px 0;color:var(--muted);text-decoration:none;font-size:14px}
    .side-link:hover{color:var(--primary);text-decoration:underline}
    .content{max-width:760px}
    h1{font-size:30px;margin-bottom:12px}
    h2{font-size:19px;margin:30px 0 8px}
    p,li{font-size:15.5px;line-height:1.7}
    ul{padding-left:20px}
    li{margin-bottom:6px}
    code{background:#ECEDF2;padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
    pre{background:var(--surface);border:1px solid var(--rule);border-radius:8px;padding:16px;margin-top:8px;overflow-x:auto;font:13px/1.65 var(--mono)}
    .badge{display:inline-block;padding:2px 8px;border-radius:4px;font:500 12px var(--mono)}
    .b-get{background:var(--teal-soft);color:#0F766E} .b-post{background:var(--soft);color:#4C3D7A}
    .ep-box{border-top:1px solid var(--rule);padding:14px 0}
    @media(max-width:900px){.layout{grid-template-columns:1fr}.sidebar{display:none}}
  </style>
</head>
<body>
<!--HEADER-->
  <div class="subnav">
    <div class="wrap">
      <div class="nav-tabs">
        <button class="nav-tab active" onclick="switchDocTab('guide', this)">Guía</button>
        <button class="nav-tab" onclick="switchDocTab('examples', this)">Ejemplos y MCP</button>
        <button class="nav-tab" onclick="switchDocTab('openapi', this)">Referencia API</button>
      </div>
      <a href="/openapi-ai.json" target="_blank">Descargar OpenAPI (JSON)</a>
    </div>
  </div>

  <main><div class="wrap layout">
    <aside class="sidebar">
      <div class="side-group">Primeros pasos</div>
      <a class="side-link" href="#intro" onclick="switchDocTab('guide')">Qué es API SUNAT</a>
      <a class="side-link" href="#auth" onclick="switchDocTab('guide')">Autenticación (API Key &amp; OAuth 2.1)</a>
      <a class="side-link" href="#conventions" onclick="switchDocTab('guide')">Convenciones SUNAT</a>
      <div class="side-group">Asistentes de IA</div>
      <a class="side-link" href="#mcp-claude" onclick="switchDocTab('examples')">Claude &amp; Cursor (MCP)</a>
      <a class="side-link" href="#chatgpt" onclick="switchDocTab('examples')">ChatGPT Actions / OAuth</a>
      <a class="side-link" href="#curl" onclick="switchDocTab('examples')">Ejemplo cURL &amp; Python</a>
      <div class="side-group">Referencia</div>
      <a class="side-link" href="#ref-api" onclick="switchDocTab('openapi')">Endpoints OpenAPI 3.1</a>
    </aside>

    <div class="content">
      <!-- TAB GUIA -->
      <section id="sec-guide">
        <div class="doc" id="intro">
          <h1>Documentación de API SUNAT</h1>
          <p>
            <strong>API SUNAT</strong> es una pasarela resiliente de facturación electrónica para Perú (SUNAT).
            Recibe JSON limpio, valida reglas fiscales antes del envío, genera XML UBL 2.1, firma digitalmente con certificado <code>.pfx</code> en Bóveda Fernet
            y gestiona colas de reintentos automáticos y recuperación de CDR ante errores <code>1033</code>.
          </p>
          <h2 id="auth">Autenticación</h2>
          <ul>
            <li><strong>API Key aislada por RUC:</strong> envía <code>Authorization: Bearer sk_live_...</code> o <code>X-API-Key: sk_live_...</code>.</li>
            <li><strong>OAuth 2.1 + PKCE (S256):</strong> soportado nativamente en <code>/.well-known/oauth-authorization-server</code> y <code>/oauth/register</code> para conexión 1-clic en <strong>Claude.ai</strong> y <strong>ChatGPT Connectors</strong>.</li>
          </ul>
          <h2 id="conventions">Convenciones SUNAT</h2>
          <ul>
            <li>Las fechas usan formato <code>YYYY-MM-DD</code> en zona horaria <code>America/Lima</code>.</li>
            <li>Los códigos SUNAT se envían como texto: <code>"01"</code> (Factura), <code>"03"</code> (Boleta), <code>"10"</code> (Gravado IGV), <code>"NIU"</code> (Unidad).</li>
            <li><strong>Idempotencia estricta:</strong> reenviar el mismo <code>(issuer_ruc, doc_type, serie, correlativo)</code> nunca duplica el comprobante; retorna <code>idempotent_replay: true</code>.</li>
            <li><strong>Plazo legal SUNAT:</strong> 3 días calendario para Facturas/Notas y 7 días para Boletas.</li>
          </ul>
        </div>
      </section>

      <!-- TAB EJEMPLOS & MCP -->
      <section id="sec-examples" class="hidden">
        <div class="doc" id="mcp-claude">
          <h1>Conectar Claude, ChatGPT y Cursor (MCP)</h1>
          <p>API SUNAT expone un servidor <strong>Remote MCP (Streamable HTTP)</strong> en <code>https://apisunat.pro/mcp</code> con 6 herramientas fiscales.</p>
          <h2>1. Claude Code (1 comando)</h2>
          <pre>claude mcp add --transport http sofia-sunat https://apisunat.pro/mcp \
  --header "Authorization: Bearer sk_live_TU_API_KEY"</pre>
          <h2 id="chatgpt">2. ChatGPT (Connectors OAuth 2.1 o Custom GPT Actions)</h2>
          <pre>Remote MCP URL:   https://apisunat.pro/mcp
OAuth Discovery:  https://apisunat.pro/.well-known/oauth-authorization-server
OpenAPI AI URL:   https://apisunat.pro/openapi-ai.json</pre>
          <h2 id="curl">3. Emitir Factura vía cURL</h2>
          <pre>curl -X POST https://apisunat.pro/api/v1/documents/emit \
  -H "Authorization: Bearer sk_live_TU_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "issuer_ruc": "20600994345",
    "doc_type": "01",
    "serie": "FE01",
    "correlativo": "1",
    "issue_date": "2026-11-27",
    "currency": "PEN",
    "customer": {"doc_type": "6", "doc_number": "20100047218", "name": "CLIENTE DEMO S.A.C."},
    "items": [{"description": "Suscripción SOFIA ERP", "quantity": 1, "unit_price_without_tax": 100.00}]
  }'</pre>
        </div>
      </section>

      <!-- TAB REFERENCIA OPENAPI -->
      <section id="sec-openapi" class="hidden">
        <div class="doc" id="ref-api">
          <h1>Referencia OpenAPI 3.1</h1>
          <p>Cargada en tiempo real desde <code>/openapi-ai.json</code>.</p>
          <div id="openapiList">Cargando especificación...</div>
        </div>
      </section>
    </div>
  </div></main>
<!--FOOTER-->

<script>
function switchDocTab(name, btn) {
  ['guide', 'examples', 'openapi'].forEach(t => {
    document.getElementById('sec-' + t).classList.toggle('hidden', t !== name);
  });
  document.querySelectorAll('.nav-tab').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  if (name === 'openapi') loadOpenApi();
}

let OPENAPI_LOADED = false;
async function loadOpenApi() {
  if (OPENAPI_LOADED) return;
  try {
    const spec = await fetch('/openapi-ai.json').then(r => r.json());
    const box = document.getElementById('openapiList');
    const html = [];
    for (const [path, methods] of Object.entries(spec.paths || {})) {
      for (const [verb, meta] of Object.entries(methods)) {
        const cls = verb.toLowerCase() === 'get' ? 'b-get' : 'b-post';
        html.push(`
          <div class="ep-box">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
              <span class="badge ${cls}">${verb.toUpperCase()}</span>
              <code style="font-weight:700">${path}</code>
              <span style="font-size:12px;color:#6B7280">${meta.operationId || ''}</span>
            </div>
            <p style="margin:8px 0 0 0;font-size:13px">${meta.summary || ''}</p>
          </div>
        `);
      }
    }
    box.innerHTML = html.join('');
    OPENAPI_LOADED = true;
  } catch (e) {
    document.getElementById('openapiList').textContent = 'Error cargando /openapi-ai.json: ' + e.message;
  }
}
</script>
</body>
</html>
"""


DOCS_PORTAL_HTML = (
    DOCS_PORTAL_HTML.replace("<!--FONTS-->", FONTS)
    .replace("/*BASE*/", BASE_CSS)
    .replace("<!--HEADER-->", site_header("docs"))
    .replace("<!--FOOTER-->", SITE_FOOTER)
)


@router.get("/docs-portal", response_class=HTMLResponse, include_in_schema=False)
async def docs_portal():
    return HTMLResponse(content=DOCS_PORTAL_HTML)
