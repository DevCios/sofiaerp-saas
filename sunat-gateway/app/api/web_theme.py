# -*- coding: utf-8 -*-
"""
Estilo común de las páginas públicas de apisunat.pro (ADR-028).
Paleta oficial Odoo 20; tipografía IBM Plex; todo alineado a la izquierda.
"""

FONTS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
    'family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap">'
)

BASE_CSS = """
:root{--nav:#66598F;--primary:#714B67;--primary-hover:#5C3B53;--soft:#EAE6F8;--teal:#017E84;--teal-soft:#D9F2EE;
  --bg:#F6F7F9;--surface:#fff;--border:#E2E5EC;--rule:#CBD0DA;--text:#1F2937;--muted:#545D6B;
  --sans:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,Consolas,monospace}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{font-family:var(--sans);background:var(--bg);color:var(--text);line-height:1.55;-webkit-font-smoothing:antialiased;
  min-height:100vh;display:flex;flex-direction:column}
main{flex:1}
a{color:var(--teal);text-underline-offset:3px}
:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
.hidden{display:none !important}
.wrap{max-width:1120px;width:100%;margin:0 auto;padding:0 24px}
.top{background:var(--nav);color:#fff}
.top .wrap{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;column-gap:24px;min-height:58px;padding-top:8px;padding-bottom:8px}
.brand{font-weight:700;font-size:17px;color:#fff;text-decoration:none;white-space:nowrap}
.top nav{display:flex;flex-wrap:wrap;align-items:center;column-gap:22px}
.top nav a{color:#fff;font-size:14.5px;text-decoration:none;padding:6px 0;border-bottom:2px solid transparent}
.top nav a:hover,.top nav a[aria-current]{border-bottom-color:#fff}
h1{font-size:clamp(30px,4.6vw,46px);line-height:1.1;letter-spacing:-.022em;font-weight:700;text-wrap:balance}
h2{font-size:24px;line-height:1.25;letter-spacing:-.012em;font-weight:600}
h3{font-size:16px;font-weight:600}
code{font-family:var(--mono);font-size:.9em}
.lead{font-size:18px;color:var(--muted);max-width:60ch}
.muted{color:var(--muted);font-size:14.5px}
.btn{display:inline-flex;align-items:center;justify-content:center;min-height:42px;padding:9px 18px;border-radius:6px;
  background:var(--primary);border:1px solid var(--primary);color:#fff;font:600 14.5px/1.2 var(--sans);text-decoration:none;cursor:pointer}
.btn:hover{background:var(--primary-hover);border-color:var(--primary-hover)}
.btn.ghost{background:var(--surface);color:var(--primary);border-color:var(--rule)}
.btn.ghost:hover{background:var(--soft);border-color:var(--primary)}
.btn:disabled{opacity:.6;cursor:progress}
.actions{display:flex;flex-wrap:wrap;gap:10px}
.foot{border-top:1px solid var(--border);background:var(--surface);padding:22px 0;font-size:13.5px;color:var(--muted);margin-top:56px}
.foot .wrap{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px 24px}
.foot nav{display:flex;flex-wrap:wrap;gap:20px}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none !important;animation:none !important}}
"""

_NAV = (
    ("como-funciona", "/#como-funciona", "Cómo funciona"),
    ("planes", "/#planes", "Planes"),
    ("docs", "/docs-portal", "Documentación"),
    ("consulta", "/consulta", "Consultar comprobante"),
    ("app", "/app", "Ingresar"),
)


def site_header(current: str = "") -> str:
    links = ""
    for key, url, label in _NAV:
        mark = ' aria-current="page"' if key == current else ""
        links += f'<a href="{url}"{mark}>{label}</a>'
    return f'<header class="top"><div class="wrap"><a class="brand" href="/">API SUNAT</a><nav>{links}</nav></div></header>'


SITE_FOOTER = (
    '<footer class="foot"><div class="wrap">'
    "<p>API SUNAT es un servicio independiente de SOFIA ERP. No es un sitio oficial de la SUNAT.</p>"
    '<nav><a href="/docs-portal">Documentación</a><a href="/consulta">Consultar comprobante</a></nav>'
    "</div></footer>"
)
