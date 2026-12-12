# -*- coding: utf-8 -*-
"""
Portal Público de Consulta y Descarga de Comprobantes Electrónicos (API SUNAT).
Sigue estrictamente el Sistema de Diseño Oficial SOFIA / Odoo 20 (docs/design-system-odoo20.md).
"""
import time
from collections import defaultdict, deque
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.web_theme import BASE_CSS, FONTS, SITE_FOOTER, site_header
from app.core.database import get_db
from app.core.security import create_public_download_token, verify_public_download_token
from app.models import Document, Issuer

router = APIRouter()

# Rate limit ligero en memoria: máximo 20 consultas por minuto por IP
_RATE_LIMIT_MAX = 20
_RATE_LIMIT_WINDOW_SEC = 60.0
_IP_HITS: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(request: Request) -> None:
    ip = (
        request.headers.get("x-real-ip")
        or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    now = time.monotonic()
    bucket = _IP_HITS[ip]
    while bucket and (now - bucket[0]) > _RATE_LIMIT_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= _RATE_LIMIT_MAX:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiadas consultas en poco tiempo. Espera un minuto e intenta nuevamente.",
        )
    bucket.append(now)


class PublicConsultRequest(BaseModel):
    issuer_ruc: str = Field(..., pattern=r"^\d{11}$")
    doc_type: Literal["01", "03", "07", "08"]
    serie: str = Field(..., min_length=4, max_length=4)
    correlativo: str = Field(..., min_length=1, max_length=8)
    issue_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    total_amount: Decimal = Field(..., gt=0)

    @field_validator("serie")
    @classmethod
    def norm_serie(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("correlativo")
    @classmethod
    def norm_correlativo(cls, v: str) -> str:
        clean = v.strip().lstrip("0") or "1"
        if not clean.isdigit():
            raise ValueError("El número correlativo debe ser numérico.")
        return clean.zfill(8)


@router.post("/api/v1/public/consult", tags=["Public Portal"])
async def public_consult_document(
    body: PublicConsultRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Consulta pública anti-enumeración: exige coincidencia exacta de los 6 datos fiscales
    (RUC emisor, tipo, serie, correlativo, fecha de emisión y monto total).
    """
    _check_rate_limit(request)

    res = await db.execute(
        select(Document, Issuer)
        .join(Issuer, Issuer.id == Document.issuer_id)
        .where(
            Document.issuer_ruc == body.issuer_ruc,
            Document.doc_type == body.doc_type,
            Document.serie == body.serie,
            Document.correlativo == body.correlativo,
            Document.issue_date == body.issue_date,
        )
        .order_by(func.coalesce(Document.is_beta, False))
    )
    row = res.first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontró un comprobante que coincida exactamente con los datos ingresados.",
        )

    doc, issuer = row
    try:
        stored_total = Decimal(str(doc.total_amount)).quantize(Decimal("0.01"))
        req_total = body.total_amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise HTTPException(status_code=400, detail="Monto total inválido.")

    if stored_total != req_total:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontró un comprobante que coincida exactamente con los datos ingresados.",
        )

    dl_token = create_public_download_token(doc.id, ttl_minutes=10)
    has_xml = bool(doc.xml_path and Path(doc.xml_path).exists())
    has_cdr = bool(doc.cdr_path and Path(doc.cdr_path).exists())

    doc_type_labels = {
        "01": "Factura Electrónica",
        "03": "Boleta de Venta Electrónica",
        "07": "Nota de Crédito Electrónica",
        "08": "Nota de Débito Electrónica",
    }

    return {
        "document_id": doc.id,
        "issuer_ruc": issuer.ruc,
        "issuer_name": issuer.business_name,
        "issuer_address": issuer.address,
        "is_beta": issuer.is_beta if doc.is_beta is None else doc.is_beta,
        "doc_type": doc.doc_type,
        "doc_type_label": doc_type_labels.get(doc.doc_type, doc.doc_type),
        "number": f"{doc.serie}-{doc.correlativo}",
        "issue_date": doc.issue_date,
        "currency": doc.currency,
        "igv_amount": float(doc.igv_amount),
        "total_amount": float(doc.total_amount),
        "customer_doc_type": doc.customer_doc_type,
        "customer_doc_number": doc.customer_doc_number,
        "customer_name": doc.customer_name,
        "status": doc.status.value,
        "sunat_code": doc.sunat_code,
        "sunat_message": doc.sunat_message,
        "digest_value": doc.digest_value,
        "accepted_at": doc.accepted_at.isoformat() if doc.accepted_at else None,
        "has_xml": has_xml,
        "has_cdr": has_cdr,
        "xml_download_url": f"/api/v1/public/download/{doc.id}/xml?token={dl_token}" if has_xml else None,
        "cdr_download_url": f"/api/v1/public/download/{doc.id}/cdr?token={dl_token}" if has_cdr else None,
    }


@router.get("/api/v1/public/download/{doc_id}/{kind}", tags=["Public Portal"])
async def public_download_artifact(
    doc_id: str,
    kind: Literal["xml", "cdr"],
    token: str = Query(..., min_length=20),
    db: AsyncSession = Depends(get_db),
):
    """Descarga pública segura de XML o CDR mediante token JWT temporal de 10 minutos."""
    if not verify_public_download_token(token, doc_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El enlace de descarga expiró o es inválido. Realiza la consulta nuevamente.",
        )

    doc = await db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Comprobante no encontrado.")

    if kind == "xml":
        if not doc.xml_path or not Path(doc.xml_path).exists():
            raise HTTPException(status_code=404, detail="Archivo XML no disponible.")
        return Response(
            content=Path(doc.xml_path).read_bytes(),
            media_type="application/xml",
            headers={"Content-Disposition": f'attachment; filename="{doc.xml_filename}"'},
        )

    if not doc.cdr_path or not Path(doc.cdr_path).exists():
        raise HTTPException(status_code=404, detail="Constancia CDR aún no disponible.")
    cdr_name = Path(doc.cdr_path).name
    return Response(
        content=Path(doc.cdr_path).read_bytes(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{cdr_name}"'},
    )


PORTAL_HTML = r"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Consulta de Comprobantes Electrónicos — API SUNAT</title>
<!--FONTS-->
  <style>
/*BASE*/
    .page{max-width:820px;padding-top:40px}
    .page h1{font-size:30px}
    .page > p{margin:8px 0 22px}
    .sheet{background:var(--surface);border:1px solid var(--rule);border-radius:8px;padding:22px 24px;margin-bottom:20px}
    .form-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}
    label{display:block;font-size:13.5px;font-weight:500;margin-bottom:5px}
    input,select{width:100%;min-height:42px;background:var(--surface);border:1px solid var(--rule);border-radius:6px;padding:8px 11px;color:var(--text);font:400 14.5px var(--sans)}
    input:focus,select:focus{outline:2px solid var(--primary);outline-offset:0;border-color:var(--primary)}
    .sheet .actions{justify-content:flex-end;margin-top:18px}
    .btn-teal{background:var(--teal);border-color:var(--teal)}
    .btn-teal:hover{background:#01666B;border-color:#01666B}
    .btn-sec{background:var(--surface);color:var(--text);border-color:var(--rule)}
    .btn-sec:hover{background:var(--soft);border-color:var(--primary)}
    .alert-err{margin-top:14px;padding:12px 14px;border-radius:6px;background:#FDE2E2;color:#B91C1C;font-size:14px}
    .badge{padding:4px 10px;border-radius:4px;font-size:13px;font-weight:600}
    .b-ok{background:var(--teal-soft);color:#0F766E} .b-warn{background:#FDE8D7;color:#92400E}
    .b-err{background:#FDE2E2;color:#B91C1C} .b-info{background:var(--soft);color:#4C3D7A}
    .res-header{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;padding-bottom:14px}
    .res-grid{margin-bottom:18px}
    .res-item{display:grid;grid-template-columns:200px 1fr;gap:12px;padding:10px 0;border-top:1px solid var(--border);font-size:14.5px}
    .res-item .k{color:var(--muted)}
    .res-item .v{font-weight:500;word-break:break-word;font-variant-numeric:tabular-nums}
    .hash-box{border-top:1px solid var(--border);padding:12px 0;margin-bottom:8px;font-size:13px;word-break:break-all}
    #rDigest{font-family:var(--mono)}
    .dl-bar{display:flex;gap:10px;flex-wrap:wrap}
    @media(max-width:560px){.res-item{grid-template-columns:1fr;gap:2px}}
    @media print{.top,.no-print,.foot{display:none !important}body{background:#fff}.sheet{border:0;padding:0}}
  </style>
</head>
<body>

<!--HEADER-->

<main class="wrap page">
  <h1 class="no-print">Consulta tu comprobante</h1>
  <p class="lead no-print">Escribe los datos tal como figuran en tu factura, boleta o nota para ver su estado en SUNAT y descargar el XML y la constancia CDR.</p>

  <div class="sheet no-print">
    <form id="consultForm" onsubmit="doConsult(event)">
      <div class="form-grid">
        <div>
          <label for="fRuc">RUC del emisor (11 dígitos)</label>
          <input id="fRuc" required pattern="\d{11}" maxlength="11" placeholder="20600994345" />
        </div>
        <div>
          <label for="fType">Tipo de comprobante</label>
          <select id="fType" required>
            <option value="01">01 — Factura Electrónica</option>
            <option value="03">03 — Boleta de Venta Electrónica</option>
            <option value="07">07 — Nota de Crédito Electrónica</option>
            <option value="08">08 — Nota de Débito Electrónica</option>
          </select>
        </div>
        <div>
          <label for="fSerie">Serie (4 caracteres)</label>
          <input id="fSerie" required minlength="4" maxlength="4" placeholder="FE01" style="text-transform:uppercase" />
        </div>
        <div>
          <label for="fCorr">Número correlativo</label>
          <input id="fCorr" required pattern="\d{1,8}" maxlength="8" placeholder="00000001 o 1" />
        </div>
        <div>
          <label for="fDate">Fecha de emisión</label>
          <input id="fDate" type="date" required />
        </div>
        <div>
          <label for="fTotal">Importe total exacto</label>
          <input id="fTotal" type="number" step="0.01" min="0.01" required placeholder="118.00" />
        </div>
      </div>

      <div id="errBox" class="alert-err hidden"></div>

      <div class="actions">
        <button type="button" class="btn btn-sec" onclick="resetForm()">Limpiar</button>
        <button type="submit" id="btnSubmit" class="btn">Consultar comprobante</button>
      </div>
    </form>
  </div>

  <div id="resultCard" class="sheet hidden">
    <div class="res-header">
      <div>
        <div id="rDocTitle" style="font-size:19px;font-weight:600"></div>
        <div id="rIssuer" class="muted"></div>
      </div>
      <div id="rBadges" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"></div>
    </div>

    <div class="res-grid">
      <div class="res-item"><div class="k">Fecha de emisión</div><div class="v" id="rDate">-</div></div>
      <div class="res-item"><div class="k">Importe total</div><div class="v" id="rTotal">-</div></div>
      <div class="res-item"><div class="k">IGV</div><div class="v" id="rIgv">-</div></div>
      <div class="res-item"><div class="k">Cliente o receptor</div><div class="v" id="rCustomer">-</div></div>
      <div class="res-item"><div class="k">Respuesta de SUNAT</div><div class="v" id="rSunatMsg">-</div></div>
      <div class="res-item"><div class="k">Código de SUNAT</div><div class="v" id="rSunatCode">-</div></div>
    </div>

    <div id="rHashBox" class="hash-box hidden">
      <strong>Resumen Digital (DigestValue / Hash XMLDSig):</strong> <span id="rDigest"></span>
    </div>

    <div class="dl-bar no-print">
      <a id="btnXml" class="btn hidden" href="#" download>Descargar XML firmado</a>
      <a id="btnCdr" class="btn btn-teal hidden" href="#" download>Descargar CDR SUNAT (.zip)</a>
      <button type="button" class="btn btn-sec" onclick="window.print()">Imprimir constancia</button>
    </div>
  </div>
</main>

<!--FOOTER-->

<script>
function statusBadgeHtml(st) {
  if (st === 'ACCEPTED') return '<span class="badge b-ok">Aceptado por SUNAT</span>';
  if (st === 'ACCEPTED_WITH_OBS') return '<span class="badge b-warn">Aceptado con observaciones</span>';
  if (st === 'REJECTED' || st === 'VALIDATION_ERROR') return '<span class="badge b-err">Rechazado</span>';
  return '<span class="badge b-warn">En proceso de envío a SUNAT</span>';
}

function resetForm() {
  document.getElementById('consultForm').reset();
  document.getElementById('errBox').classList.add('hidden');
  document.getElementById('resultCard').classList.add('hidden');
}

async function doConsult(e) {
  e.preventDefault();
  const errBox = document.getElementById('errBox');
  const resCard = document.getElementById('resultCard');
  const btn = document.getElementById('btnSubmit');
  errBox.classList.add('hidden');
  resCard.classList.add('hidden');
  btn.disabled = true;
  btn.textContent = 'Consultando...';

  try {
    const payload = {
      issuer_ruc: document.getElementById('fRuc').value.trim(),
      doc_type: document.getElementById('fType').value,
      serie: document.getElementById('fSerie').value.trim().toUpperCase(),
      correlativo: document.getElementById('fCorr').value.trim(),
      issue_date: document.getElementById('fDate').value,
      total_amount: parseFloat(document.getElementById('fTotal').value),
    };
    const r = await fetch('/api/v1/public/consult', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo consultar el comprobante.');
    }

    document.getElementById('rDocTitle').textContent = `${data.doc_type_label} ${data.number}`;
    document.getElementById('rIssuer').textContent = `RUC ${data.issuer_ruc} — ${data.issuer_name}`;
    document.getElementById('rBadges').innerHTML =
      statusBadgeHtml(data.status) +
      (data.is_beta ? '<span class="badge b-info">Prueba en beta, sin validez tributaria</span>' : '');

    document.getElementById('rDate').textContent = data.issue_date;
    document.getElementById('rTotal').textContent = `${data.currency} ${Number(data.total_amount).toFixed(2)}`;
    document.getElementById('rIgv').textContent = `${data.currency} ${Number(data.igv_amount).toFixed(2)}`;
    document.getElementById('rCustomer').textContent =
      [data.customer_doc_number, data.customer_name].filter(Boolean).join(' — ') || 'Cliente Varios';
    document.getElementById('rSunatMsg').textContent = data.sunat_message || 'Registrado en API SUNAT.';
    document.getElementById('rSunatCode').textContent = data.sunat_code || 'En proceso';

    const hashBox = document.getElementById('rHashBox');
    if (data.digest_value) {
      document.getElementById('rDigest').textContent = data.digest_value;
      hashBox.classList.remove('hidden');
    } else {
      hashBox.classList.add('hidden');
    }

    const btnXml = document.getElementById('btnXml');
    if (data.xml_download_url) {
      btnXml.href = data.xml_download_url;
      btnXml.classList.remove('hidden');
    } else {
      btnXml.classList.add('hidden');
    }

    const btnCdr = document.getElementById('btnCdr');
    if (data.cdr_download_url) {
      btnCdr.href = data.cdr_download_url;
      btnCdr.classList.remove('hidden');
    } else {
      btnCdr.classList.add('hidden');
    }

    resCard.classList.remove('hidden');
    resCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove('hidden');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Consultar comprobante';
  }
}

// Autocompletar si viene con parámetros URL (?ruc=...&tipo=...&serie=...&num=...&fecha=...&total=...)
(function prefillFromQuery() {
  const q = new URLSearchParams(window.location.search);
  if (q.get('ruc')) document.getElementById('fRuc').value = q.get('ruc');
  if (q.get('tipo')) document.getElementById('fType').value = q.get('tipo');
  if (q.get('serie')) document.getElementById('fSerie').value = q.get('serie');
  if (q.get('num')) document.getElementById('fCorr').value = q.get('num');
  if (q.get('fecha')) document.getElementById('fDate').value = q.get('fecha');
  if (q.get('total')) document.getElementById('fTotal').value = q.get('total');
})();
</script>
</body>
</html>
"""


PORTAL_HTML = (
    PORTAL_HTML.replace("<!--FONTS-->", FONTS)
    .replace("/*BASE*/", BASE_CSS)
    .replace("<!--HEADER-->", site_header("consulta"))
    .replace("<!--FOOTER-->", SITE_FOOTER)
)


@router.get("/consulta", response_class=HTMLResponse, include_in_schema=False)
async def public_consultation_portal():
    return HTMLResponse(content=PORTAL_HTML)
