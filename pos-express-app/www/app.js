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

  if (!CUSTOMER) CUSTOMER = POS.default_partner;
  renderCustomer();
  renderCategories();
  renderProducts();
  renderPayMethods();
  renderCart();
}

function renderCustomer() {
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
  const b03 = document.getElementById('btnDoc03');
  const b01 = document.getElementById('btnDoc01');
  b03.classList.toggle('active', t === '03');
  b03.setAttribute('aria-pressed', String(t === '03'));
  b01.classList.toggle('active', t === '01');
  b01.setAttribute('aria-pressed', String(t === '01'));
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
        <div class="prod-name">${escapeHtml(p.name)}</div>
        <div class="prod-meta">
          <span class="prod-price">${escapeHtml(sym)} ${Number(p.list_price || 0).toFixed(2)}</span>
          ${tracked ? `<span class="prod-stock ${stockCls}">${stockTxt}</span>` : ''}
        </div>
      </button>
    `;
  }).join('') || '<div style="color:var(--muted);padding:20px">Sin productos encontrados.</div>';
}

document.getElementById('searchInput').addEventListener('input', renderProducts);
document.getElementById('searchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && POS) {
    const q = e.target.value.trim().toLowerCase();
    const exact = POS.catalog.find(p => (p.barcode || '').toLowerCase() === q || (p.default_code || '').toLowerCase() === q);
    if (exact) {
      e.preventDefault();
      addToCart(exact.id);
      e.target.value = '';
      renderProducts();
    }
  }
});

// Atajos globales de cajero: F2 Buscar, F4 Cobrar, F8 Cliente, Esc Cerrar/Limpiar
document.addEventListener('keydown', (e) => {
  if (document.getElementById('appView').classList.contains('hidden')) return;
  if (e.key === 'Escape') {
    const openModal = document.querySelector('.modal-bg:not(.hidden)');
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

function addToCart(prodId) {
  const prod = POS.catalog.find(p => p.id === prodId);
  if (!prod) return;
  if (isStockTracked(prod) && Number(prod.qty_available || 0) <= 0) {
    showToast(`Aviso: "${prod.name}" figura sin stock`, 'warn');
  }
  const ex = CART.find(i => i.product_id === prodId);
  if (ex) ex.qty += 1;
  else CART.push({ product_id: prod.id, name: prod.name, price: Number(prod.list_price || 0), qty: 1, discount: 0 });
  renderCart();
  focusBarcodeInput();
}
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
function cartTotalAmount() {
  return CART.reduce((s, i) => s + (i.qty * i.price * (1 - (i.discount || 0) / 100)), 0);
}

function renderCart() {
  if (!POS) return;
  const sym = POS.company_info.currency_symbol || 'S/';
  document.getElementById('cartLines').innerHTML = CART.map((item, idx) => `
    <div class="cart-item">
      <div style="flex:1;min-width:0">
        <div style="font-size:13.5px;font-weight:600;word-break:break-word">${escapeHtml(item.name)}</div>
        <div style="font-size:12px;color:var(--muted)">${escapeHtml(sym)} ${item.price.toFixed(2)} c/u</div>
      </div>
      <div class="qty-ctrl">
        <button type="button" class="qty-btn" aria-label="Disminuir cantidad" onclick="chQty(${idx}, -1)">−</button>
        <span style="min-width:24px;text-align:center;font-weight:800;font-size:14px">${item.qty}</span>
        <button type="button" class="qty-btn" aria-label="Aumentar cantidad" onclick="chQty(${idx}, 1)">+</button>
        <button type="button" class="del-btn" aria-label="Quitar ${escapeHtml(item.name)}" onclick="removeCartItem(${idx})">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>
        </button>
      </div>
      <div style="min-width:68px;text-align:right;font-weight:800;font-size:13.5px">${escapeHtml(sym)} ${(item.qty * item.price).toFixed(2)}</div>
    </div>
  `).join('') || '<div style="text-align:center;color:var(--muted);padding:36px 10px;font-size:13.5px">Agrega productos desde el catálogo o escanea con lector [F2]</div>';

  const tot = cartTotalAmount();
  document.getElementById('cartTotal').textContent = `${sym} ${tot.toFixed(2)}`;
  document.getElementById('mobCartBtn').textContent = `Carrito (${CART.reduce((s, i) => s + i.qty, 0)}) · ${sym} ${tot.toFixed(2)}`;
  updateChange();
}

function getActivePayMethod() {
  if (!POS || !POS.payment_methods) return null;
  return POS.payment_methods.find(m => m.id === PAY_JOURNAL_ID) || POS.payment_methods[0] || null;
}

function renderPayMethods() {
  if (!POS) return;
  if (POS.payment_methods.length && !PAY_JOURNAL_ID) PAY_JOURNAL_ID = POS.payment_methods[0].id;
  document.getElementById('payMethods').innerHTML = POS.payment_methods.map(m => `
    <button type="button" class="pay-btn pay-${escapeHtml(m.code)} ${PAY_JOURNAL_ID === m.id ? 'active' : ''}" aria-pressed="${PAY_JOURNAL_ID === m.id}" onclick="setPayMethod(${m.id})">${escapeHtml(m.name)}</button>
  `).join('');
  const activeMethod = getActivePayMethod();
  const refEl = document.getElementById('payRefInput');
  if (refEl) refEl.classList.toggle('hidden', !activeMethod || activeMethod.code === 'cash');
}
function setPayMethod(id) {
  PAY_JOURNAL_ID = id;
  renderPayMethods();
  updateChange();
}
function setQuickPaid(v) {
  if (isExactPayMethod()) return;
  const tot = cartTotalAmount();
  document.getElementById('paidInput').value = (v === 'exact' ? tot : v).toFixed(2);
  updateChange();
}
// Yape y Plin no admiten vuelto: el monto recibido es siempre el total exacto
const EXACT_PAY_CODES = ['yape', 'plin'];
function isExactPayMethod() {
  const m = getActivePayMethod();
  return !!m && EXACT_PAY_CODES.includes(m.code);
}
function syncExactPayment() {
  const exact = isExactPayMethod();
  const inp = document.getElementById('paidInput');
  const quick = document.querySelector('.quick-amts');
  inp.readOnly = exact;
  inp.setAttribute('aria-readonly', String(exact));
  if (quick) quick.classList.toggle('hidden', exact);
  if (exact) {
    const tot = cartTotalAmount();
    inp.value = tot > 0 ? tot.toFixed(2) : '';
    inp.dataset.autoExact = '1';
  } else if (inp.dataset.autoExact) {
    // Al volver a Efectivo, limpiar el monto que se llenó automáticamente
    inp.value = '';
    delete inp.dataset.autoExact;
  }
  return exact;
}

function updateChange() {
  if (!POS) return;
  const exact = syncExactPayment();
  const sym = POS.company_info.currency_symbol || 'S/';
  const tot = cartTotalAmount();
  const raw = document.getElementById('paidInput').value.trim();
  const lbl = document.getElementById('changeLbl');
  if (exact) {
    lbl.classList.remove('change-short');
    lbl.textContent = `Monto exacto · Vuelto: ${sym} 0.00`;
    return;
  }
  if (!raw) {
    lbl.classList.remove('change-short');
    lbl.textContent = `Vuelto: ${sym} 0.00`;
    return;
  }
  const paid = parseFloat(raw) || 0;
  if (paid + 0.001 < tot) {
    lbl.classList.add('change-short');
    lbl.textContent = `Falta: ${sym} ${(tot - paid).toFixed(2)}`;
  } else {
    lbl.classList.remove('change-short');
    lbl.textContent = `Vuelto: ${sym} ${(paid - tot).toFixed(2)}`;
  }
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
  const tot = cartTotalAmount();
  const rawPaid = document.getElementById('paidInput').value.trim();
  const activePay = getActivePayMethod();
  if (rawPaid && activePay && activePay.code === 'cash') {
    const entered = parseFloat(rawPaid) || 0;
    if (entered + 0.001 < tot) {
      showToast(`Efectivo insuficiente: faltan ${currencySym()} ${(tot - entered).toFixed(2)}`, 'err');
      document.getElementById('paidInput').focus();
      return;
    }
  }

  CHECKOUT_BUSY = true;
  const btn = document.getElementById('btnPay');
  btn.disabled = true;
  btn.querySelector('span').textContent = 'Procesando...';
  const sj = POS.sales_journals.find(j => j.code_type === DOC_TYPE) || POS.sales_journals[0];
  const paid = isExactPayMethod() ? tot : (rawPaid ? (parseFloat(rawPaid) || tot) : tot);
  const payload = {
    session_id: AUTH.sessionId,
    partner_id: CUSTOMER ? CUSTOMER.id : null,
    lines: JSON.parse(JSON.stringify(CART)),
    amount_paid: paid,
    doc_type_code: DOC_TYPE,
    payment_journal_id: PAY_JOURNAL_ID,
    sales_journal_id: sj ? sj.id : null,
    note: (document.getElementById('payRefInput').value || '').trim(),
    client_uuid: newClientUuid()
  };

  try {
    if (!navigator.onLine) throw new Error('OFFLINE_MODE');
    const res = await postApi('checkout', payload);
    if (res.error) { showToast(res.error, 'err'); return; }
    CART = [];
    document.getElementById('paidInput').value = '';
    document.getElementById('payRefInput').value = '';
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
      doc_badge: DOC_TYPE === '01' ? 'FACTURA (PENDIENTE SYNC)' : 'BOLETA (PENDIENTE SYNC)',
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

  if (t.stock_warning) showToast(t.stock_warning, 'warn');
  const sym = t.currency_symbol || 'S/';
  const rows = (t.lines || []).map(l => `
    <tr>
      <td>${Number(l.qty || 0)}</td>
      <td>${escapeHtml(l.name)}</td>
      <td class="num">${escapeHtml(sym)} ${Number(l.subtotal || 0).toFixed(2)}</td>
    </tr>
  `).join('');
  const taxHtml = t.is_nrus
    ? `<div>Op. Inafecta (NRUS): ${escapeHtml(sym)} ${Number(t.amount_total).toFixed(2)}</div>`
    : `<div>Op. Gravada: ${escapeHtml(sym)} ${Number(t.amount_untaxed).toFixed(2)}</div><div>IGV 18%: ${escapeHtml(sym)} ${Number(t.amount_tax).toFixed(2)}</div>`;
  const cpeUrl = t.cpe_url || 'https://apisunat.pro/consulta';
  // QR SUNAT generado por el servidor (data URI); sin servicios externos. Offline: se imprime al sincronizar.
  const qrHtml = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(t.qr_image || '')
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
      <span style="font-size:11px">SUNAT: ${escapeHtml(t.sunat_status)}</span>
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

async function openHistoryModal() {
  try {
    const res = await postApi('tickets', { session_id: AUTH.sessionId });
    const sym = POS.company_info.currency_symbol || 'S/';
    document.getElementById('historyList').innerHTML = (res.tickets || []).map(tk => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid #EEF0F4;gap:8px">
        <div><strong>${escapeHtml(tk.name)}</strong> · ${escapeHtml(tk.partner)}<br/><span style="font-size:12px;color:var(--muted)">${escapeHtml(tk.date)} · ${escapeHtml(sym)} ${Number(tk.amount || 0).toFixed(2)}</span></div>
        <div style="display:flex;gap:6px">
          <button type="button" class="btn btn-sec btn-touch-sm" onclick="reprint(${tk.id})">Ver</button>
          ${!tk.reversed && tk.payment_state !== 'reversed' ? `<button type="button" class="btn btn-err btn-touch-sm" data-name="${escapeHtml(tk.name)}" onclick="voidDoc(${Number(tk.id)}, this.dataset.name)">NC</button>` : '<span style="font-size:12px;color:var(--err);font-weight:700;align-self:center">Anulado</span>'}
        </div>
      </div>
    `).join('') || '<div style="color:var(--muted);padding:16px">Sin comprobantes en este turno.</div>';
    document.getElementById('historyModal').classList.remove('hidden');
  } catch (e) {
    showToast(e.message || 'No se pudo cargar el historial', 'err');
  }
}
async function reprint(id) {
  const res = await postApi('ticket_detail', { move_id: id });
  if (res.ticket) { closeModal('historyModal'); showTicket(res.ticket); }
}
async function voidDoc(id, name) {
  if (!confirm(`¿Emitir Nota de Crédito para anular ${name}?`)) return;
  try {
    const res = await postApi('credit_note', { move_id: id, session_id: AUTH.sessionId, reason: 'Anulación desde POS Express App' });
    if (res.error) { showToast(res.error, 'err'); return; }
    showToast(`Nota de Crédito emitida: ${res.credit_note_name}`, 'ok');
    openHistoryModal();
    refreshFromServer();
  } catch (e) {
    showToast(e.message || 'Error al emitir Nota de Crédito', 'err');
  }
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
async function confirmCloseSession() {
  try {
    const res = await postApi('close_session', {
      session_id: AUTH.sessionId,
      counted_cash: parseFloat(document.getElementById('clCounted').value || '0'),
      note: document.getElementById('clNote').value
    });
    if (res.error) { showToast(res.error, 'err'); return; }
    showToast(`Turno ${res.session_name} cerrado. Diferencia: ${currencySym()} ${Number(res.difference || 0).toFixed(2)}`, 'ok');
    doLogout();
  } catch (e) {
    showToast(e.message || 'Error al cerrar turno', 'err');
  }
}

function toggleMobileView(showCart) { document.getElementById('workspace').classList.toggle('show-cart', showCart); }
function closeModal(id) {
  document.getElementById(id).classList.add('hidden');
  focusBarcodeInput();
}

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

if (AUTH && POS) {
  document.getElementById('fServer').value = AUTH.serverUrl;
  bootTerminal();
}
