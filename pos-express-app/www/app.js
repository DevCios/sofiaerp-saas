// POS Express — Cliente Ultraligero Unificado (Windows .exe Tauri + Android .apk Capacitor + PWA)
const STORAGE_AUTH = 'sofia_pos_auth_v1';
const STORAGE_DATA = 'sofia_pos_data_v1';
const STORAGE_QUEUE = 'sofia_pos_offline_queue_v1';

let AUTH = JSON.parse(localStorage.getItem(STORAGE_AUTH) || 'null');
let POS = JSON.parse(localStorage.getItem(STORAGE_DATA) || 'null');
let CART = [];
let ACTIVE_CAT = 0;
let DOC_TYPE = '03';
let PAY_JOURNAL_ID = null;
let CUSTOMER = null;
let SYNCING_QUEUE = false;
let CHECKOUT_BUSY = false;
let toastTimer = null;

// Identificador único por venta: el servidor lo usa para no emitir dos comprobantes al reintentar
function newClientUuid() {
  if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
  const b = new Uint8Array(16);
  window.crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

function currencySym() {
  return (POS && POS.company_info && POS.company_info.currency_symbol) || 'S/';
}

// Solo los productos almacenables (Odoo 20: is_storable) controlan stock; servicios nunca están "Sin stock"

function isStockTracked(p) {

  return p.track_stock !== undefined ? !!p.track_stock : p.type === 'product';

}


function escapeHtml(val) {
  return String(val == null ? '' : val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function showToast(msg, tone = 'info') {
  const el = document.getElementById('posToast');
  if (!el) return;
  el.textContent = msg;
  el.className = 'pos-toast' + (tone === 'ok' ? ' toast-ok' : tone === 'warn' ? ' toast-warn' : tone === 'err' ? ' toast-err' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 3200);
}

function focusBarcodeInput() {
  if (window.innerWidth <= 900) return;
  const inp = document.getElementById('searchInput');
  if (inp && !document.querySelector('.modal-bg:not(.hidden)')) {
    inp.focus();
  }
}

function getQueue() {
  return JSON.parse(localStorage.getItem(STORAGE_QUEUE) || '[]');
}
function saveQueue(q) {
  localStorage.setItem(STORAGE_QUEUE, JSON.stringify(q));
  renderQueueBadge();
}

function renderQueueBadge() {
  const q = getQueue();
  const el = document.getElementById('badgeQueue');
  if (!el) return;
  if (q.length > 0) {
    el.textContent = `Pendientes: ${q.length}`;
    el.classList.remove('hidden');
  } else {
    el.classList.add('hidden');
  }
}

function updateOnlineBadge() {
  const b = document.getElementById('badgeOnline');
  if (!b) return;
  if (navigator.onLine) {
    b.className = 'pill pill-ok';
    b.textContent = 'Online';
    syncOfflineQueue(false);
  } else {
    b.className = 'pill pill-warn';
    b.textContent = 'Offline (Cola Local)';
  }
}
window.addEventListener('online', updateOnlineBadge);
window.addEventListener('offline', updateOnlineBadge);

async function postApi(ep, payload) {
  if (!AUTH || !AUTH.serverUrl) throw new Error('No conectado a un servidor SOFIA ERP.');
  const r = await fetch(AUTH.serverUrl.replace(/\/+$/, '') + '/pos_express/api/' + ep, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-POS-Token': AUTH.token || ''
    },
    body: JSON.stringify(payload || {})
  });
  if (r.status === 401) {
    handleSessionExpired();
    const err = new Error('Sesión expirada. Inicia sesión nuevamente.');
    err.isAuthError = true;
    throw err;
  }
  const data = await r.json().catch(() => ({ error: `Error HTTP ${r.status}` }));
  if (!r.ok) {
    const err = new Error(data.error || `Error HTTP ${r.status}`);
    err.isServerError = true;
    throw err;
  }
  return data;
}

async function doAppLogin(e) {
  e.preventDefault();
  const errEl = document.getElementById('loginErr');
  const btn = document.getElementById('btnLogin');
  errEl.classList.add('hidden');
  btn.disabled = true;
  btn.textContent = 'Conectando...';
  try {
    const serverUrl = document.getElementById('fServer').value.trim().replace(/\/+$/, '');
    const login = document.getElementById('fLogin').value.trim();
    const password = document.getElementById('fPass').value;
    const totp = (document.getElementById('fTotp').value || '').trim();

    const r = await fetch(serverUrl + '/pos_express/api/app_login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(totp ? { login, password, totp } : { login, password })
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || !data.success) {
      if (data.totp_required) {
        document.getElementById('fTotpWrap').classList.remove('hidden');
        setTimeout(() => document.getElementById('fTotp').focus(), 50);
      }
      throw new Error(data.error || 'No se pudo conectar al servidor SOFIA ERP.');
    }
    document.getElementById('fPass').value = '';
    document.getElementById('fTotp').value = '';
    document.getElementById('fTotpWrap').classList.add('hidden');

    AUTH = { serverUrl, token: data.token, sessionId: data.session_id, login };
    POS = data.pos_data;
    localStorage.setItem(STORAGE_AUTH, JSON.stringify(AUTH));
    localStorage.setItem(STORAGE_DATA, JSON.stringify(POS));
    bootTerminal();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Conectar y Abrir Caja';
  }
}

function showLoginView() {
  AUTH = null;
  localStorage.removeItem(STORAGE_AUTH);
  try {
    Object.keys(sessionStorage).forEach((k) => {
      if (k.startsWith('sofia_pos_cashier_')) sessionStorage.removeItem(k);
    });
  } catch (_) {}
  document.getElementById('appView').classList.add('hidden');
  document.getElementById('loginView').classList.remove('hidden');
}

function doLogout() {
  if (getQueue().length > 0 && !confirm('Hay ventas offline sin sincronizar. ¿Salir de todas formas?')) return;
  showLoginView();
}

// Token vencido/revocado: volver al login SIN diálogos (puede ocurrir en la sincronización en segundo plano).
// La cola offline se conserva en localStorage y se reenvía al iniciar sesión otra vez.
function handleSessionExpired() {
  if (!AUTH) return;
  const serverUrl = AUTH.serverUrl;
  const login = AUTH.login;
  showLoginView();
  if (serverUrl) document.getElementById('fServer').value = serverUrl;
  if (login) document.getElementById('fLogin').value = login;
  const errEl = document.getElementById('loginErr');
  const pending = getQueue().length;
  errEl.textContent = 'Tu sesión expiró. Inicia sesión nuevamente' + (pending ? ` (${pending} venta(s) offline se enviarán al reconectar).` : '.');
  errEl.classList.remove('hidden');
}

async function refreshFromServer() {
  if (!AUTH || !navigator.onLine) return;
  try {
    const fresh = await postApi('data', { session_id: AUTH.sessionId });
    if (fresh && !fresh.error) {
      POS = fresh;
      localStorage.setItem(STORAGE_DATA, JSON.stringify(POS));
      renderTerminalState();
      showToast('Catálogo y caja sincronizados', 'ok');
    }
  } catch (e) {}
}

function bootTerminal() {
  document.getElementById('loginView').classList.add('hidden');
  document.getElementById('appView').classList.remove('hidden');
  renderTerminalState();
  updateOnlineBadge();
  renderQueueBadge();
  refreshFromServer();
  setTimeout(focusBarcodeInput, 120);
}

function renderTerminalState() {
  if (!POS) return;
  const sym = POS.company_info.currency_symbol || 'S/';
  document.getElementById('hdrTitle').textContent = POS.header_title || 'POS Express';
  document.getElementById('hdrSub').textContent = `${POS.session_name} · ${POS.user_name} · ${POS.company_info.provider.toUpperCase()}${POS.company_info.test_env ? ' (BETA)' : ''}`;
  document.getElementById('badgeSales').textContent = `Ventas: ${sym} ${Number(POS.sales_total || 0).toFixed(2)}`;

  if (POS.company_info.is_nrus) {
    document.getElementById('badgeRegime').classList.remove('hidden');
    document.getElementById('btnDoc01').classList.add('hidden');
    DOC_TYPE = '03';
  } else {
    document.getElementById('badgeRegime').classList.add('hidden');
    document.getElementById('btnDoc01').classList.remove('hidden');
  }
  const hasTicket = (POS.sales_journals || []).some((j) => j.code_type === '00');
  const bTk = document.getElementById('btnDoc00');
  if (bTk) bTk.classList.toggle('hidden', !hasTicket);
  if (!hasTicket && DOC_TYPE === '00') selectDocType('03');

  if (!CUSTOMER) CUSTOMER = POS.default_partner;
  renderCustomer();
  renderCategories();
  renderProducts();
  renderPayMethods();
  renderCart();
  checkOpening();
  renderCashier();
}

function renderCustomer() {
  scheduleCustomerPrices();
  document.getElementById('custName').textContent = CUSTOMER ? `${CUSTOMER.name} (${CUSTOMER.vat || 'S/D'})` : 'Consumidor Final';
}
function resetCustomer() {
  CUSTOMER = POS ? POS.default_partner : null;
  document.getElementById('custDocInput').value = '';
  renderCustomer();
  focusBarcodeInput();
}
function selectDocType(t) {
  if (POS && POS.company_info.is_nrus && t === '01') return;
  DOC_TYPE = t;
  ['03', '01', '00'].forEach((code) => {
    const b = document.getElementById('btnDoc' + code);
    if (!b) return;
    b.classList.toggle('active', t === code);
    b.setAttribute('aria-pressed', String(t === code));
  });
}

function renderCategories() {
  const bar = document.getElementById('catBar');
  let html = `<button type="button" role="tab" aria-selected="${ACTIVE_CAT === 0}" class="cat-btn ${ACTIVE_CAT === 0 ? 'active' : ''}" onclick="setCat(0)">Todos (${POS.catalog.length})</button>`;
  (POS.product_categories || []).forEach(c => {
    html += `<button type="button" role="tab" aria-selected="${ACTIVE_CAT === c.id}" class="cat-btn ${ACTIVE_CAT === c.id ? 'active' : ''}" onclick="setCat(${c.id})">${escapeHtml(c.name)}</button>`;
  });
  bar.innerHTML = html;
}
function setCat(id) {
  ACTIVE_CAT = id;
  renderCategories();
  renderProducts();
  focusBarcodeInput();
}

function renderProducts() {
  if (!POS) return;
  const q = (document.getElementById('searchInput').value || '').trim().toLowerCase();
  const sym = POS.company_info.currency_symbol || 'S/';
  const list = (POS.catalog || []).filter(p => {
    if (ACTIVE_CAT && (!p.categ_id || p.categ_id[0] !== ACTIVE_CAT)) return false;
    if (!q) return true;
    return (p.name || '').toLowerCase().includes(q)
      || (p.default_code || '').toLowerCase().includes(q)
      || (p.barcode || '').toLowerCase().includes(q);
  }).slice(0, 120);

  document.getElementById('prodGrid').innerHTML = list.map(p => {
    const qty = Number(p.qty_available || 0);
    const tracked = isStockTracked(p);
    const stockCls = !tracked ? '' : qty <= 0 ? 'stock-zero' : qty <= 5 ? 'stock-low' : 'stock-ok';
    const stockTxt = qty <= 0 ? 'Sin stock' : `Stock: ${qty}`;
    return `
      <button type="button" class="prod-card ${tracked && qty <= 0 ? 'prod-zero' : ''}" onclick="addToCart(${p.id})">
        ${productImgHtml(p)}<div class="prod-name">${escapeHtml(p.name)}</div>
        <div class="prod-meta">
          <span class="prod-price">${escapeHtml(sym)} ${priceFor(p).toFixed(2)}</span>${p.tax_note ? `<span class="prod-tax">${escapeHtml(p.tax_note)}</span>` : ''}${p.fixed_tax ? `<span class="prod-tax">+ICBPER</span>` : ''}${p.is_weighted ? `<span class="prod-uom">por ${escapeHtml(p.uom_name || 'kg')}</span>` : ''}
          ${tracked ? `<span class="prod-stock ${stockCls}">${stockTxt}</span>` : ''}
        </div>
      </button>
    `;
  }).join('') || '<div style="color:var(--muted);padding:20px">Sin productos encontrados.</div>';
  observeProductImages();
}

document.getElementById('searchInput').addEventListener('input', renderProducts);
document.getElementById('searchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && POS) {
    const q = e.target.value.trim().toLowerCase();
    const exact = handleScannedCode(e.target.value);
    if (exact) {
      e.preventDefault();
      e.target.value = '';
      renderProducts();
    }
  }
});

// Atajos globales de cajero: F2 Buscar, F4 Cobrar, F8 Cliente, Esc Cerrar/Limpiar
document.addEventListener('keydown', (e) => {
  if (document.getElementById('appView').classList.contains('hidden')) return;
  if (e.key === 'Escape') {
    const openModal = topOpenModal();
    if (openModal) {
      e.preventDefault();
      closeModal(openModal.id);
    } else {
      const inp = document.getElementById('searchInput');
      if (inp && inp.value) {
        inp.value = '';
        renderProducts();
      }
      focusBarcodeInput();
    }
    return;
  }
  if (document.querySelector('.modal-bg:not(.hidden)')) return;
  if (e.key === 'F2') {
    e.preventDefault();
    const inp = document.getElementById('searchInput');
    if (inp) { inp.focus(); inp.select(); }
  } else if (e.key === 'F4') {
    e.preventDefault();
    if (!e.repeat) submitCheckout();
  } else if (e.key === 'F8') {
    e.preventDefault(); openCustomerModal();
  }
});

function chQty(idx, delta) {
  if (!CART[idx]) return;
  CART[idx].qty += delta;
  if (CART[idx].qty <= 0) CART.splice(idx, 1);
  renderCart();
}
function removeCartItem(idx) {
  if (!CART[idx]) return;
  const removed = CART.splice(idx, 1)[0];
  renderCart();
  showToast(`Quitado: ${removed.name}`, 'info');
}


function getActivePayMethod() {
  if (!POS || !POS.payment_methods) return null;
  return POS.payment_methods.find(m => m.id === PAY_JOURNAL_ID) || POS.payment_methods[0] || null;
}

function renderPayMethods() {
  if (!POS) return;
  if (POS.payment_methods.length && !PAY_JOURNAL_ID) PAY_JOURNAL_ID = POS.payment_methods[0].id;
  document.getElementById('payMethods').innerHTML = POS.payment_methods.map(m => `
    <button type="button" class="pay-btn pay-${escapeHtml(m.code)} ${PAY_JOURNAL_ID === m.id ? 'active' : ''}" aria-pressed="${PAY_JOURNAL_ID === m.id}" onclick="setPayMethod('${m.id}')">${escapeHtml(m.name)}</button>
  `).join('');
  const activeMethod = getActivePayMethod();
  const refEl = document.getElementById('payRefInput');
  if (refEl) refEl.classList.toggle('hidden', !activeMethod || activeMethod.code === 'cash');
}
function setPayMethod(id) {
  PAY_JOURNAL_ID = id === 'credit' ? id : Number(id);
  renderPayMethods();
  updateChange();
}
// Yape y Plin no admiten vuelto: el monto recibido es siempre el total exacto
const EXACT_PAY_CODES = ['yape', 'plin'];
function isExactPayMethod() {
  const m = getActivePayMethod();
  return !!m && EXACT_PAY_CODES.includes(m.code);
}


async function consultCustomer() {
  const doc = (document.getElementById('custDocInput').value || '').trim();
  if (!doc) return;
  try {
    const res = await postApi('consult_doc', { doc_number: doc });
    if (res.error) { showToast(res.error, 'err'); return; }
    CUSTOMER = res;
    if (doc.length === 11 && !POS.company_info.is_nrus) selectDocType('01');
    renderCustomer();
    showToast(`Cliente: ${res.name}`, 'ok');
  } catch (e) {
    showToast('Sin conexión para consultar SUNAT. Puedes emitir a Consumidor Final.', 'warn');
  }
}

async function submitCheckout() {
  // Evita doble cobro (F4 repetido, doble clic) mientras hay una emisión en curso
  if (CHECKOUT_BUSY) return;
  if (!CART.length) { showToast('Agrega al menos un producto al carrito.', 'warn'); return; }
  const splitErr = splitError();
  if (splitErr) { showToast(splitErr, 'err'); return; }
  const tot = cartTotalAmount();
  const rawPaid = document.getElementById('paidInput').value.trim();
  const activePay = getActivePayMethod();
  if (rawPaid && activePay && activePay.code === 'cash') {
    const entered = parseFloat(rawPaid) || 0;
    if (entered + 0.001 < amountDue()) {
      showToast(`Efectivo insuficiente: faltan ${currencySym()} ${(amountDue() - entered).toFixed(2)}`, 'err');
      document.getElementById('paidInput').focus();
      return;
    }
  }

  CHECKOUT_BUSY = true;
  const btn = document.getElementById('btnPay');
  btn.disabled = true;
  btn.querySelector('span').textContent = 'Procesando...';
  const sj = POS.sales_journals.find(j => j.code_type === DOC_TYPE) || POS.sales_journals[0];
  const due = amountDue();
  const paid = (isExactPayMethod() ? due : (rawPaid ? (parseFloat(rawPaid) || due) : due)) + (SPLIT ? SPLIT.amount : 0);
  const payload = {
    session_id: AUTH.sessionId,
    partner_id: CUSTOMER ? CUSTOMER.id : null,
    lines: JSON.parse(JSON.stringify(CART)),
    amount_paid: paid,
    second_payment_journal_id: SPLIT ? SPLIT.journal_id : null,
    second_payment_amount: SPLIT ? SPLIT.amount : 0,
    cashier_token: activeCashierToken(),
    doc_type_code: DOC_TYPE,
    payment_journal_id: PAY_JOURNAL_ID,
    sales_journal_id: sj ? sj.id : null,
    note: (document.getElementById('payRefInput').value || '').trim(),
    client_uuid: newClientUuid()
  };

  try {
    if (!navigator.onLine) throw new Error('OFFLINE_MODE');
    const res = await postWithPin('checkout', payload);
    if (res.error) { showToast(res.error, 'err'); return; }
    CART = [];
    document.getElementById('paidInput').value = '';
    document.getElementById('payRefInput').value = '';
    clearSplit();
    resetCustomer();
    renderCart();
    showTicket(res.ticket);
    refreshFromServer();
  } catch (err) {
    // Solo encolar offline en errores reales de red (no en errores de validación del servidor)
    const isNetworkErr = !navigator.onLine || err.message === 'OFFLINE_MODE' || (!err.isServerError && err.name === 'TypeError');
    if (!isNetworkErr) {
      showToast(err.message || 'Error del servidor al emitir comprobante.', 'err');
      return;
    }
    const q = getQueue();
    q.push({ id: payload.client_uuid, created_at: new Date().toISOString(), total: tot, doc_type: DOC_TYPE, payload, last_error: null });
    saveQueue(q);

    const offlineTicket = {
      company_name: POS.company_info.name,
      company_vat: POS.company_info.vat,
      company_address: POS.company_info.street,
      currency_symbol: POS.company_info.currency_symbol,
      is_nrus: POS.company_info.is_nrus,
      doc_badge: DOC_TYPE === '01' ? 'FACTURA (PENDIENTE SYNC)' : DOC_TYPE === '00' ? 'TICKET INTERNO (PENDIENTE SYNC)' : 'BOLETA (PENDIENTE SYNC)',
      is_internal: DOC_TYPE === '00',
      name: `OFFLINE-${payload.client_uuid.slice(0, 8).toUpperCase()}`,
      sunat_status: 'COLA OFFLINE LOCAL',
      date: new Date().toLocaleDateString('es-PE'),
      time: new Date().toLocaleTimeString('es-PE'),
      partner: CUSTOMER ? CUSTOMER.name : 'Consumidor Final',
      vat: CUSTOMER ? CUSTOMER.vat : '00000000',
      lines: payload.lines.map(l => ({ name: l.name, qty: l.qty, subtotal: l.qty * l.price })),
      amount_untaxed: POS.company_info.is_nrus ? tot : (tot / 1.18),
      amount_tax: POS.company_info.is_nrus ? 0 : (tot - tot / 1.18),
      amount_total: tot,
      amount_paid: paid,
      change: Math.max(0, paid - tot),
      ticket_footer: 'Venta registrada en modo offline. Se enviará a SUNAT automáticamente al restablecer Internet. Montos de IGV referenciales.',
      cpe_url: 'https://apisunat.pro/consulta',
      qr_image: ''
    };
    CART = [];
    document.getElementById('paidInput').value = '';
    document.getElementById('payRefInput').value = '';
    clearSplit();
    resetCustomer();
    renderCart();
    showTicket(offlineTicket);
    showToast('Guardado en cola offline (se enviará al volver Internet)', 'warn');
  } finally {
    CHECKOUT_BUSY = false;
    btn.disabled = false;
    btn.querySelector('span').textContent = 'Cobrar';
  }
}

function openQueueModal() {
  const q = getQueue();
  const sym = (POS && POS.company_info && POS.company_info.currency_symbol) || 'S/';
  document.getElementById('queueList').innerHTML = q.map((item, i) => `
    <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid #EEF0F4;gap:8px">
      <div>
        <strong>#${i + 1} · ${item.doc_type === '01' ? 'Factura' : 'Boleta'} · ${escapeHtml(sym)} ${Number(item.total || 0).toFixed(2)}</strong>
        <div style="font-size:11.5px;color:var(--muted)">${escapeHtml(item.created_at || '')}</div>
        ${item.last_error ? `<div style="font-size:11.5px;color:var(--err)">Error: ${escapeHtml(item.last_error)}</div>` : ''}
      </div>
      <span class="pill pill-warn">Pendiente</span>
    </div>
  `).join('') || '<div style="color:var(--muted);padding:16px">No hay ventas pendientes en cola local.</div>';
  document.getElementById('queueModal').classList.remove('hidden');
}

async function syncOfflineQueue(manual = false) {
  if (SYNCING_QUEUE || !AUTH || !navigator.onLine) return;
  const q = getQueue();
  if (!q.length) return;
  SYNCING_QUEUE = true;
  const syncBtn = document.getElementById('btnSyncQueueNow');
  if (syncBtn) { syncBtn.disabled = true; syncBtn.textContent = 'Sincronizando...'; }
  try {
    // Ventas antiguas sin identificador: asignar uno estable y persistirlo ANTES de reenviar
    if (q.some(it => !it.payload.client_uuid)) {
      q.forEach(it => { if (!it.payload.client_uuid) it.payload.client_uuid = newClientUuid(); });
      saveQueue(q);
    }
    const synced = new Set();
    const errors = {};
    for (const item of q) {
      try {
        const res = await postApi('checkout', item.payload);
        if (res.error) errors[item.id] = res.error;
        else synced.add(item.id);
      } catch (e) {
        errors[item.id] = e.message || 'Sin conexión';
        if (e.isAuthError) break;
      }
    }
    // Releer la cola: pudo recibir ventas nuevas mientras se sincronizaba (no sobrescribirlas)
    const remaining = getQueue().filter(it => !synced.has(it.id)).map(it => {
      if (errors[it.id]) it.last_error = errors[it.id];
      return it;
    });
    saveQueue(remaining);
    if (synced.size) {
      showToast(`Sincronizadas ${synced.size} venta(s) con SUNAT`, 'ok');
      refreshFromServer();
    } else if (manual) {
      showToast('No se pudieron sincronizar los pendientes; revisa el detalle.', 'warn');
    }
    if (!document.getElementById('queueModal').classList.contains('hidden')) {
      openQueueModal();
    }
  } finally {
    SYNCING_QUEUE = false;
    if (syncBtn) { syncBtn.disabled = false; syncBtn.textContent = 'Sincronizar ahora'; }
  }
}
setInterval(() => syncOfflineQueue(false), 30000);

function showTicket(t) {

  document.getElementById('ticketModalTitle').textContent = 'Comprobante';

  document.getElementById('btnWaShare').classList.remove('hidden');

  if (t.stock_warning) showToast(t.stock_warning, 'warn');
  const sym = t.currency_symbol || 'S/';
  const rows = (t.lines || []).map(l => `
    <tr>
      <td>${Number(l.qty || 0)}</td>
      <td>${escapeHtml(l.name)}</td>
      <td class="num">${escapeHtml(sym)} ${Number(l.subtotal || 0).toFixed(2)}</td>
    </tr>
  `).join('');
  const taxHtml = ticketTaxHtml(t, sym);
  const cpeUrl = t.is_internal ? '' : (t.cpe_url || 'https://apisunat.pro/consulta');
  // QR SUNAT generado por el servidor (data URI); sin servicios externos. Offline: se imprime al sincronizar.
  const qrHtml = t.is_internal ? '' : /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(t.qr_image || '')
    ? `<img class="tk-qr" src="${t.qr_image}" alt="QR SUNAT ${escapeHtml(t.name)}" />`
    : '<div style="font-size:10px;margin:6px 0">QR SUNAT disponible al sincronizar el comprobante.</div>';
  document.getElementById('ticketContent').innerHTML = `
    <div class="center">
      <strong>${escapeHtml(t.company_name)}</strong><br/>
      RUC: ${escapeHtml(t.company_vat)}<br/>
      ${escapeHtml(t.company_address || '')}<br/>
      <hr/>
      <strong>${escapeHtml(t.doc_badge)}</strong><br/>
      <strong>${escapeHtml(t.name)}</strong><br/>
      ${t.is_internal ? `<span style="font-size:11px">${escapeHtml(t.internal_note || 'Documento interno: no válido como comprobante SUNAT.')}</span>` : `<span style="font-size:11px">SUNAT: ${escapeHtml(t.sunat_status)}</span>`}
    </div>
    <hr/>
    <div>Fecha: ${escapeHtml(t.date)} ${escapeHtml(t.time)}</div>
    <div>Cliente: ${escapeHtml(t.partner)} (${escapeHtml(t.vat || 'S/D')})</div>
    <hr/>
    <table class="tk-table">
      <thead><tr><th>Cant</th><th>Descripción</th><th class="num">Total</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <hr/>
    ${taxHtml}
    <div style="font-size:14px;margin-top:4px"><strong>TOTAL: ${escapeHtml(sym)} ${Number(t.amount_total).toFixed(2)}</strong></div>
    <div>Pagado: ${escapeHtml(sym)} ${Number(t.amount_paid).toFixed(2)} | Vuelto: ${escapeHtml(sym)} ${Number(t.change).toFixed(2)}</div>
    ${t.payment_summary ? `<div>Pago: ${escapeHtml(t.payment_summary)}</div>` : ''}
    <hr/>
    <div class="center" style="font-size:10.5px">
      ${qrHtml}
      ${escapeHtml(t.ticket_footer || '')}<br/>
      Consulta: ${escapeHtml(cpeUrl)}
    </div>
  `;
  const waText = encodeURIComponent(`Hola ${t.partner}, aquí tienes tu ${t.doc_badge} ${t.name} por ${sym} ${Number(t.amount_total).toFixed(2)} de ${t.company_name}: ${cpeUrl}`);
  document.getElementById('btnWaShare').href = `https://wa.me/${(t.partner_phone || '').replace(/\D/g, '')}?text=${waText}`;
  document.getElementById('ticketModal').classList.remove('hidden');
}

function openCashModal() { document.getElementById('cashModal').classList.remove('hidden'); }
async function saveCashMove() {
  try {
    const res = await postApi('cash_move', {
      session_id: AUTH.sessionId,
      move_type: document.getElementById('cmType').value,
      amount: parseFloat(document.getElementById('cmAmt').value || '0'),
      note: document.getElementById('cmNote').value
    });
    if (res.error) { showToast(res.error, 'err'); return; }
    closeModal('cashModal');
    showToast('Movimiento de caja registrado', 'ok');
    refreshFromServer();
  } catch (e) {
    showToast(e.message || 'Error al registrar movimiento', 'err');
  }
}

async function reprint(id) {
  const res = await postApi('ticket_detail', { move_id: id });
  if (res.ticket) { closeModal('historyModal'); showTicket(res.ticket); }
}

function openCloseModal() {
  const sym = POS.company_info.currency_symbol || 'S/';
  document.getElementById('closeSummary').innerHTML = `
    <div><strong>Turno:</strong> ${escapeHtml(POS.session_name)}</div>
    <div><strong>Fondo Inicial:</strong> ${escapeHtml(sym)} ${Number(POS.opening_balance || 0).toFixed(2)}</div>
    <div><strong>Ventas Efectivo:</strong> ${escapeHtml(sym)} ${Number(POS.cash_total || 0).toFixed(2)}</div>
    <div><strong>Movimientos Caja (In/Out):</strong> ${escapeHtml(sym)} ${Number(POS.net_cash_moves || 0).toFixed(2)}</div>
    <div><strong>Ventas Bancos / Yape / Plin:</strong> ${escapeHtml(sym)} ${Number(POS.bank_total || 0).toFixed(2)}</div>
    <div style="margin-top:6px;font-size:15px"><strong>Efectivo Esperado: ${escapeHtml(sym)} ${Number(POS.cash_expected || 0).toFixed(2)}</strong></div>
  `;
  document.getElementById('clCounted').value = Number(POS.cash_expected || 0).toFixed(2);
  document.getElementById('closeModal').classList.remove('hidden');
}

function toggleMobileView(showCart) { document.getElementById('workspace').classList.toggle('show-cart', showCart); }

// La app lanza excepciones en errores HTTP; el modal de clientes trabaja con {error}
async function custApi(ep, payload) {
  try { return await postApi(ep, payload); } catch (e) { return { error: e.message || 'Sin conexión con el servidor.' }; }
}

// ---------------------------------------------------------------------------
// Clientes: buscar existentes o crear (modal estilo Odoo POS, navegador y celular)
// ---------------------------------------------------------------------------
let CUST_TIMER = null;
let CUST_SEQ = 0;
let CUST_FORM_ID = null;
let CUST_RESULTS = [];

function openCustomerModal(tab) {
  document.getElementById('customerModal').classList.remove('hidden');
  custShowTab(tab || 'search');
}

function custShowTab(tab) {
  const isNew = tab === 'new';
  document.getElementById('custPaneSearch').classList.toggle('hidden', isNew);
  document.getElementById('custPaneNew').classList.toggle('hidden', !isNew);
  ['custTabSearch', 'custTabNew'].forEach((id) => {
    const active = (id === 'custTabNew') === isNew;
    const el = document.getElementById(id);
    el.classList.toggle('active', active);
    el.setAttribute('aria-selected', String(active));
  });
  document.getElementById('cfSaveBtn').classList.toggle('hidden', !isNew);
  if (isNew) {
    const first = document.getElementById('cfDocType').value === '0' ? 'cfName' : 'cfDocNumber';
    setTimeout(() => document.getElementById(first).focus(), 60);
  } else {
    const inp = document.getElementById('custSearchInput');
    custSearch(inp.value.trim());
    setTimeout(() => { inp.focus(); inp.select(); }, 60);
  }
}

function custSetMsg(msg, tone) {
  const el = document.getElementById('cfMsg');
  el.textContent = msg || '';
  el.className = 'cust-msg' + (tone ? ' cust-msg-' + tone : '');
}

function custSyncDocType() {
  const t = document.getElementById('cfDocType').value;
  const num = document.getElementById('cfDocNumber');
  document.getElementById('cfDocWrap').classList.toggle('hidden', t === '0');
  num.maxLength = t === '6' ? 11 : 8;
  num.placeholder = t === '6' ? 'RUC de 11 dígitos' : 'DNI de 8 dígitos';
}

// Abre el formulario "Nuevo cliente"; si se buscó un número o un nombre, lo usa como punto de partida
function custNew(prefill) {
  document.getElementById('customerModal').classList.remove('hidden');
  const p = (prefill || '').trim();
  const digits = /^\d+$/.test(p);
  CUST_FORM_ID = null;
  document.getElementById('cfDocType').value = digits && p.length === 11 ? '6' : (digits || !p ? '1' : '0');
  document.getElementById('cfDocNumber').value = digits ? p : '';
  document.getElementById('cfName').value = digits ? '' : p;
  ['cfPhone', 'cfEmail', 'cfStreet'].forEach((id) => { document.getElementById(id).value = ''; });
  custSetMsg('');
  custSyncDocType();
  custShowTab('new');
}

async function custSearch(q) {
  const seq = ++CUST_SEQ;
  const box = document.getElementById('custResults');
  box.innerHTML = '<div class="cust-empty">Buscando…</div>';
  const res = await custApi('customers', { query: q });
  if (seq !== CUST_SEQ) return; // llegó una búsqueda más reciente
  if (res.error) { box.innerHTML = `<div class="cust-empty">${escapeHtml(res.error)}</div>`; return; }
  CUST_RESULTS = res.customers || [];
  let html = CUST_RESULTS.map((c, i) => `
    <button type="button" class="cust-item" role="option" onclick="custSelectIdx(${i})">
      <span class="cust-item-name">${escapeHtml(c.name)}</span>
      <span class="cust-item-meta">${c.vat ? (c.doc_type === '6' ? 'RUC ' : 'DNI ') + escapeHtml(c.vat) : 'Sin documento'}${c.phone ? ' · ' + escapeHtml(c.phone) : ''}</span>
    </button>`).join('');
  if (!CUST_RESULTS.length) {
    html = `<div class="cust-empty">${q ? 'No se encontraron clientes.' : 'Aún no hay clientes recientes. Escribe un nombre, DNI o RUC.'}</div>`;
  }
  if (/^(\d{8}|\d{11})$/.test(q) && !CUST_RESULTS.some((c) => c.vat === q)) {
    html += `<button type="button" class="btn btn-teal cust-wide" data-q="${q}" onclick="custQuickLookup(this.dataset.q)">Consultar ${q.length === 11 ? 'SUNAT' : 'RENIEC'} y usar ${q}</button>`;
  }
  if (q) {
    html += `<button type="button" class="btn btn-sec cust-wide" data-q="${escapeHtml(q)}" onclick="custNew(this.dataset.q)">+ Crear cliente "${escapeHtml(q)}"</button>`;
  }
  box.innerHTML = html;
}

function custSelectIdx(i) {
  if (CUST_RESULTS[i]) custApply(CUST_RESULTS[i]);
}

function custApply(c) {
  CUSTOMER = { id: c.id, name: c.name, vat: c.vat || '', phone: c.phone || '' };
  if ((c.vat || '').length === 11 && POS && !POS.company_info.is_nrus) selectDocType('01');
  renderCustomer();
  closeModal('customerModal');
  showToast(`Cliente: ${c.name}`, 'ok');
}

async function custQuickLookup(num) {
  document.getElementById('custResults').innerHTML = '<div class="cust-empty">Consultando…</div>';
  const res = await custApi('consult_doc', { doc_number: num });
  if (res.error) { showToast(res.error, 'err'); custSearch(num); return; }
  custApply(res);
}

async function custLookup() {
  const t = document.getElementById('cfDocType').value;
  const num = document.getElementById('cfDocNumber').value.replace(/\D/g, '');
  if (num.length !== (t === '6' ? 11 : 8)) {
    custSetMsg(`Ingresa un ${t === '6' ? 'RUC de 11' : 'DNI de 8'} dígitos.`, 'err');
    return;
  }
  const btn = document.getElementById('cfLookupBtn');
  btn.disabled = true;
  custSetMsg(`Consultando ${t === '6' ? 'SUNAT' : 'RENIEC'}…`);
  const res = await custApi('consult_doc', { doc_number: num });
  btn.disabled = false;
  if (res.error) { custSetMsg(res.error, 'err'); return; }
  CUST_FORM_ID = res.id;
  if (res.name && !/^Cliente \d+$/.test(res.name)) document.getElementById('cfName').value = res.name;
  if (res.phone) document.getElementById('cfPhone').value = res.phone;
  if (res.email) document.getElementById('cfEmail').value = res.email;
  if (res.street) document.getElementById('cfStreet').value = res.street;
  custSetMsg(res.exists ? 'Este cliente ya existe: puedes completar sus datos.' : 'Datos obtenidos. Completa lo que falte y guarda.', 'ok');
}

async function custSave() {
  const t = document.getElementById('cfDocType').value;
  const num = t === '0' ? '' : document.getElementById('cfDocNumber').value.replace(/\D/g, '');
  const name = document.getElementById('cfName').value.trim();
  if (t !== '0' && num.length !== (t === '6' ? 11 : 8)) {
    custSetMsg(`Ingresa un ${t === '6' ? 'RUC de 11' : 'DNI de 8'} dígitos o elige "Sin documento".`, 'err');
    return;
  }
  if (!name && !CUST_FORM_ID) {
    custSetMsg('Ingresa el nombre o razón social.', 'err');
    document.getElementById('cfName').focus();
    return;
  }
  const btn = document.getElementById('cfSaveBtn');
  btn.disabled = true;
  const res = await custApi('save_customer', {
    id: CUST_FORM_ID,
    doc_number: num,
    name,
    phone: document.getElementById('cfPhone').value.trim(),
    email: document.getElementById('cfEmail').value.trim(),
    street: document.getElementById('cfStreet').value.trim(),
  });
  btn.disabled = false;
  if (res.error) { custSetMsg(res.error, 'err'); return; }
  custApply(res);
}

document.getElementById('custSearchInput').addEventListener('input', (e) => {
  clearTimeout(CUST_TIMER);
  const q = e.target.value.trim();
  CUST_TIMER = setTimeout(() => custSearch(q), 250);
});
document.getElementById('custSearchInput').addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  clearTimeout(CUST_TIMER);
  if (CUST_RESULTS.length === 1) custSelectIdx(0);
  else custSearch(e.target.value.trim());
});
document.getElementById('cfDocType').addEventListener('change', () => { CUST_FORM_ID = null; custSyncDocType(); });
document.getElementById('cfDocNumber').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); custLookup(); }
});

// ---------------------------------------------------------------------------
// Autocompletado del campo rápido de cliente: nombre, DNI o RUC
// ---------------------------------------------------------------------------
let AC_TIMER = null;
let AC_SEQ = 0;
let AC_ITEMS = [];
let AC_INDEX = -1;

function custAcInput() { return document.getElementById('custDocInput'); }
function custAcList() { return document.getElementById('custAcList'); }

function custAcClose() {
  clearTimeout(AC_TIMER);
  AC_SEQ++; // descarta respuestas en vuelo
  AC_ITEMS = [];
  AC_INDEX = -1;
  custAcList().classList.add('hidden');
  custAcList().innerHTML = '';
  custAcInput().setAttribute('aria-expanded', 'false');
  custAcInput().removeAttribute('aria-activedescendant');
}

function custAcHighlight(i) {
  const nodes = custAcList().querySelectorAll('.cust-ac-item');
  if (!nodes.length) return;
  AC_INDEX = (i + nodes.length) % nodes.length;
  nodes.forEach((n, k) => {
    n.classList.toggle('active', k === AC_INDEX);
    n.setAttribute('aria-selected', String(k === AC_INDEX));
  });
  custAcInput().setAttribute('aria-activedescendant', nodes[AC_INDEX].id);
  nodes[AC_INDEX].scrollIntoView({ block: 'nearest' });
}

async function custAcSearch(q) {
  const seq = ++AC_SEQ;
  const res = await custApi('customers', { query: q });
  if (seq !== AC_SEQ || custAcInput().value.trim() !== q) return; // el texto cambió mientras buscaba
  const found = (res && !res.error && res.customers) || [];
  AC_ITEMS = found.slice(0, 8).map((c) => ({ kind: 'cust', c }));
  if (/^(\d{8}|\d{11})$/.test(q) && !found.some((c) => c.vat === q)) {
    AC_ITEMS.push({ kind: 'lookup', q, label: `Consultar ${q.length === 11 ? 'SUNAT' : 'RENIEC'}: ${q}` });
  }
  AC_ITEMS.push({ kind: 'new', q, label: `+ Crear cliente "${q}"` });
  let html = found.length ? '' : `<div class="cust-ac-empty">${res && res.error ? escapeHtml(res.error) : 'Sin coincidencias.'}</div>`;
  html += AC_ITEMS.map((it, i) => (it.kind === 'cust'
    ? `<button type="button" id="custAc${i}" class="cust-ac-item" role="option" aria-selected="false" data-i="${i}">
         <span class="cust-ac-name">${escapeHtml(it.c.name)}</span>
         <span class="cust-ac-meta">${it.c.vat ? (it.c.doc_type === '6' ? 'RUC ' : 'DNI ') + escapeHtml(it.c.vat) : 'Sin documento'}${it.c.phone ? ' · ' + escapeHtml(it.c.phone) : ''}</span>
       </button>`
    : `<button type="button" id="custAc${i}" class="cust-ac-item cust-ac-action" role="option" aria-selected="false" data-i="${i}">${escapeHtml(it.label)}</button>`
  )).join('');
  const list = custAcList();
  list.innerHTML = html;
  list.classList.remove('hidden');
  custAcInput().setAttribute('aria-expanded', 'true');
  AC_INDEX = -1;
  if (found.length) custAcHighlight(0);
}

function custAcPick(i) {
  const it = AC_ITEMS[i];
  if (!it) return;
  const inp = custAcInput();
  custAcClose();
  if (it.kind === 'cust') {
    inp.value = '';
    custApply(it.c);
  } else if (it.kind === 'lookup') {
    inp.value = it.q;
    consultCustomer();
  } else {
    inp.value = '';
    custNew(it.q);
  }
}

// Botón "Buscar" / Enter sin selección: número completo -> SUNAT/RENIEC; texto -> ventana Clientes
function custQuickSearch() {
  const q = custAcInput().value.trim();
  custAcClose();
  if (/^(\d{8}|\d{11})$/.test(q)) {
    consultCustomer();
  } else {
    document.getElementById('custSearchInput').value = q;
    openCustomerModal('search');
  }
}

custAcInput().addEventListener('input', (e) => {
  const q = e.target.value.trim();
  clearTimeout(AC_TIMER);
  if (q.length < 2) { custAcClose(); return; }
  AC_TIMER = setTimeout(() => custAcSearch(q), 220);
});
custAcInput().addEventListener('keydown', (e) => {
  const open = !custAcList().classList.contains('hidden');
  if (e.key === 'ArrowDown' && open) { e.preventDefault(); custAcHighlight(AC_INDEX + 1); }
  else if (e.key === 'ArrowUp' && open) { e.preventDefault(); custAcHighlight(AC_INDEX - 1); }
  else if (e.key === 'Enter') {
    e.preventDefault();
    if (open && AC_INDEX >= 0) custAcPick(AC_INDEX);
    else custQuickSearch();
  } else if (e.key === 'Escape' && open) {
    e.preventDefault();
    e.stopPropagation();
    custAcClose();
  }
});
// mousedown (no click) para elegir antes de que el blur cierre la lista; funciona igual con el dedo
custAcList().addEventListener('mousedown', (e) => {
  const btn = e.target.closest('.cust-ac-item');
  if (!btn) return;
  e.preventDefault();
  custAcPick(Number(btn.dataset.i));
});
custAcInput().addEventListener('blur', () => setTimeout(custAcClose, 150));

// Integración de la Fase 1 con la app (.exe/.apk)
function posSessionId() { return AUTH && AUTH.sessionId; }
function afterSessionClosed() { doLogout(); }

// ===========================================================================
// Fase 1: líneas editables, descuentos, pago mixto, apertura de turno,
// reportes X/Z y estado/reenvío SUNAT (común a la app y al terminal web)
// ===========================================================================
let SPLIT = null;          // pago dividido: { journal_id, amount } (amount = parte del 2º medio)
let LINE_EDIT_IDX = -1;
let ON_TICKET_CLOSE = null;

function posSym() { return (POS && POS.company_info && POS.company_info.currency_symbol) || 'S/'; }
function money(v) { return `${escapeHtml(posSym())} ${Number(v || 0).toFixed(2)}`; }
function fmtQty(q) { return Number.isInteger(q) ? String(q) : String(Number(q.toFixed(3))); }
function lineTotal(i) { return i.qty * i.price * (1 - (i.discount || 0) / 100) + i.qty * (i.fixed_tax || 0); }
function cartTotalAmount() { return CART.reduce((s, i) => s + lineTotal(i), 0); }
function maxDiscount() { return Number(POS && POS.max_discount_pct != null ? POS.max_discount_pct : 100); }
// Monto que cubre el medio de pago principal (el total menos la parte del segundo medio)
function amountDue() {
  const tot = cartTotalAmount();
  return SPLIT ? Math.max(0, Math.round((tot - SPLIT.amount) * 100) / 100) : tot;
}

function closeModal(id) {
  if (id === 'pinModal') { pinResolve(null); return; }
  if (id === 'scanModal') stopScanner();
  document.getElementById(id).classList.add('hidden');
  if (id === 'ticketModal' && ON_TICKET_CLOSE) {
    const fn = ON_TICKET_CLOSE;
    ON_TICKET_CLOSE = null;
    fn();
    return;
  }
  focusBarcodeInput();
}

// ---------------- Carrito ----------------
function renderCart() {
  if (!POS) return;
  if (typeof PENDING_UUID !== 'undefined') PENDING_UUID = null; // el carrito cambió: nueva venta (terminal web)
  document.getElementById('cartLines').innerHTML = CART.map((item, idx) => {
    const disc = item.discount ? `<span class="line-disc">-${fmtQty(Number(item.discount))}%</span>` : '';
    const edited = item.list_price !== undefined && Math.abs(item.price - item.list_price) > 0.0001
      ? '<span class="line-edited">precio editado</span>' : '';
    return `
      <div class="cart-item">
        <button type="button" class="line-main" onclick="openLineModal(${idx})" aria-label="Editar ${escapeHtml(item.name)}">
          <span class="line-name">${escapeHtml(item.name)}</span>
          <span class="line-sub">${fmtQty(item.qty)}${item.is_weighted ? ' ' + escapeHtml(item.uom_name || 'kg') : ''} × ${money(item.price)} ${disc} ${edited}${item.fixed_tax ? '<span class="line-tax">+ICBPER</span>' : ''}${item.tax_note ? `<span class="line-tax">${escapeHtml(item.tax_note)}</span>` : ''}</span>
        </button>
        <div class="qty-ctrl">
          <button type="button" class="qty-btn" aria-label="Disminuir cantidad" onclick="chQty(${idx}, -1)">−</button>
          <span style="min-width:24px;text-align:center;font-weight:800;font-size:14px">${fmtQty(item.qty)}</span>
          <button type="button" class="qty-btn" aria-label="Aumentar cantidad" onclick="chQty(${idx}, 1)">+</button>
          <button type="button" class="del-btn" aria-label="Quitar ${escapeHtml(item.name)}" onclick="removeCartItem(${idx})">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>
          </button>
        </div>
        <div class="line-total">${money(lineTotal(item))}</div>
      </div>`;
  }).join('') || '<div style="text-align:center;color:var(--muted);padding:36px 10px;font-size:13.5px">Agrega productos desde el catálogo o escanea [F2]</div>';

  const tot = cartTotalAmount();
  document.getElementById('cartTotal').textContent = `${posSym()} ${tot.toFixed(2)}`;
  document.getElementById('mobCartBtn').textContent = `Carrito (${fmtQty(CART.reduce((s, i) => s + i.qty, 0))}) · ${posSym()} ${tot.toFixed(2)}`;
  const gd = document.getElementById('btnGlobalDisc');
  if (gd) gd.classList.toggle('hidden', !POS.enable_discount || !CART.length);
  updateChange();
}

// ---------------- Editor de línea ----------------
function openLineModal(idx) {
  const item = CART[idx];
  if (!item) return;
  LINE_EDIT_IDX = idx;
  document.getElementById('lmName').textContent = item.name;
  document.getElementById('lmQty').value = item.qty;
  const price = document.getElementById('lmPrice');
  price.value = Number(item.price).toFixed(2);
  price.disabled = false;
  price.title = POS.allow_price_edit ? '' : 'Cambiar el precio requerirá el PIN de un supervisor al cobrar';
  document.getElementById('lmDiscWrap').classList.toggle('hidden', !POS.enable_discount);
  document.getElementById('lmDisc').value = item.discount || 0;
  document.getElementById('lmDiscLabel').textContent = `Descuento % (máx. ${fmtQty(maxDiscount())}% sin PIN)`;
  document.getElementById('lmMsg').textContent = '';
  lineModalPreview();
  document.getElementById('lineModal').classList.remove('hidden');
  setTimeout(() => { const q = document.getElementById('lmQty'); q.focus(); q.select(); }, 60);
}

function lineModalRead() {
  return {
    qty: parseFloat(document.getElementById('lmQty').value),
    price: parseFloat(document.getElementById('lmPrice').value),
    disc: POS.enable_discount ? (parseFloat(document.getElementById('lmDisc').value) || 0) : 0,
  };
}

function lineModalPreview() {
  const { qty, price, disc } = lineModalRead();
  const el = document.getElementById('lmTotal');
  el.textContent = qty > 0 && price >= 0 ? `Total de la línea: ${posSym()} ${(qty * price * (1 - disc / 100) + qty * ((CART[LINE_EDIT_IDX] || {}).fixed_tax || 0)).toFixed(2)}` : '';
}

function lineApply() {
  const item = CART[LINE_EDIT_IDX];
  if (!item) { closeModal('lineModal'); return; }
  const { qty, price, disc } = lineModalRead();
  const msg = document.getElementById('lmMsg');
  msg.className = 'cust-msg cust-msg-err';
  if (!(qty > 0)) { msg.textContent = 'La cantidad debe ser mayor a cero.'; return; }
  if (!(price >= 0)) { msg.textContent = 'Ingresa un precio válido.'; return; }
  if (disc < 0 || disc > 100) { msg.textContent = 'El descuento debe estar entre 0% y 100%.'; return; }
  item.qty = Math.round(qty * 1000) / 1000;
  const priceChanged = Math.abs(price - item.price) > 0.0001;
  item.price = Math.round(price * 100) / 100;
  if (priceChanged) item.manual_price = true;
  if (disc > maxDiscount() || (priceChanged && !POS.allow_price_edit)) showToast('Requerirá el PIN de un supervisor al cobrar.', 'warn');
  item.discount = Math.round(disc * 100) / 100;
  renderCart();
  closeModal('lineModal');
}

function lineRemove() {
  if (CART[LINE_EDIT_IDX]) CART.splice(LINE_EDIT_IDX, 1);
  renderCart();
  closeModal('lineModal');
}

// ---------------- Descuento global ----------------
function openDiscountModal() {
  if (!POS.enable_discount || !CART.length) return;
  const inp = document.getElementById('gdPct');
  const same = CART.every((i) => (i.discount || 0) === (CART[0].discount || 0));
  inp.value = same ? (CART[0].discount || 0) : '';
  document.getElementById('gdLabel').textContent = `Descuento % (máx. ${fmtQty(maxDiscount())}% sin PIN)`;
  document.getElementById('gdMsg').textContent = '';
  globalDiscountPreview();
  document.getElementById('discModal').classList.remove('hidden');
  setTimeout(() => { inp.focus(); inp.select(); }, 60);
}

function setGlobalDiscount(v) {
  document.getElementById('gdPct').value = v;
  globalDiscountPreview();
}

function globalDiscountPreview() {
  const p = parseFloat(document.getElementById('gdPct').value) || 0;
  const total = CART.reduce((s, i) => s + i.qty * i.price * (1 - p / 100) + i.qty * (i.fixed_tax || 0), 0);
  document.getElementById('gdPreview').textContent = `Nuevo total: ${posSym()} ${total.toFixed(2)}`;
}

function applyGlobalDiscount(value) {
  const p = value !== undefined ? value : (parseFloat(document.getElementById('gdPct').value) || 0);
  const msg = document.getElementById('gdMsg');
  if (p < 0 || p > 100) {
    msg.className = 'cust-msg cust-msg-err';
    msg.textContent = 'El descuento debe estar entre 0% y 100%.';
    return;
  }
  if (p > maxDiscount()) showToast('Requerirá el PIN de un supervisor al cobrar.', 'warn');
  CART.forEach((i) => { i.discount = Math.round(p * 100) / 100; });
  renderCart();
  closeModal('discModal');
  showToast(p ? `Descuento de ${fmtQty(p)}% aplicado a todo el carrito` : 'Descuentos quitados', 'ok');
}

// ---------------- Pago dividido (mixto) ----------------
function splitOptions() {
  const primary = getActivePayMethod();
  return (POS.payment_methods || []).filter((m) => m.code !== 'credit' && (!primary || m.id !== primary.id));
}

function renderSplit() {
  const row = document.getElementById('splitRow');
  const btn = document.getElementById('btnSplit');
  if (!row || !btn) return;
  const others = POS ? splitOptions() : [];
  btn.classList.toggle('hidden', !!SPLIT || others.length < 1 || !CART.length || isCreditMethod());
  row.classList.toggle('hidden', !SPLIT);
  if (!SPLIT) return;
  if (!others.some((m) => m.id === SPLIT.journal_id)) SPLIT.journal_id = others.length ? others[0].id : null;
  const sel = document.getElementById('splitMethod');
  const html = others.map((m) => `<option value="${m.id}" ${m.id === SPLIT.journal_id ? 'selected' : ''}>${escapeHtml(m.name)}</option>`).join('');
  if (sel.innerHTML !== html) sel.innerHTML = html;
}

function toggleSplit() {
  const others = splitOptions();
  if (!others.length) return;
  SPLIT = { journal_id: others[0].id, amount: 0 };
  document.getElementById('splitAmount').value = '';
  updateChange();
  setTimeout(() => document.getElementById('splitAmount').focus(), 50);
}

function onSplitChange() {
  if (!SPLIT) return;
  SPLIT.journal_id = Number(document.getElementById('splitMethod').value) || SPLIT.journal_id;
  SPLIT.amount = Math.max(0, Math.round((parseFloat(document.getElementById('splitAmount').value) || 0) * 100) / 100);
  updateChange();
}

function clearSplit() {
  SPLIT = null;
  const a = document.getElementById('splitAmount');
  if (a) a.value = '';
  updateChange();
}

function splitError() {
  if (!SPLIT) return '';
  const tot = cartTotalAmount();
  if (!(SPLIT.amount > 0)) return 'Ingresa el monto del segundo medio de pago o quita la división.';
  if (SPLIT.amount + 0.001 >= tot) return 'El monto del segundo medio debe ser menor que el total.';
  const p = getActivePayMethod();
  if (!SPLIT.journal_id || (p && p.id === SPLIT.journal_id)) return 'Elige dos medios de pago distintos.';
  return '';
}

// ---------------- Monto recibido / vuelto ----------------
function syncExactPayment() {
  const exact = isExactPayMethod();
  const inp = document.getElementById('paidInput');
  const quick = document.querySelector('.quick-amts');
  inp.readOnly = exact;
  inp.setAttribute('aria-readonly', String(exact));
  if (quick) quick.classList.toggle('hidden', exact);
  if (exact) {
    const due = amountDue();
    inp.value = due > 0 ? due.toFixed(2) : '';
    inp.dataset.autoExact = '1';
  } else if (inp.dataset.autoExact) {
    inp.value = '';
    delete inp.dataset.autoExact;
  }
  return exact;
}

function setQuickPaid(v) {
  if (isExactPayMethod()) return;
  const due = amountDue();
  document.getElementById('paidInput').value = (v === 'exact' ? due : v).toFixed(2);
  updateChange();
}

function updateChange() {
  if (!POS) return;
  renderSplit();
  const exact = syncExactPayment();
  if (syncCreditUi()) {
    const clbl = document.getElementById('changeLbl');
    clbl.classList.remove('change-short');
    const cm = getActivePayMethod();
    clbl.textContent = `Venta al crédito${cm.term ? ' · ' + cm.term : ''}`;
    return;
  }
  const sym = posSym();
  const due = amountDue();
  const lbl = document.getElementById('changeLbl');
  lbl.classList.remove('change-short');
  if (exact) {
    lbl.textContent = SPLIT ? `Monto exacto: ${sym} ${due.toFixed(2)}` : `Monto exacto · Vuelto: ${sym} 0.00`;
    return;
  }
  const raw = document.getElementById('paidInput').value.trim();
  if (!raw) {
    lbl.textContent = SPLIT ? `A cobrar: ${sym} ${due.toFixed(2)}` : `Vuelto: ${sym} 0.00`;
    return;
  }
  const paid = parseFloat(raw) || 0;
  if (paid + 0.001 < due) {
    lbl.classList.add('change-short');
    lbl.textContent = `Falta: ${sym} ${(due - paid).toFixed(2)}`;
  } else {
    lbl.textContent = `Vuelto: ${sym} ${(paid - due).toFixed(2)}`;
  }
}

// ---------------- Apertura de turno ----------------
function checkOpening() {
  const modal = document.getElementById('openingModal');
  if (!POS || POS.opening_confirmed !== false || !modal.classList.contains('hidden')) return;
  document.getElementById('opSession').textContent = `Turno ${POS.session_name} · ${POS.user_name}. Cuenta el efectivo con el que inicias la caja.`;
  document.getElementById('opAmount').value = '';
  document.getElementById('opMsg').textContent = '';
  modal.classList.remove('hidden');
  setTimeout(() => document.getElementById('opAmount').focus(), 80);
}

async function confirmOpening() {
  const raw = document.getElementById('opAmount').value.trim();
  const amount = raw ? parseFloat(raw) : 0;
  const msg = document.getElementById('opMsg');
  if (!(amount >= 0)) {
    msg.className = 'cust-msg cust-msg-err';
    msg.textContent = 'Ingresa un monto válido (0 si no hay fondo inicial).';
    return;
  }
  const btn = document.getElementById('opBtn');
  btn.disabled = true;
  const res = await custApi('open_session', { session_id: posSessionId(), opening_balance: amount });
  btn.disabled = false;
  if (res.error) { msg.className = 'cust-msg cust-msg-err'; msg.textContent = res.error; return; }
  POS.opening_confirmed = true;
  POS.opening_balance = res.opening_balance;
  if (res.cash_expected !== undefined) POS.cash_expected = res.cash_expected;
  closeModal('openingModal');
  showToast(`Turno abierto con fondo inicial de ${posSym()} ${Number(res.opening_balance).toFixed(2)}`, 'ok');
}

// ---------------- Reportes X / Z ----------------
function reportHtml(r) {
  const row = (label, value) => `<div class="rep-row"><span>${escapeHtml(label)}</span><span>${value}</span></div>`;
  const m = (v) => `${escapeHtml(r.currency_symbol || 'S/')} ${Number(v || 0).toFixed(2)}`;
  const docs = (r.by_doc_type || []).map((d) => row(`${d.label} (${d.count})`, m(d.total))).join('') || row('Sin ventas', m(0));
  const methods = (r.by_method || []).map((p) => row(p.label, m(p.net)) + (p.out ? row('  devoluciones', `-${m(p.out)}`) : '')).join('') || row('Sin cobros', m(0));
  const closed = r.kind === 'Z';
  return `
    <div class="center">
      <strong>${escapeHtml(r.company_name)}</strong><br/>
      RUC: ${escapeHtml(r.company_vat)}<br/>
      <hr/>
      <strong>${escapeHtml(r.title)}</strong><br/>
      ${escapeHtml(r.config_name)} · ${escapeHtml(r.session_name)}
    </div>
    <hr/>
    ${row('Cajero', escapeHtml(r.cashier))}
    ${row('Apertura', escapeHtml(r.start_at))}
    ${closed ? row('Cierre', escapeHtml(r.stop_at)) : ''}
    ${row('Impreso', escapeHtml(r.printed_at))}
    <hr/>
    <div class="rep-title">VENTAS</div>
    ${docs}
    ${row(`Notas de crédito (${r.refunds_count})`, `-${m(r.refunds_total)}`)}
    ${r.discount_total ? row('Descuentos otorgados', m(r.discount_total)) : ''}
    ${row('IGV', m(r.tax_total))}
    <div class="rep-row"><strong>VENTA NETA</strong><strong>${m(r.net_total)}</strong></div>
    <hr/>
    <div class="rep-title">MEDIOS DE PAGO</div>
    ${methods}
    <hr/>
    <div class="rep-title">CAJA (EFECTIVO)</div>
    ${row('Fondo inicial', m(r.opening_balance))}
    ${row('Entradas de caja', m(r.cash_in_total))}
    ${row('Salidas de caja', `-${m(r.cash_out_total)}`)}
    <div class="rep-row"><strong>Efectivo esperado</strong><strong>${m(r.cash_expected)}</strong></div>
    ${closed ? row('Efectivo contado', m(r.counted_cash)) : ''}
    ${closed ? `<div class="rep-row"><strong>Diferencia</strong><strong>${m(r.difference)}</strong></div>` : ''}
    ${closed && r.closing_notes ? `<div style="margin-top:4px">Notas: ${escapeHtml(r.closing_notes)}</div>` : ''}
    <div class="rep-sign"><span>Cajero</span><span>Supervisor</span></div>
  `;
}

function showReport(r) {
  document.getElementById('ticketModalTitle').textContent = r.kind === 'Z' ? 'Reporte Z' : 'Reporte X';
  document.getElementById('btnWaShare').classList.add('hidden');
  document.getElementById('ticketContent').innerHTML = reportHtml(r);
  document.getElementById('ticketModal').classList.remove('hidden');
}

async function printReportX() {
  const res = await custApi('session_report', { session_id: posSessionId() });
  if (res.error) { showToast(res.error, 'err'); return; }
  closeModal('closeModal');
  showReport(res.report);
}

async function confirmCloseSession() {
  const counted = parseFloat(document.getElementById('clCounted').value || '0');
  if (!(counted >= 0)) { showToast('Ingresa el efectivo contado.', 'err'); return; }
  if (!confirm(`¿Cerrar el turno ${POS.session_name}? Esta acción no se puede deshacer.`)) return;
  const res = await apiWithPin('close_session', {
    session_id: posSessionId(),
    counted_cash: counted,
    note: document.getElementById('clNote').value,
  });
  if (res.error) { showToast(res.error, 'err'); return; }
  closeModal('closeModal');
  showToast(`Turno ${res.session_name} cerrado. Diferencia: ${posSym()} ${Number(res.difference || 0).toFixed(2)}`, 'ok');
  if (res.report) {
    ON_TICKET_CLOSE = afterSessionClosed; // al cerrar el Reporte Z se sale del POS
    showReport(res.report);
  } else {
    afterSessionClosed();
  }
}

// ---------------- Historial con estado SUNAT ----------------

async function resendSunat(id, btn) {
  btn.disabled = true;
  btn.textContent = 'Enviando…';
  const res = await custApi('resend_sunat', { move_id: id });
  if (res.error) {
    showToast(res.error, 'err');
    btn.disabled = false;
    btn.textContent = 'Reenviar';
    return;
  }
  showToast(`SUNAT: ${res.sunat_status}. ${res.message || ''}`, res.sunat_status === 'ACEPTADO' ? 'ok' : 'warn');
  openHistoryModal();
}

['lmQty', 'lmPrice', 'lmDisc'].forEach((id) => {
  const el = document.getElementById(id);
  el.addEventListener('input', lineModalPreview);
  el.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); lineApply(); } });
});
document.getElementById('gdPct').addEventListener('input', globalDiscountPreview);
document.getElementById('gdPct').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyGlobalDiscount(); } });
document.getElementById('opAmount').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); confirmOpening(); } });

// Integración de la Fase 2 con la app
function reloadPosData() { refreshFromServer(); }

// ===========================================================================
// Fase 2: PIN de supervisor, cambio de cajero, devoluciones parciales,
// comunicación de baja e impuestos (ICBPER / exonerado / inafecto)
// ===========================================================================
let PIN_RESOLVE = null;
let REFUND = null; // { move_id, name, lines, can_void }

// Modal abierto de mayor prioridad (z-index y luego orden en el DOM): Esc cierra ese
function topOpenModal() {
  const open = [...document.querySelectorAll('.modal-bg:not(.hidden)')];
  open.sort((a, b) => (parseInt(getComputedStyle(a).zIndex, 10) || 0) - (parseInt(getComputedStyle(b).zIndex, 10) || 0));
  return open.length ? open[open.length - 1] : null;
}

// ---------------- PIN ----------------
function askPin(message, title) {
  if (PIN_RESOLVE) PIN_RESOLVE(null);
  document.getElementById('pinModalTitle').textContent = title || 'Autorización de supervisor';
  document.getElementById('pinMsg').textContent = message || 'Ingresa el PIN de un supervisor.';
  const inp = document.getElementById('pinInput');
  inp.value = '';
  document.getElementById('pinModal').classList.remove('hidden');
  setTimeout(() => inp.focus(), 60);
  return new Promise((resolve) => { PIN_RESOLVE = resolve; });
}

function pinResolve(value) {
  document.getElementById('pinModal').classList.add('hidden');
  document.getElementById('pinInput').value = '';
  const fn = PIN_RESOLVE;
  PIN_RESOLVE = null;
  if (fn) fn(value);
}

function pinKey(k) {
  const inp = document.getElementById('pinInput');
  if (k === 'C') inp.value = '';
  else if (k === 'B') inp.value = inp.value.slice(0, -1);
  else if (inp.value.length < 6) inp.value += k;
  inp.focus();
}

function pinSubmit() {
  const pin = document.getElementById('pinInput').value.replace(/\D/g, '');
  if (pin.length < 4) { document.getElementById('pinMsg').textContent = 'El PIN tiene entre 4 y 6 dígitos.'; return; }
  pinResolve(pin);
}

// Repite la llamada pidiendo PIN de supervisor mientras el servidor lo exija (máx. 3 intentos)
async function apiWithPin(ep, payload) {
  let res = await custApi(ep, payload);
  for (let i = 0; i < 3 && res && res.need_pin; i++) {
    const pin = await askPin(res.error);
    if (!pin) return res;
    res = await custApi(ep, Object.assign({}, payload, { supervisor_pin: pin }));
  }
  return res;
}

// Igual que apiWithPin pero conserva el comportamiento de postApi (errores de red se propagan: cola offline)
async function postWithPin(ep, payload) {
  let res = await postApi(ep, payload);
  for (let i = 0; i < 3 && res && res.need_pin; i++) {
    const pin = await askPin(res.error);
    if (!pin) return res;
    res = await postApi(ep, Object.assign({}, payload, { supervisor_pin: pin }));
  }
  return res;
}

// ---------------- Cajero activo (cambio de cajero con PIN) ----------------
function cashierStoreKey() { return `sofia_pos_cashier_${posSessionId()}`; }

function activeCashier() {
  try { return JSON.parse(sessionStorage.getItem(cashierStoreKey()) || 'null'); } catch (e) { return null; }
}

function activeCashierToken() {
  const c = activeCashier();
  return c ? c.token : null;
}

function renderCashier() {
  const el = document.getElementById('cashierLabel');
  if (!el) return;
  const c = activeCashier();
  el.textContent = c ? c.name.split(' ')[0] : 'Cajero';
  document.getElementById('btnCashier').title = c ? `Cajero activo: ${c.name}. Toca para cambiar.` : 'Cambiar de cajero con PIN';
}

async function openCashierSwitch() {
  const current = activeCashier();
  const pin = await askPin(current ? `Cajero actual: ${current.name}. Ingresa el PIN del nuevo cajero.` : 'Ingresa tu PIN de cajero.', 'Cambiar de cajero');
  if (!pin) return;
  const res = await custApi('switch_cashier', { session_id: posSessionId(), pin });
  if (res.error) { showToast(res.error, 'err'); return; }
  try {
    sessionStorage.setItem(cashierStoreKey(), JSON.stringify({ id: res.cashier_id, name: res.cashier_name, token: res.cashier_token }));
  } catch (e) { /* almacenamiento no disponible: el cajero activo dura hasta recargar */ }
  renderCashier();
  showToast(`Cajero activo: ${res.cashier_name}`, 'ok');
}

// ---------------- Impuestos en el ticket ----------------
function ticketTaxHtml(t, sym) {
  const m = (v) => `${escapeHtml(sym)} ${Number(v || 0).toFixed(2)}`;
  const b = t.tax_breakdown;
  if (!b) {
    return t.is_nrus
      ? `<div>Op. Inafecta (NRUS): ${m(t.amount_total)}</div>`
      : `<div>Op. Gravada: ${m(t.amount_untaxed)}</div><div>IGV 18%: ${m(t.amount_tax)}</div>`;
  }
  const rows = [
    ['Op. Gravada', b.gravada], ['Op. Exonerada', b.exonerada], ['Op. Inafecta', b.inafecta], ['Op. Gratuita', b.gratuita],
    ['IGV', b.igv], ['ISC', b.isc], ['ICBPER', b.icbper], ['Otros tributos', b.otros],
  ].filter(([label, v]) => v || label === 'IGV' && b.gravada);
  return rows.map(([label, v]) => `<div class="rep-row"><span>${label}</span><span>${m(v)}</span></div>`).join('')
    + (t.cashier ? `<div style="font-size:10.5px;margin-top:2px">Cajero: ${escapeHtml(t.cashier)}</div>` : '');
}

// ---------------- Devolución (NC total/parcial) y baja ----------------
async function voidDoc(id, name) {
  const res = await custApi('credit_note_info', { move_id: id });
  if (res.error) { showToast(res.error, 'err'); return; }
  REFUND = { move_id: id, name: res.name || name, lines: res.lines || [], can_void: !!res.can_void };
  document.getElementById('refundModalTitle').textContent = `Devolución · ${REFUND.name}`;
  document.getElementById('rfInfo').textContent = `${res.partner || ''}. Indica qué se devuelve; si devuelves todo, la nota de crédito anula el comprobante.`
    + (res.requires_pin ? ' Requiere PIN de supervisor.' : '');
  document.getElementById('rfLines').innerHTML = REFUND.lines.map((l, i) => `
    <div class="rf-line ${l.refundable <= 0 ? 'rf-done' : ''}">
      <div class="rf-name">${escapeHtml(l.name)}<small>Vendido ${fmtQty(l.qty)} · disponible ${fmtQty(l.refundable)} · ${money(l.unit_total)} c/u</small></div>
      <label class="sr-only" for="rfQty${i}">Cantidad a devolver de ${escapeHtml(l.name)}</label>
      <input id="rfQty${i}" class="rf-qty" type="number" min="0" step="any" max="${l.refundable}" inputmode="decimal" value="${l.refundable > 0 ? l.refundable : 0}" ${l.refundable <= 0 ? 'disabled' : ''} oninput="refundPreview()"/>
    </div>`).join('');
  document.getElementById('rfReason').value = '';
  document.getElementById('rfMsg').textContent = '';
  document.getElementById('rfVoidBox').classList.toggle('hidden', !REFUND.can_void);
  refundPreview();
  document.getElementById('refundModal').classList.remove('hidden');
}

function refundSelected() {
  return REFUND.lines.map((l, i) => ({ line: l, qty: parseFloat(document.getElementById(`rfQty${i}`).value) || 0 }));
}

function refundSetAll(all) {
  REFUND.lines.forEach((l, i) => { document.getElementById(`rfQty${i}`).value = all ? Math.max(0, l.refundable) : 0; });
  refundPreview();
}

function refundPreview() {
  const total = refundSelected().reduce((s, x) => s + x.qty * x.line.unit_total, 0);
  document.getElementById('rfTotal').textContent = `A devolver: ${posSym()} ${total.toFixed(2)}`;
}

async function submitRefund() {
  const msg = document.getElementById('rfMsg');
  msg.className = 'cust-msg cust-msg-err';
  const sel = refundSelected();
  const bad = sel.find((x) => x.qty < 0 || x.qty > x.line.refundable + 1e-6);
  if (bad) { msg.textContent = `Cantidad inválida en "${bad.line.name}" (máx. ${fmtQty(bad.line.refundable)}).`; return; }
  const lines = sel.filter((x) => x.qty > 0).map((x) => ({ line_id: x.line.line_id, qty: x.qty }));
  if (!lines.length) { msg.textContent = 'Indica al menos una cantidad a devolver.'; return; }
  const btn = document.getElementById('rfSubmit');
  btn.disabled = true;
  const res = await apiWithPin('credit_note', {
    move_id: REFUND.move_id, session_id: posSessionId(), lines,
    reason: document.getElementById('rfReason').value.trim(),
  });
  btn.disabled = false;
  if (res.error) { msg.textContent = res.error; return; }
  closeModal('refundModal');
  showToast(`Nota de crédito ${res.credit_note_name} por ${posSym()} ${Number(res.refund_amount).toFixed(2)}${res.partial ? ' (parcial)' : ''}`, 'ok');
  if (res.stock_warning) showToast(res.stock_warning, 'warn');
  openHistoryModal();
  reloadPosData();
}

async function voidSelected() {
  const msg = document.getElementById('rfMsg');
  msg.className = 'cust-msg cust-msg-err';
  const reason = document.getElementById('rfReason').value.trim();
  if (reason.length < 3) { msg.textContent = 'Escribe el motivo de la baja en el campo "Motivo".'; document.getElementById('rfReason').focus(); return; }
  if (!confirm(`¿Comunicar a SUNAT la baja de ${REFUND.name}? Esta acción no se puede deshacer.`)) return;
  const btn = document.getElementById('rfVoidBtn');
  btn.disabled = true;
  const res = await apiWithPin('void_document', { move_id: REFUND.move_id, session_id: posSessionId(), reason });
  btn.disabled = false;
  if (res.error) { msg.textContent = res.error; return; }
  if (!res.voided) { msg.className = 'cust-msg'; msg.textContent = res.message; return; }
  closeModal('refundModal');
  showToast(`${REFUND.name}: ${res.message}`, 'ok');
  if (res.stock_warning) showToast(res.stock_warning, 'warn');
  openHistoryModal();
  reloadPosData();
}

document.getElementById('pinInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); pinSubmit(); }
});
renderCashier();

// ===========================================================================
// Fase 3: listas de precios, venta al crédito, productos por peso y balanza,
// escáner con cámara, imágenes de productos y resumen del turno
// ===========================================================================
let PRICE_MAP = {};
let PRICES_FOR = undefined;  // cliente para el que se cargaron los precios
let PRICE_TIMER = null;
let IMG_CACHE = {};
let IMG_QUEUE = new Set();
let IMG_TIMER = null;
let IMG_OBSERVER = null;
let SCAN_STREAM = null;
let SCAN_TIMER = null;

// ---------------- Precios por cliente (listas de precios) ----------------
function priceFor(prod) {
  const p = PRICE_MAP[String(prod.id)];
  return p !== undefined ? Number(p) : Number(prod.list_price || 0);
}

function scheduleCustomerPrices() {
  if (!POS || !POS.use_pricelists) return;
  const pid = CUSTOMER ? CUSTOMER.id : null;
  if (pid === PRICES_FOR) return;
  PRICES_FOR = pid;
  clearTimeout(PRICE_TIMER);
  PRICE_TIMER = setTimeout(loadCustomerPrices, 50);
}

async function loadCustomerPrices() {
  const pid = PRICES_FOR;
  const res = await custApi('customer_prices', { session_id: posSessionId(), partner_id: pid });
  if (res.error || pid !== PRICES_FOR) return;
  PRICE_MAP = res.prices || {};
  let changed = false;
  CART.forEach((i) => {
    if (i.manual_price) return;
    const prod = POS.catalog.find((p) => p.id === i.product_id);
    if (!prod) return;
    const np = priceFor(prod);
    if (Math.abs(np - i.price) > 0.0001) { i.price = np; i.list_price = np; changed = true; }
  });
  renderProducts();
  renderCart();
  if (changed) showToast(`Precios actualizados${res.pricelist ? ': ' + res.pricelist : ''}`, 'ok');
}

// ---------------- Carrito: peso, balanza y precio de lista ----------------
function addToCart(prodId, qty) {
  const prod = POS.catalog.find((p) => p.id === prodId);
  if (!prod) return;
  if (isStockTracked(prod) && Number(prod.qty_available || 0) <= 0) showToast(`Aviso: "${prod.name}" figura sin stock`, 'warn');
  const price = priceFor(prod);
  const add = qty || 1;
  // Los productos por peso van en líneas separadas (cada pesada es distinta)
  const existing = prod.is_weighted ? null : CART.find((i) => i.product_id === prodId && !i.manual_price);
  if (existing) existing.qty = Math.round((existing.qty + add) * 1000) / 1000;
  else {
    CART.push({
      product_id: prod.id, name: prod.name, price, qty: add, discount: 0, list_price: price,
      fixed_tax: Number(prod.fixed_tax || 0), tax_note: prod.tax_note || '',
      is_weighted: !!prod.is_weighted, uom_name: prod.uom_name || '',
    });
  }
  renderCart();
  if (prod.is_weighted && !qty) {
    openLineModal(CART.length - 1); // pedir el peso
    showToast(`Ingresa el peso en ${prod.uom_name || 'kg'}`, 'info');
    return;
  }
  focusBarcodeInput();
}

// Código leído por lector USB o cámara: código exacto o etiqueta de balanza (EAN-13 con peso)
function handleScannedCode(raw) {
  const code = String(raw || '').trim();
  if (!code || !POS) return false;
  const low = code.toLowerCase();
  const exact = POS.catalog.find((p) => (p.barcode || '').toLowerCase() === low || (p.default_code || '').toLowerCase() === low);
  if (exact) { addToCart(exact.id); return true; }
  const prefix = POS.scale_barcode_prefix || '';
  if (prefix && /^\d{13}$/.test(code) && code.startsWith(prefix)) {
    const item = code.substr(prefix.length, 5);
    const grams = parseInt(code.substr(prefix.length + 5, 5), 10);
    const prod = POS.catalog.find((p) => {
      const bc = p.barcode || '';
      const dc = p.default_code || '';
      return bc === prefix + item || bc.startsWith(prefix + item) || dc === item || dc === String(parseInt(item, 10));
    });
    if (prod && grams > 0) {
      const kg = Math.round(grams) / 1000;
      addToCart(prod.id, kg);
      showToast(`${prod.name}: ${kg.toFixed(3)} kg`, 'ok');
      return true;
    }
  }
  return false;
}

// ---------------- Escáner con la cámara (BarcodeDetector) ----------------
async function openScanner() {
  if (!('BarcodeDetector' in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showToast('Este navegador no permite escanear con la cámara. Usa Chrome en Android o un lector de códigos USB.', 'warn');
    return;
  }
  const status = document.getElementById('scanStatus');
  status.className = 'cust-msg';
  status.textContent = 'Abriendo la cámara…';
  document.getElementById('scanModal').classList.remove('hidden');
  try {
    SCAN_STREAM = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
  } catch (e) {
    status.className = 'cust-msg cust-msg-err';
    status.textContent = 'No se pudo abrir la cámara. Revisa el permiso de cámara del navegador o de la app.';
    return;
  }
  const video = document.getElementById('scanVideo');
  video.srcObject = SCAN_STREAM;
  try { await video.play(); } catch (e) { /* algunos navegadores reproducen solo al mostrarse */ }
  let formats = ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128', 'code_39', 'qr_code'];
  try {
    const supported = await BarcodeDetector.getSupportedFormats();
    formats = formats.filter((f) => supported.includes(f));
  } catch (e) { /* usar la lista por defecto */ }
  const detector = new BarcodeDetector({ formats });
  status.textContent = 'Apunta al código de barras.';
  let last = '';
  const tick = async () => {
    if (!SCAN_STREAM) return;
    try {
      const codes = await detector.detect(video);
      if (codes.length && codes[0].rawValue !== last) {
        last = codes[0].rawValue;
        if (handleScannedCode(last)) {
          status.className = 'cust-msg cust-msg-ok';
          status.textContent = `Agregado: ${last}`;
          if (navigator.vibrate) navigator.vibrate(60);
        } else {
          status.className = 'cust-msg cust-msg-err';
          status.textContent = `Código ${last} no encontrado en el catálogo.`;
        }
        setTimeout(() => { last = ''; }, 1500);
      }
    } catch (e) { /* cuadro no listo */ }
    SCAN_TIMER = setTimeout(tick, 250);
  };
  tick();
}

function stopScanner() {
  clearTimeout(SCAN_TIMER);
  if (SCAN_STREAM) SCAN_STREAM.getTracks().forEach((t) => t.stop());
  SCAN_STREAM = null;
  const video = document.getElementById('scanVideo');
  if (video) video.srcObject = null;
}

// ---------------- Imágenes de productos (carga diferida) ----------------
function imgMime(b64) {
  if (b64.startsWith('/9j/')) return 'image/jpeg';
  if (b64.startsWith('R0lG')) return 'image/gif';
  if (b64.startsWith('UklG')) return 'image/webp';
  if (b64.startsWith('PHN2') || b64.startsWith('PD94')) return 'image/svg+xml';
  return 'image/png';
}

function productImgHtml(p) {
  if (!POS.show_product_images || !p.has_image) return '';
  const cached = IMG_CACHE[p.id];
  return `<div class="prod-img" data-img="${p.id}" ${cached ? `style="background-image:url('${cached}')"` : ''}></div>`;
}

function observeProductImages() {
  if (!POS || !POS.show_product_images) return;
  if (!IMG_OBSERVER && 'IntersectionObserver' in window) {
    IMG_OBSERVER = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (!en.isIntersecting) return;
        const id = en.target.dataset.img;
        IMG_OBSERVER.unobserve(en.target);
        if (!IMG_CACHE[id]) { IMG_QUEUE.add(id); clearTimeout(IMG_TIMER); IMG_TIMER = setTimeout(fetchProductImages, 80); }
      });
    }, { rootMargin: '200px' });
  }
  document.querySelectorAll('.prod-img[data-img]').forEach((el) => {
    if (IMG_CACHE[el.dataset.img]) return;
    // Las que ya están en pantalla se piden de inmediato; el resto al hacer scroll
    const r = el.getBoundingClientRect();
    if (!IMG_OBSERVER || (r.top < innerHeight + 200 && r.bottom > -200)) IMG_QUEUE.add(el.dataset.img);
    else IMG_OBSERVER.observe(el);
  });
  if (IMG_QUEUE.size) { clearTimeout(IMG_TIMER); IMG_TIMER = setTimeout(fetchProductImages, 30); }
}

async function fetchProductImages() {
  const ids = [...IMG_QUEUE].slice(0, 24);
  ids.forEach((id) => IMG_QUEUE.delete(id));
  if (!ids.length) return;
  const res = await custApi('product_images', { product_ids: ids });
  if (!res.error) {
    Object.entries(res.images || {}).forEach(([id, b64]) => {
      IMG_CACHE[id] = `data:${imgMime(b64)};base64,${b64}`;
      document.querySelectorAll(`.prod-img[data-img="${id}"]`).forEach((el) => { el.style.backgroundImage = `url('${IMG_CACHE[id]}')`; });
    });
  }
  if (IMG_QUEUE.size) IMG_TIMER = setTimeout(fetchProductImages, 50);
}

// ---------------- Venta al crédito ----------------
function isCreditMethod() {
  const m = getActivePayMethod();
  return !!m && m.code === 'credit';
}

function syncCreditUi() {
  const credit = isCreditMethod();
  document.getElementById('paidInput').classList.toggle('hidden', credit);
  const quick = document.querySelector('.quick-amts');
  if (quick && credit) quick.classList.add('hidden');
  if (credit && SPLIT) { SPLIT = null; const a = document.getElementById('splitAmount'); if (a) a.value = ''; }
  return credit;
}

// ---------------- Resumen del turno ----------------
async function openDashboard() {
  const res = await custApi('day_dashboard', { session_id: posSessionId() });
  if (res.error) { showToast(res.error, 'err'); return; }
  const sym = res.currency_symbol || 'S/';
  const m = (v) => `${escapeHtml(sym)} ${Number(v || 0).toFixed(2)}`;
  const maxHour = Math.max(1, ...res.by_hour.map((h) => h.total));
  const hours = res.by_hour.map((h) => `
    <div class="dash-bar"><span>${String(h.hour).padStart(2, '0')}:00</span>
      <div class="track"><div class="fill" style="width:${Math.max(2, Math.round(h.total / maxHour * 100))}%"></div></div>
      <span class="val">${m(h.total)}</span></div>`).join('') || '<div class="dash-empty">Aún no hay ventas en este turno.</div>';
  const top = res.top_products.map((p, i) => `<div class="dash-row"><span>${i + 1}. ${escapeHtml(p.name)} · ${fmtQty(p.qty)}</span><strong>${m(p.total)}</strong></div>`).join('')
    || '<div class="dash-empty">Sin productos vendidos.</div>';
  const methods = res.by_method.map((p) => `<div class="dash-row"><span>${escapeHtml(p.label)}</span><strong>${m(p.net)}</strong></div>`).join('')
    || '<div class="dash-empty">Sin cobros.</div>';
  const cashiers = (res.by_cashier || []).map((c) => `<div class="dash-row"><span>${escapeHtml(c.label)} (${c.count})</span><strong>${m(c.total)}</strong></div>`).join('');
  document.getElementById('dashModalTitle').textContent = `Resumen · ${res.session_name}`;
  document.getElementById('dashBody').innerHTML = `
    <div class="dash-kpis">
      <div class="dash-kpi"><span>Venta neta</span><strong>${m(res.net_total)}</strong></div>
      <div class="dash-kpi"><span>Comprobantes</span><strong>${res.sales_count}</strong></div>
      <div class="dash-kpi"><span>Ticket promedio</span><strong>${m(res.avg_ticket)}</strong></div>
      <div class="dash-kpi"><span>Efectivo esperado</span><strong>${m(res.cash_expected)}</strong></div>
    </div>
    <div class="dash-sec">Ventas por hora</div>${hours}
    <div class="dash-sec">Más vendidos</div>${top}
    <div class="dash-sec">Medios de pago</div>${methods}
    ${cashiers ? `<div class="dash-sec">Por cajero</div>${cashiers}` : ''}
    ${res.refunds_total ? `<div class="dash-sec">Devoluciones</div><div class="dash-row"><span>Notas de crédito</span><strong>-${m(res.refunds_total)}</strong></div>` : ''}`;
  document.getElementById('dashModal').classList.remove('hidden');
}

// ---------------------------------------------------------------------------
// Historial de comprobantes: tarjetas, búsqueda y filtro por estado SUNAT
// ---------------------------------------------------------------------------
let HIST_TICKETS = [];
let HIST_FILTER = 'all';

async function openHistoryModal() {
  const res = await custApi('tickets', { session_id: posSessionId() });
  if (res.error) { showToast(res.error, 'err'); return; }
  HIST_TICKETS = res.tickets || [];
  renderHistory();
  document.getElementById('historyModal').classList.remove('hidden');
}

function setHistoryFilter(f) {
  HIST_FILTER = f;
  document.querySelectorAll('.hist-chip').forEach((b) => b.classList.toggle('active', b.dataset.f === f));
  renderHistory();
}

function renderHistory() {
  const q = (document.getElementById('histSearch').value || '').trim().toLowerCase();
  const pending = HIST_TICKETS.filter((t) => (t.sunat_status || 'PENDIENTE') === 'PENDIENTE');
  const accepted = HIST_TICKETS.filter((t) => t.sunat_status === 'ACEPTADO');
  const total = HIST_TICKETS.reduce((s, t) => s + Number(t.amount || 0), 0);
  const certIssue = pending.some((t) => /certificad/i.test(t.sunat_msg || ''));
  document.getElementById('historySummary').innerHTML =
    `${HIST_TICKETS.length} comprobante(s) · ${money(total)} · ${accepted.length} aceptado(s) · ${pending.length} pendiente(s)`
    + (certIssue ? '<div class="hist-alert">SUNAT no recibe los comprobantes: falta el certificado digital de la empresa. '
      + 'Configúralo en Facturación → Configuración → Ajustes → Facturación electrónica y luego usa "Reenviar".</div>' : '');
  const list = HIST_TICKETS.filter((t) => {
    const st = t.sunat_status || 'PENDIENTE';
    if (HIST_FILTER === 'pending' && st !== 'PENDIENTE') return false;
    if (HIST_FILTER === 'ok' && st !== 'ACEPTADO') return false;
    return !q || (t.name || '').toLowerCase().includes(q) || (t.partner || '').toLowerCase().includes(q);
  });
  document.getElementById('historyList').innerHTML = list.map((tk) => {
    const st = tk.sunat_status || 'PENDIENTE';
    const cls = st === 'ACEPTADO' ? 'sunat-ok' : (st === 'ANULADO' || st === 'INTERNO') ? 'sunat-muted' : 'sunat-warn';
    const voided = tk.reversed || tk.payment_state === 'reversed';
    const resend = st === 'PENDIENTE'
      ? `<button type="button" class="btn btn-teal" onclick="resendSunat(${Number(tk.id)}, this)">Reenviar</button>` : '';
    const nc = !voided
      ? `<button type="button" class="btn btn-err" data-name="${escapeHtml(tk.name)}" title="Nota de crédito o devolución" onclick="voidDoc(${Number(tk.id)}, this.dataset.name)">Devolver</button>`
      : '<span class="hist-void">Anulado</span>';
    return `
      <article class="hist-item ${voided ? 'is-void' : ''}">
        <div class="hist-top">
          <span class="hist-name">${escapeHtml(tk.name)}</span>
          <span class="sunat-badge ${cls}">${st === 'INTERNO' ? 'Ticket interno' : 'SUNAT: ' + escapeHtml(st)}</span>
          <span class="hist-amount">${money(tk.amount)}</span>
        </div>
        <div class="hist-meta">${escapeHtml(tk.partner)} · ${escapeHtml(tk.date)}</div>
        ${st === 'PENDIENTE' && tk.sunat_msg ? `<div class="hist-err" title="${escapeHtml(tk.sunat_msg)}">${escapeHtml(tk.sunat_msg)}</div>` : ''}
        <div class="hist-btns">
          <button type="button" class="btn btn-sec" onclick="reprint(${Number(tk.id)})">Ver</button>
          ${resend}
          ${nc}
        </div>
      </article>`;
  }).join('') || `<div class="hist-empty">${HIST_TICKETS.length ? 'Ningún comprobante coincide con el filtro.' : 'Sin comprobantes en este turno.'}</div>`;
}

if (AUTH && POS) {
  document.getElementById('fServer').value = AUTH.serverUrl;
  bootTerminal();
}
