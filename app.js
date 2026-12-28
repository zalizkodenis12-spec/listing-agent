// VerdeList AI v3.0 — Persistent Frontend Controller
// Zero state loss on F5 reload, zero polling overwrites while editing, full Accounts Vault & 6-Tab Reports

if (window.Telegram && window.Telegram.WebApp) {
  window.Telegram.WebApp.ready();
  window.Telegram.WebApp.expand();
  try {
    window.Telegram.WebApp.setHeaderColor("#FFFFFF");
    window.Telegram.WebApp.setBackgroundColor("#F5FCF8");
  } catch {}
}

let appState = null;
let activeListingId = localStorage.getItem("vl_listing_id") || "";
let activeCardLang = localStorage.getItem("vl_card_lang") || "es";
let currentPage = localStorage.getItem("vl_page") || "dashboard";
let pollTimer = null;
let pollInFlight = false;
let cardDirty = false;
let draftTexts = {};
let draftSpecs = [];
let lastListingOptsKey = "";
let lastScreenshotRendered = "";
let lastAccPortalOptsKey = "";
let lastInspectorOptsKey = "";

function saveUiPref(k, v) {
  try { localStorage.setItem(k, String(v)); } catch {}
}

function setCardDirty(flag) {
  cardDirty = !!flag;
  const b = document.getElementById("dirtyBadge");
  if (b) b.classList.toggle("hidden", !cardDirty);
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function jsAttr(v) {
  return esc(JSON.stringify(String(v ?? "")));
}

function safeUrl(u) {
  const s = String(u ?? "").trim();
  if (/^https?:\/\//i.test(s) || (s.startsWith("/") && !s.startsWith("//"))) return s;
  return "#";
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__vlToast);
  window.__vlToast = setTimeout(() => el.classList.remove("show"), 2900);
}

async function api(path, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const headers = Object.assign({}, isForm ? {} : { "Content-Type": "application/json" }, opts.headers || {});
  const resp = await fetch(path, Object.assign({}, opts, { headers }));
  if (!resp.ok) {
    let detail = `Ошибка HTTP ${resp.status}`;
    try {
      const j = await resp.json();
      if (j.detail) detail = j.detail;
    } catch {}
    throw new Error(detail);
  }
  return resp.json();
}

function statusBadge(st) {
  switch (st) {
    case "published": return { label: "Опубликовано", cls: "tag solid" };
    case "moderation": return { label: "На модерации", cls: "tag" };
    case "owner_action": return { label: "Действие владельца", cls: "tag white" };
    case "error": return { label: "Ошибка", cls: "tag dashed" };
    default: return { label: "Ожидает", cls: "tag dashed" };
  }
}

function healthBadge(st) {
  switch (st) {
    case "active": return { label: "Активен", cls: "tag solid" };
    case "limited": return { label: "Ограничение", cls: "tag white" };
    case "warning": return { label: "Предупреждение", cls: "tag dashed" };
    case "banned": return { label: "Бан (Пауза)", cls: "tag dashed" };
    default: return { label: "Нужен вход", cls: "tag" };
  }
}

function formatTs(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function getActiveListing() {
  if (!appState || !appState.listings) return null;
  return appState.listings.find(x => x.id === activeListingId) || appState.listings[0] || null;
}

// ==================== NAVIGATION (PERSISTED ACROSS F5) ====================
function switchPage(page) {
  const target = document.getElementById("page-" + page);
  if (!target) page = "dashboard";
  currentPage = page;
  saveUiPref("vl_page", page);

  document.querySelectorAll(".page-view").forEach(el => el.classList.add("hidden"));
  document.getElementById("page-" + page).classList.remove("hidden");

  document.querySelectorAll("#sideNav .nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  document.querySelectorAll("#mobileNav .mob-btn").forEach(b => b.classList.toggle("active", b.dataset.page === page));

  if (appState) {
    if (page === "card") { if (!cardDirty) hydrateCardForm(); loadMarketingKit(); }
    if (page === "portals") renderPortalsTable();
    if (page === "reports") renderReportsAndAccounts();
    if (page === "errors") renderErrorsAndLogs();
    if (page === "adapters") renderInspector();
    if (page === "settings") hydrateSettings();
  }
}

function switchPortalsSubTab(sub) {
  saveUiPref("vl_portals_subtab", sub);
  document.getElementById("sub-registry").classList.toggle("hidden", sub !== "registry");
  document.getElementById("sub-discovery").classList.toggle("hidden", sub !== "discovery");
  document.getElementById("subTabRegBtn").classList.toggle("active", sub === "registry");
  document.getElementById("subTabDiscBtn").classList.toggle("active", sub === "discovery");
}

// ==================== STATE SYNC (SEQUENTIAL NON-OVERLAPPING POLL) ====================
async function refreshState(forceHydrateCard = false) {
  if (pollInFlight && !forceHydrateCard) return;
  pollInFlight = true;
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
  let nextMs = 6000;
  try {
    const q = activeListingId ? `?listing_id=${encodeURIComponent(activeListingId)}` : "";
    const data = await api("/api/state" + q);
    appState = data;
    if (!activeListingId || !data.listings.some(x => x.id === activeListingId)) {
      activeListingId = data.active_listing_id;
    }
    saveUiPref("vl_listing_id", activeListingId);

    renderTopbar();
    renderDashboard();
    if (currentPage === "card" && (forceHydrateCard || !cardDirty)) {
      hydrateCardForm();
    }
    if (currentPage === "portals") renderPortalsTable();
    if (currentPage === "reports") renderReportsAndAccounts();
    if (currentPage === "errors") renderErrorsAndLogs();
    if (currentPage === "adapters") renderInspector();

    nextMs = data.live && data.live.running ? 900 : 6000;
  } catch (e) {
    console.error("State load error:", e);
  } finally {
    pollInFlight = false;
    pollTimer = setTimeout(() => refreshState(false), nextMs);
  }
}

function renderTopbar() {
  const listings = appState.listings || [];
  const sel = document.getElementById("listingSelect");
  const optsKey = listings.map(l => `${l.id}:${l.name}:${l.price}:${l.currency}`).join("|") + "::" + activeListingId;
  if (optsKey !== lastListingOptsKey && document.activeElement !== sel) {
    lastListingOptsKey = optsKey;
    sel.innerHTML = listings.map(l =>
      `<option value="${esc(l.id)}" ${l.id === activeListingId ? "selected" : ""}>${esc(l.name)} (${Number(l.price).toLocaleString("ru-RU")} ${esc(l.currency)})</option>`
    ).join("");
  }

  const live = appState.live || {};
  const heroBtn = document.getElementById("heroRunBtn");
  const statusPill = document.getElementById("liveStatusPill");
  if (live.running) {
    heroBtn.textContent = "Остановить агента";
    heroBtn.classList.add("running");
    statusPill.innerHTML = `<span class="dot pulse"></span> Работает (${live.processed}/${live.total})`;
    statusPill.className = "pill solid";
  } else {
    heroBtn.textContent = "Запустить агента";
    heroBtn.classList.remove("running");
    statusPill.className = "pill hidden";
  }

  const cdp = appState.cdp || {};
  const cdpBadge = document.getElementById("cdpBadge");
  const cdpHint = document.getElementById("cdpHint");
  const cdpBtn = document.getElementById("cdpLaunchBtn");
  const sCdpBtn = document.getElementById("sCdpLaunchBtn");

  if (appState.is_cloud) {
    cdpBadge.textContent = "Облако";
    cdpBadge.className = "tag solid";
    cdpHint.textContent = "Playwright Chromium работает автономно на сервере.";
    if (cdpBtn) cdpBtn.classList.add("hidden");
    if (sCdpBtn) sCdpBtn.classList.add("hidden");
  } else if (cdp.connected) {
    cdpBadge.textContent = "Подключено";
    cdpBadge.className = "tag solid";
    cdpHint.textContent = `${cdp.browser || "Chrome"} • Вкладок: ${cdp.tabs_count || 0}`;
    if (cdpBtn) cdpBtn.classList.remove("hidden");
    if (sCdpBtn) sCdpBtn.classList.remove("hidden");
  } else {
    cdpBadge.textContent = "Оффлайн";
    cdpBadge.className = "tag dashed";
    cdpHint.textContent = "Откройте Chrome CDP для работы в одном видимом окне.";
    if (cdpBtn) cdpBtn.classList.remove("hidden");
    if (sCdpBtn) sCdpBtn.classList.remove("hidden");
  }
}

// ==================== DASHBOARD ====================
function renderDashboard() {
  const portals = appState.portals || [];
  const pubs = appState.publications || {};

  let published = 0, moderation = 0, ownerAction = 0, errors = 0;
  portals.forEach(p => {
    const st = pubs[p.id]?.status;
    if (st === "published") published++;
    else if (st === "moderation") moderation++;
    else if (st === "owner_action") ownerAction++;
    else if (st === "error") errors++;
  });

  document.getElementById("stTotal").textContent = portals.length;
  document.getElementById("stPublished").textContent = published;
  document.getElementById("stModeration").textContent = moderation;
  document.getElementById("stIssues").textContent = ownerAction + errors;
  document.getElementById("stIssuesSub").textContent = `Владелец: ${ownerAction} • Ошибки: ${errors}`;

  const liveRaw = appState.live || {};
  const liveMatches = liveRaw.running || !liveRaw.listing_id || liveRaw.listing_id === activeListingId;
  const live = liveMatches ? liveRaw : {
    running: false, current_portal: "", current_step: -1,
    current_step_text: "Готов к запуску для выбранного объекта.",
    processed: 0, total: portals.length, last_screenshot_url: "", last_ai_summary: "", last_filled_fields: []
  };

  const total = live.total || portals.length || 1;
  const processed = live.processed || 0;
  const pct = live.total ? Math.round((processed / total) * 100) : 0;
  document.getElementById("progressText").textContent = `Прогресс: ${processed} / ${live.total || portals.length} (${pct}%)`;
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("currentPortalText").textContent = live.current_portal || "Ожидание запуска";
  document.getElementById("liveStepText").textContent = live.current_step_text || "Состояние и скриншот сохраняются в SQLite даже после перезагрузки F5.";

  document.querySelectorAll("#pipelineSteps .step-card").forEach((el, idx) => {
    el.classList.remove("active", "done");
    if (live.current_step < 0) return;
    if (idx < live.current_step) el.classList.add("done");
    else if (idx === live.current_step) el.classList.add("active");
  });

  const shotBox = document.getElementById("liveScreenshotBox");
  const thoughtBox = document.getElementById("aiThoughtBox");
  const filled = live.last_filled_fields || [];
  document.getElementById("filledCountTag").textContent = `${filled.length} полей`;

  const shotUrl = live.last_screenshot_url ? safeUrl(live.last_screenshot_url) : "";
  if (shotUrl !== lastScreenshotRendered) {
    lastScreenshotRendered = shotUrl;
    if (shotUrl && shotUrl !== "#") {
      shotBox.innerHTML = `<img src="${esc(shotUrl)}" alt="Playwright Screenshot" onclick="openScreenshotModal(${jsAttr(shotUrl)})" />`;
    } else {
      shotBox.innerHTML = `<div class="muted">После запуска агента здесь появится реальный скриншот страницы из Playwright.</div>`;
    }
  }

  if (live.last_ai_summary) {
    thoughtBox.classList.remove("hidden");
    thoughtBox.innerHTML = `<strong>Анализ агента:</strong> ${esc(live.last_ai_summary)}` +
      (filled.length ? `<div class="muted" style="margin-top:4px;">Заполнено: ${esc(filled.join(", "))}</div>` : "");
  } else {
    thoughtBox.classList.add("hidden");
  }

  const logs = (appState.logs || []).slice(0, 25);
  document.getElementById("miniLogsBody").innerHTML = logs.length
    ? logs.map(l => `<tr><td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td><td><strong>${esc(l.portal_name)}</strong></td><td>${esc(l.message)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="muted">Лог пуст</td></tr>`;

  document.getElementById("dashboardResultsBody").innerHTML = portals.map((p, idx) => {
    const pub = pubs[p.id];
    const sb = statusBadge(pub?.status);
    const pubHref = pub?.listing_url ? safeUrl(pub.listing_url) : "";
    const resCell = pub
      ? `<div><strong>${esc(pub.confirmation_id || "—")}</strong> ${pubHref && pubHref !== "#" ? `<a href="${esc(pubHref)}" target="_blank" rel="noopener">↗</a>` : ""}</div>
         <div class="muted">${esc(pub.note || "")}</div>`
      : `<span class="muted">Ещё не запускалось</span>`;
    return `
      <tr>
        <td><strong>${idx + 1}</strong></td>
        <td><strong>${esc(p.name)}</strong><div class="muted">${esc(p.cost)}</div></td>
        <td>${esc(p.country)}</td>
        <td><span class="tag">${esc(p.method)}</span></td>
        <td><span class="${sb.cls}">${esc(sb.label)}</span></td>
        <td>${resCell}</td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(p.id)})" title="Запустить на этой площадке">▶</button>
            ${pub?.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal(${jsAttr(safeUrl(pub.screenshot_path))})" title="Скриншот">Фото</button>` : ""}
            ${p.replacement_id ? `<button class="btn btn-ghost btn-sm" onclick="replacePortal(${jsAttr(p.id)})" title="Заменить на ${esc(p.replacement_name)}">⇄</button>` : ""}
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

// ==================== AGENT EXECUTION ====================
async function startOrStopAgent() {
  if (appState?.live?.running) {
    await api("/api/runs/stop", { method: "POST" });
    showToast("Отправлен сигнал остановки");
    refreshState();
    return;
  }
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: [], force_retry: false, use_sandbox_urls: useSandbox }),
    });
    showToast(useSandbox ? "Запущен реальный Playwright по 30 формам-песочнице" : "Запущен реальный Playwright / XML по реестру");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function runDeduplication() {
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: [], force_retry: false, use_sandbox_urls: useSandbox }),
    });
    showToast("Повторный запуск: уже поданные площадки будут пропущены");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function retryErrorsOnly() {
  const pubs = appState.publications || {};
  const ids = (appState.portals || []).filter(p => pubs[p.id]?.status === "error").map(p => p.id);
  if (!ids.length) return showToast("Нет площадок со статусом «Ошибка»");
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: ids, force_retry: true, use_sandbox_urls: useSandbox }),
    });
    showToast(`Перезапуск площадок с ошибками (${ids.length})`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function runSinglePortal(portalId) {
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  switchPage("dashboard");
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: [portalId], force_retry: true, use_sandbox_urls: useSandbox }),
    });
    showToast("Запущена одиночная площадка в Playwright");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function resolveOwnerActions() {
  try {
    const res = await api(`/api/runs/resolve-owner?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
    showToast(res.confirmed ? `Подтверждено площадок: ${res.confirmed}` : "Нет ожидающих действий владельца");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function replacePortal(portalId) {
  try {
    const res = await api(`/api/portals/${encodeURIComponent(portalId)}/replace`, { method: "POST" });
    showToast(`Заменена на ${res.portal.name}`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function replaceAllRestricted() {
  try {
    const res = await api("/api/portals/replace-all", { method: "POST" });
    showToast(res.replaced ? `Заменено площадок: ${res.replaced}` : "Все замены уже применены");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function resetStatuses() {
  try {
    await api(`/api/runs/reset?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
    lastScreenshotRendered = "";
    showToast("Статусы сброшены");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function launchChromeCDP() {
  try {
    const res = await api("/api/cdp/launch", { method: "POST" });
    showToast(res.ok ? res.message : res.error);
    setTimeout(refreshState, 1600);
  } catch (e) { showToast(e.message); }
}

// ==================== CARD & CONTENT STUDIO ====================
function selectListing(id) {
  activeListingId = id;
  saveUiPref("vl_listing_id", id);
  setCardDirty(false);
  refreshState(true).then(() => { if (currentPage === "card") loadMarketingKit(); });
}

async function createRandomSpainDemo() {
  try {
    const res = await api("/api/listings/random-spain", { method: "POST" });
    activeListingId = res.listing.id;
    saveUiPref("vl_listing_id", activeListingId);
    setCardDirty(false);
    await refreshState(true);
    switchPage("card");
    loadMarketingKit();
    showToast(`Создана демо-квартира: ${res.listing.name} (+ 3 фото)`);
  } catch (e) { showToast(e.message); }
}

async function createNewListing() {
  const newItem = {
    id: "item-" + Date.now().toString(36),
    item_type: "product",
    name: "Новый товар / объект",
    price: 150,
    currency: "EUR",
    country: "Europe",
    city: "Barcelona",
    province: "Catalonia",
    district: "",
    postal_code: "08001",
    category_hint: "General > For Sale",
    condition: "Новый",
    specs: { "Бренд": "Custom", "Доставка": "ЕС и мир" },
    contact_name: "Владелец",
    seller_type: "private",
    phone: "+34 600 000 000",
    email: "owner@example.com",
    paid_approved: false,
    paid_budget_eur: 0,
    photos: [],
    texts: {},
  };
  const res = await api("/api/listings", { method: "POST", body: JSON.stringify(newItem) });
  activeListingId = res.listing.id;
  saveUiPref("vl_listing_id", activeListingId);
  setCardDirty(false);
  await refreshState(true);
  switchPage("card");
  showToast("Создана новая карточка");
}

async function deleteActiveListing() {
  if (!confirm("Удалить текущую карточку?")) return;
  try {
    await api(`/api/listings/${encodeURIComponent(activeListingId)}`, { method: "DELETE" });
    activeListingId = "";
    setCardDirty(false);
    await refreshState(true);
    showToast("Карточка удалена");
  } catch (e) { showToast(e.message); }
}

function hydrateCardForm() {
  const item = getActiveListing();
  if (!item) return;
  document.getElementById("cardFingerprintTag").textContent = "Ключ: " + item.fingerprint;
  document.getElementById("cItemType").value = item.item_type || "real_estate";
  document.getElementById("cCondition").value = item.condition || "";
  document.getElementById("cName").value = item.name || "";
  document.getElementById("cPrice").value = item.price || 0;
  document.getElementById("cCurrency").value = item.currency || "EUR";
  document.getElementById("cCountry").value = item.country || "";
  document.getElementById("cCity").value = item.city || "";
  document.getElementById("cProvince").value = item.province || "";
  document.getElementById("cPostal").value = item.postal_code || "";
  document.getElementById("cDistrict").value = item.district || "";
  document.getElementById("cCategoryHint").value = item.category_hint || "";
  document.getElementById("cContactName").value = item.contact_name || "";
  document.getElementById("cSellerType").value = item.seller_type || "private";
  document.getElementById("cPhone").value = item.phone || "";
  document.getElementById("cEmail").value = item.email || "";
  document.getElementById("cPaidApproved").checked = !!item.paid_approved;
  document.getElementById("cPaidBudget").value = item.paid_budget_eur || 0;

  draftTexts = JSON.parse(JSON.stringify(item.texts || {}));
  draftSpecs = Object.entries(item.specs || {}).map(([k, v]) => ({ k, v: String(v) }));
  renderSpecsRows();
  renderPhotos(item);
  switchCardLang(activeCardLang, true);
  setCardDirty(false);
}

function renderSpecsRows() {
  const box = document.getElementById("specsContainer");
  box.innerHTML = draftSpecs.map((row, idx) => `
    <div class="spec-row">
      <input type="text" value="${esc(row.k)}" placeholder="Параметр" oninput="draftSpecs[${idx}].k=this.value;setCardDirty(true);" />
      <input type="text" value="${esc(row.v)}" placeholder="Значение" oninput="draftSpecs[${idx}].v=this.value;setCardDirty(true);" />
      <button class="btn btn-ghost btn-sm" style="padding:0;" onclick="removeSpecRow(${idx})">✕</button>
    </div>
  `).join("");
}

function addSpecRow() { draftSpecs.push({ k: "", v: "" }); setCardDirty(true); renderSpecsRows(); }
function removeSpecRow(idx) { draftSpecs.splice(idx, 1); setCardDirty(true); renderSpecsRows(); }

function switchCardLang(lang, silent = false) {
  activeCardLang = lang;
  if (!silent) saveUiPref("vl_card_lang", lang);
  document.querySelectorAll("#page-card .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.lang === lang));
  document.getElementById("cardLangLbl").textContent = lang.toUpperCase();
  document.getElementById("cardLangLbl2").textContent = lang.toUpperCase();
  const block = draftTexts[lang] || { title: "", description: "" };
  document.getElementById("cTitleLang").value = block.title || "";
  document.getElementById("cDescLang").value = block.description || "";
}

function syncCurrentLangDraft() {
  setCardDirty(true);
  draftTexts[activeCardLang] = {
    title: document.getElementById("cTitleLang").value,
    description: document.getElementById("cDescLang").value,
  };
}

function renderPhotos(item) {
  const photos = item.photos || [];
  document.getElementById("photoCountTag").textContent = `${photos.length} фото`;
  document.getElementById("photoGrid").innerHTML = photos.map(ph => `
    <div class="photo-tile">
      <img src="${esc(safeUrl(ph.url))}" alt="${esc(ph.name)}" />
      <div class="photo-tile-foot">
        <span title="${esc(ph.name)}">${esc((ph.name || "").slice(0, 12))}</span>
        <button class="btn btn-ghost btn-sm" style="height:24px;padding:0 6px;" onclick="deletePhoto(${jsAttr(ph.filename)})">✕</button>
      </div>
    </div>
  `).join("");
}

async function uploadPhotos(event) {
  const files = Array.from(event.target.files || []);
  if (!files.length) return;
  const fd = new FormData();
  files.forEach(f => fd.append("files", f));
  try {
    const res = await api(`/api/listings/${encodeURIComponent(activeListingId)}/photos`, { method: "POST", body: fd });
    event.target.value = "";
    const cur = getActiveListing();
    if (cur && res.listing) { cur.photos = res.listing.photos; renderPhotos(cur); }
    refreshState(false);
    showToast(`Загружено фото: ${files.length}`);
  } catch (e) { showToast(e.message); }
}

async function deletePhoto(filename) {
  try {
    const res = await api(`/api/listings/${encodeURIComponent(activeListingId)}/photos/${encodeURIComponent(filename)}`, { method: "DELETE" });
    const cur = getActiveListing();
    if (cur && res.listing) { cur.photos = res.listing.photos; renderPhotos(cur); }
    refreshState(false);
    showToast("Фото удалено");
  } catch (e) { showToast(e.message); }
}

function collectListingPayload() {
  const current = getActiveListing() || { id: activeListingId, photos: [] };
  draftTexts[activeCardLang] = {
    title: document.getElementById("cTitleLang").value,
    description: document.getElementById("cDescLang").value,
  };
  const specsObj = {};
  draftSpecs.forEach(r => { if (r.k.trim()) specsObj[r.k.trim()] = r.v.trim(); });
  return {
    id: current.id,
    item_type: document.getElementById("cItemType").value,
    condition: document.getElementById("cCondition").value.trim(),
    name: document.getElementById("cName").value.trim() || "Объявление",
    price: Number(document.getElementById("cPrice").value) || 0,
    currency: document.getElementById("cCurrency").value,
    country: document.getElementById("cCountry").value.trim(),
    city: document.getElementById("cCity").value.trim(),
    province: document.getElementById("cProvince").value.trim(),
    postal_code: document.getElementById("cPostal").value.trim(),
    district: document.getElementById("cDistrict").value.trim(),
    category_hint: document.getElementById("cCategoryHint").value.trim(),
    contact_name: document.getElementById("cContactName").value.trim(),
    seller_type: document.getElementById("cSellerType").value,
    phone: document.getElementById("cPhone").value.trim(),
    email: document.getElementById("cEmail").value.trim(),
    paid_approved: document.getElementById("cPaidApproved").checked,
    paid_budget_eur: Number(document.getElementById("cPaidBudget").value) || 0,
    specs: specsObj,
    texts: draftTexts,
    photos: current.photos || [],
  };
}

async function saveListingForm(silent = false) {
  const payload = collectListingPayload();
  await api("/api/listings", { method: "POST", body: JSON.stringify(payload) });
  setCardDirty(false);
  await refreshState(true);
  loadMarketingKit();
  if (!silent) showToast("Карточка сохранена в базе");
}

async function saveAndLaunch() {
  await saveListingForm(true);
  switchPage("dashboard");
  startOrStopAgent();
}

async function aiTranslateListing() {
  await saveListingForm(true);
  await api(`/api/listings/${encodeURIComponent(activeListingId)}/translate`, { method: "POST" });
  await refreshState(true);
  showToast("Созданы продающие тексты на 5 языках");
}

async function loadMarketingKit() {
  if (!activeListingId) return;
  try {
    const res = await api(`/api/listings/${encodeURIComponent(activeListingId)}/marketing-kit`);
    const kit = res.kit;
    window.__lastKit = kit;
    const box = document.getElementById("marketingKitBox");
    box.innerHTML = `
      <div class="card" style="padding:14px;background:var(--bg);">
        <div class="card-head" style="margin-bottom:8px;">
          <h3>WhatsApp агентствам (ES)</h3>
          <button class="btn btn-ghost btn-sm" onclick="copyText(window.__lastKit.whatsapp_es)">Копировать</button>
        </div>
        <div class="code-box" style="max-height:150px;">${esc(kit.whatsapp_es)}</div>
        <div class="card-head" style="margin:12px 0 8px;">
          <h3>Пост в группы Facebook</h3>
          <button class="btn btn-ghost btn-sm" onclick="copyText(window.__lastKit.facebook_post)">Копировать</button>
        </div>
        <div class="code-box" style="max-height:160px;">${esc(kit.facebook_post)}</div>
      </div>
      <div class="card" style="padding:14px;background:var(--bg);">
        <h3 style="margin-bottom:10px;">3 сценария роликов (Reels / TikTok / Shorts)</h3>
        <ul class="arch-list">
          ${(kit.video_scripts || []).map((v, i) => `
            <li>
              <strong>${esc(v.title)}</strong>
              <div>${esc(v.hook)}</div>
              <div class="muted" style="margin-top:3px;">${esc(v.body)}</div>
              <div style="margin-top:4px;font-weight:600;color:var(--green-dark);">${esc(v.cta)}</div>
              <button class="btn btn-ghost btn-sm" style="margin-top:6px;" onclick="copyText(window.__lastKit.video_scripts[${i}].title + '\\n' + window.__lastKit.video_scripts[${i}].hook + '\\n' + window.__lastKit.video_scripts[${i}].body + '\\n' + window.__lastKit.video_scripts[${i}].cta)">Копировать сценарий</button>
            </li>
          `).join("")}
        </ul>
      </div>
    `;
  } catch {}
}

function copyText(t) {
  navigator.clipboard?.writeText(String(t || "")).then(() => showToast("Скопировано в буфер")).catch(() => showToast("Скопируйте вручную"));
}

// ==================== ACCOUNTS VAULT & MASTER REPORTS ====================
function renderReportsAndAccounts() {
  const portals = appState.portals || [];
  const pSel = document.getElementById("accPortalSelect");
  const curVal = pSel.value;
  const pKey = portals.map(p => `${p.id}:${p.name}`).join("|");
  if (pKey !== lastAccPortalOptsKey && document.activeElement !== pSel) {
    lastAccPortalOptsKey = pKey;
    pSel.innerHTML = `<option value="">Соцсеть / Без привязки к порталу</option>` +
      portals.map(p => `<option value="${esc(p.id)}" ${p.id === curVal ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  }

  const accs = appState.accounts || [];
  document.getElementById("accountsTableBody").innerHTML = accs.length ? accs.map(a => {
    const hb = healthBadge(a.health_status);
    return `
      <tr>
        <td><strong>${esc(a.platform_name)}</strong><div class="muted">${esc(a.login_identifier || "—")}</div></td>
        <td><span class="tag white">${esc(a.auth_type)}</span>${a.cookies_count ? `<div class="muted">${a.cookies_count} cookies</div>` : ""}</td>
        <td><span class="${hb.cls}">${esc(hb.label)}</span><div class="muted">${esc(a.restrictions_note || "")}</div></td>
        <td class="muted">${formatTs(a.last_checked_ts)}</td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="cycleAccountHealth(${jsAttr(a.id)})" title="Обновить статус проверки">Статус</button>
            <button class="btn btn-ghost btn-sm" onclick="deleteAccount(${jsAttr(a.id)})" title="Удалить">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") : `<tr><td colspan="5" class="muted">Нет подключённых аккаунтов. Добавьте свой реальный аккаунт, Cookies JSON или API-токен в форме слева.</td></tr>`;

  const reps = appState.interim_reports || [];
  document.getElementById("reportsTableBody").innerHTML = reps.map(r => `
    <tr>
      <td class="muted" style="white-space:nowrap;">${formatTs(r.created_ts)}</td>
      <td><strong>${esc(r.report_label)}</strong><div class="muted">${esc(r.done_summary.slice(0, 90))}</div></td>
      <td>${esc(r.result_summary)}</td>
      <td><button class="btn btn-ghost btn-sm" onclick="deleteReport(${r.id})">✕</button></td>
    </tr>
  `).join("");

  renderChannelTable();
}

async function saveAccount() {
  try {
    await api("/api/accounts", {
      method: "POST",
      body: JSON.stringify({
        platform_name: document.getElementById("accName").value.trim() || "Подключённый аккаунт",
        portal_id: document.getElementById("accPortalSelect").value,
        category: document.getElementById("accPortalSelect").value ? "portal" : "social",
        auth_type: document.getElementById("accAuthType").value,
        login_identifier: document.getElementById("accIdent").value.trim(),
        health_status: document.getElementById("accHealth").value,
        api_token: document.getElementById("accToken").value.trim(),
        cookies: document.getElementById("accCookies").value.trim(),
        restrictions_note: document.getElementById("accNote").value.trim(),
      }),
    });
    document.getElementById("accName").value = "";
    document.getElementById("accCookies").value = "";
    document.getElementById("accToken").value = "";
    showToast("Аккаунт / сессия подключены");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function cycleAccountHealth(id) {
  const acc = (appState.accounts || []).find(a => a.id === id);
  if (!acc) return;
  const order = ["active", "limited", "warning", "banned", "needs_login"];
  const notes = {
    active: "Аккаунт проверен, ограничений показов нет",
    limited: "Обнаружено ограничение показов / рекомендаций",
    warning: "Предупреждение площадки — автоматизация на паузе",
    banned: "Аккаунт заблокирован — автоматизация остановлена",
    needs_login: "Требуется вход / обновление сессии",
  };
  const next = order[(order.indexOf(acc.health_status) + 1) % order.length];
  try {
    await api("/api/accounts", {
      method: "POST",
      body: JSON.stringify(Object.assign({}, acc, { health_status: next, restrictions_note: notes[next] })),
    });
    showToast(`${acc.platform_name} → ${healthBadge(next).label}`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function deleteAccount(id) {
  await api(`/api/accounts/${encodeURIComponent(id)}`, { method: "DELETE" });
  showToast("Аккаунт удалён");
  refreshState();
}

async function saveInterimReport() {
  const label = document.getElementById("repLabel").value.trim() || `Отчёт (${new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })})`;
  const done = document.getElementById("repDone").value.trim();
  const result = document.getElementById("repResult").value.trim();
  const prog = document.getElementById("repProg").value.trim();
  const url = document.getElementById("repUrl").value.trim();
  if (!done) return showToast("Опишите, что сделано за период");
  await api("/api/reports", {
    method: "POST",
    body: JSON.stringify({ report_label: label, done_summary: done, result_summary: result, in_progress: prog, sheet_url: url }),
  });
  document.getElementById("repDone").value = "";
  showToast("Промежуточный отчёт сохранён в таблицу");
  refreshState();
}

async function deleteReport(id) {
  await api(`/api/reports/${id}`, { method: "DELETE" });
  refreshState();
}

function copyLatestReportText() {
  const latest = (appState.interim_reports || [])[0];
  if (!latest) return showToast("Нет сохранённых отчётов");
  const txt = `Промежуточный отчёт (${latest.report_label})\n• Сделано: ${latest.done_summary}\n• Результат: ${latest.result_summary}\n• В работе: ${latest.in_progress}` + (latest.sheet_url ? `\n• Актуальная таблица: ${latest.sheet_url}` : "");
  copyText(txt);
}

function renderChannelTable() {
  const ch = document.getElementById("chSelect")?.value || "whatsapp";
  const items = (appState.channel_items || []).filter(x => x.channel === ch);
  document.getElementById("channelsTableBody").innerHTML = items.map(x => `
    <tr>
      <td><strong>${esc(x.title)}</strong><div class="muted">${esc(x.contact_or_url)}</div></td>
      <td><span class="tag white">${esc(x.status)}</span><div class="muted">${esc(x.action_dt)}</div></td>
      <td><div>${esc(x.response_or_metrics)}</div><div class="muted">${esc(x.reason_or_note)}</div></td>
      <td><button class="btn btn-ghost btn-sm" onclick="deleteChannelItem(${x.id})">✕</button></td>
    </tr>
  `).join("") || `<tr><td colspan="4" class="muted">Записей пока нет</td></tr>`;
}

async function saveChannelItem() {
  const title = document.getElementById("chTitle").value.trim();
  if (!title) return showToast("Укажите название");
  await api("/api/channels", {
    method: "POST",
    body: JSON.stringify({
      channel: document.getElementById("chSelect").value,
      title,
      contact_or_url: document.getElementById("chContact").value.trim(),
      status: document.getElementById("chStatus").value.trim() || "В работе",
      response_or_metrics: document.getElementById("chMetrics").value.trim(),
      reason_or_note: document.getElementById("chNote").value.trim(),
    }),
  });
  document.getElementById("chTitle").value = "";
  document.getElementById("chContact").value = "";
  showToast("Строка добавлена в Master Excel");
  refreshState();
}

async function deleteChannelItem(id) {
  await api(`/api/channels/${id}`, { method: "DELETE" });
  refreshState();
}

// ==================== PORTALS & DISCOVERY ====================
function renderPortalsTable() {
  const portals = appState.portals || [];
  const pubs = appState.publications || {};
  document.getElementById("regCountLbl").textContent = portals.length;

  const q = (document.getElementById("fSearch")?.value || "").toLowerCase();
  const reg = document.getElementById("fRegion")?.value || "all";
  const cat = document.getElementById("fCategory")?.value || "all";
  const st = document.getElementById("fStatus")?.value || "all";

  const filtered = portals.filter(p => {
    const pSt = pubs[p.id]?.status || "pending";
    if (q && !(p.name + " " + p.country + " " + p.submit_url + " " + p.method).toLowerCase().includes(q)) return false;
    if (reg === "Испания" && p.region_group !== "Испания") return false;
    if (reg === "Европа" && p.region_group !== "Европа") return false;
    if (reg === "other" && (p.region_group === "Испания" || p.region_group === "Европа")) return false;
    if (cat !== "all" && p.category !== cat) return false;
    if (st !== "all" && pSt !== st) return false;
    return true;
  });

  document.getElementById("portalsTableBody").innerHTML = filtered.map((p, idx) => {
    const pub = pubs[p.id];
    const sb = statusBadge(pub?.status);
    const pUrl = safeUrl(p.submit_url);
    return `
      <tr>
        <td><strong>${idx + 1}</strong></td>
        <td>
          <strong>${esc(p.name)}</strong><br/>
          <a href="${esc(pUrl)}" target="_blank" rel="noopener" style="font-size:11px;">${esc(p.submit_url.replace(/^https?:\/\//, "").slice(0, 32))} ↗</a>
        </td>
        <td>
          <div style="font-weight:700;">${esc(p.country)} · <span style="color:var(--green-dark);">${esc(p.cost)}</span></div>
          <div class="muted">${esc(p.category)} — ${esc(p.terms)}</div>
        </td>
        <td><span class="tag white">${esc(p.method)}</span><div class="muted">${esc((p.lang || "es").toUpperCase())}</div></td>
        <td>
          <div class="muted">${esc(p.limitation || "Без ограничений")}</div>
          ${p.replacement_name ? `<button class="btn btn-ghost btn-sm" style="margin-top:4px;" onclick="replacePortal(${jsAttr(p.id)})">⇄ ${esc(p.replacement_name)}</button>` : ""}
        </td>
        <td><span class="${sb.cls}">${esc(sb.label)}</span></td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(p.id)})" title="Запустить">▶</button>
            <button class="btn btn-ghost btn-sm" onclick="deletePortal(${jsAttr(p.id)})" title="Удалить">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="7" class="muted">Площадки по фильтру не найдены</td></tr>`;
}

async function deletePortal(pid) {
  await api(`/api/portals/${encodeURIComponent(pid)}`, { method: "DELETE" });
  showToast("Площадка удалена из реестра");
  refreshState();
}

let lastDiscovered = [];
async function runDiscovery() {
  const btn = document.getElementById("discRunBtn");
  btn.disabled = true;
  btn.textContent = "Поиск...";
  try {
    const res = await api("/api/discovery", {
      method: "POST",
      body: JSON.stringify({
        query: document.getElementById("discQuery").value,
        countries: document.getElementById("discCountries").value,
        exclusions: document.getElementById("discExclusions").value,
        probe_live: document.getElementById("discProbe").checked,
      }),
    });
    lastDiscovered = res.candidates || [];
    document.getElementById("discoveryResultsBody").innerHTML = lastDiscovered.map((c, idx) => `
      <tr>
        <td><strong>${esc(c.name)}</strong><br/><a href="${esc(c.submit_url)}" target="_blank" rel="noopener" style="font-size:11.5px;">${esc(c.submit_url)} ↗</a></td>
        <td>${esc(c.country)}<br/><span class="tag">${esc(c.category)}</span></td>
        <td><strong>${esc(c.cost)}</strong><div class="muted">${esc(c.terms)}</div></td>
        <td><span class="tag white">${esc(c.source || "Каталог")}</span>${c.http_status !== undefined ? `<div class="muted">HTTP: ${c.http_status || "timeout"}</div>` : ""}</td>
        <td><button class="btn btn-sm" onclick="approveDiscovered(${idx})">+ В реестр</button></td>
      </tr>
    `).join("") || `<tr><td colspan="5" class="muted">Новых площадок не найдено</td></tr>`;
    showToast(`Найдено кандидатов: ${lastDiscovered.length}`);
  } catch (e) { showToast(e.message); }
  finally { btn.disabled = false; btn.textContent = "Найти площадки"; }
}

async function approveDiscovered(idx) {
  const item = lastDiscovered[idx];
  if (!item) return;
  try {
    await api("/api/portals", { method: "POST", body: JSON.stringify(item) });
    showToast(`Добавлено в реестр: ${item.name}`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

// ==================== ERRORS & LOGS ====================
function renderErrorsAndLogs() {
  const errs = appState.errors || [];
  const box = document.getElementById("errorsList");
  box.innerHTML = errs.length ? errs.map(e => `
    <div class="error-item">
      <div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
          <strong>${esc(e.portal_name)}</strong>
          <span class="tag ${e.resolved ? "solid" : "white"}">${esc(e.error_code)}</span>
          <span class="muted">${formatTs(e.created_ts)}</span>
        </div>
        <div style="font-size:13px;">${esc(e.message)}</div>
        <div class="muted" style="margin-top:4px;">URL: ${esc(e.page_url || "—")} ${e.dom_hints ? "• " + esc(e.dom_hints) : ""}</div>
      </div>
      <div class="action-bar">
        ${e.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal(${jsAttr(safeUrl(e.screenshot_path))})">Скриншот</button>` : ""}
        <button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(e.portal_id)})">↻ Повторить</button>
        ${!e.resolved ? `<button class="btn btn-sm" onclick="markErrorResolved(${Number(e.id)})">✓ Решено</button>` : `<span class="tag solid">Решено</span>`}
      </div>
    </div>
  `).join("") : `<div class="muted">Ошибок пока нет.</div>`;

  const logs = appState.logs || [];
  document.getElementById("fullLogsBody").innerHTML = logs.map(l => `
    <tr><td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td><td><strong>${esc(l.portal_name)}</strong></td><td><span class="tag ${l.level === "error" ? "dashed" : "white"}">${esc(l.level)}</span></td><td>${esc(l.message)}</td></tr>
  `).join("") || `<tr><td colspan="4" class="muted">Журнал пуст</td></tr>`;
}

async function markErrorResolved(id) { await api(`/api/errors/${id}/resolve`, { method: "POST" }); refreshState(); }
async function clearErrors() { await api("/api/errors", { method: "DELETE" }); showToast("Журнал ошибок очищен"); refreshState(); }
async function clearLogs() { await api("/api/logs", { method: "DELETE" }); showToast("Логи очищены"); refreshState(); }

// ==================== ADAPTERS & EXPORTS ====================
function renderInspector() {
  const portals = appState.portals || [];
  const sel = document.getElementById("inspectorSelect");
  const prev = sel.value || portals[0]?.id;
  const iKey = portals.map(p => `${p.id}:${p.name}`).join("|");
  if (iKey !== lastInspectorOptsKey && document.activeElement !== sel) {
    lastInspectorOptsKey = iKey;
    sel.innerHTML = portals.map(p => `<option value="${esc(p.id)}" ${p.id === prev ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  }
  const p = portals.find(x => x.id === sel.value) || portals[0];
  if (!p) return;
  document.getElementById("inspectorBox").textContent = JSON.stringify({
    id: p.id, name: p.name, country: p.country, method: p.method,
    submit_url: p.submit_url, lang: p.lang, limitation: p.limitation,
    replacement: p.replacement_name, field_mapping: p.field_mapping,
  }, null, 2);
}

async function addCustomPortal() {
  const msg = document.getElementById("npStatusMsg");
  msg.textContent = "";
  let mapping = {};
  try { mapping = JSON.parse(document.getElementById("npMapping").value); }
  catch { msg.textContent = "Ошибка в JSON маппинга"; return; }
  try {
    const res = await api("/api/portals", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("npName").value.trim(),
        country: document.getElementById("npCountry").value.trim() || "Европа",
        category: document.getElementById("npCategory").value,
        method: document.getElementById("npMethod").value,
        submit_url: document.getElementById("npUrl").value.trim(),
        lang: document.getElementById("npLang").value,
        field_mapping: mapping,
      }),
    });
    document.getElementById("npName").value = "";
    document.getElementById("npUrl").value = "";
    showToast(`Площадка «${res.portal.name}» добавлена!`);
    refreshState();
  } catch (e) { msg.textContent = e.message; showToast(e.message); }
}

function exportMasterXlsx() { window.location.href = `/api/export/master_report.xlsx?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportCSV() { window.location.href = `/api/export/report.csv?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportJSON() { window.location.href = `/api/export/report.json?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportKyeroXML() { window.location.href = `/api/export/kyero.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportOpenImmoXML() { window.location.href = `/api/export/openimmo.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function downloadPlaywrightScript() {
  const pid = document.getElementById("inspectorSelect").value;
  window.location.href = `/api/export/playwright/${encodeURIComponent(pid)}.py?listing_id=${encodeURIComponent(activeListingId)}`;
}

// ==================== SETTINGS & BACKUP ====================
function hydrateSettings() {
  const s = appState?.settings || {};
  document.getElementById("sCdpUrl").value = s.cdp_url || "http://127.0.0.1:9222";
  document.getElementById("sTypingSpeed").value = s.typing_speed || "normal";
  document.getElementById("sBrowserMode").value = s.browser_mode || "cdp_or_visible";
  document.getElementById("sExcluded").value = s.excluded_keywords || "idealista,fotocasa";
  document.getElementById("sDryRun").checked = s.dry_run === "1";
  document.getElementById("sGeminiHint").textContent = s.gemini_api_key_set === "1"
    ? "Ключ сохранён на сервере."
    : "Ключ не задан — используется встроенный DOM-анализатор и Content Studio без API.";
}

async function saveSettings() {
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        cdp_url: document.getElementById("sCdpUrl").value.trim(),
        typing_speed: document.getElementById("sTypingSpeed").value,
        browser_mode: document.getElementById("sBrowserMode").value,
        excluded_keywords: document.getElementById("sExcluded").value.trim(),
        dry_run: document.getElementById("sDryRun").checked ? "1" : "0",
        gemini_api_key: document.getElementById("sGeminiKey").value.trim(),
      }),
    });
    document.getElementById("sGeminiKey").value = "";
    showToast("Настройки сохранены");
    await refreshState(false);
    hydrateSettings();
  } catch (e) { showToast(e.message); }
}

function downloadBackup() { window.location.href = "/api/backup/export"; }

async function restoreBackup(event) {
  const file = (event.target.files || [])[0];
  if (!file) return;
  try {
    const text = await file.text();
    const snap = JSON.parse(text);
    const res = await api("/api/backup/import", { method: "POST", body: JSON.stringify(snap) });
    showToast(`Восстановлено: объектов ${res.restored.listings}, публикаций ${res.restored.publications}`);
    refreshState(true);
  } catch (e) { showToast("Ошибка восстановления: " + e.message); }
  event.target.value = "";
}

// ==================== MODAL ====================
function openScreenshotModal(url) {
  document.getElementById("modalTitle").textContent = "Скриншот из Playwright";
  document.getElementById("modalBody").innerHTML = `<img src="${esc(url)}" style="width:100%;border-radius:10px;border:1px solid var(--green-border);" />`;
  document.getElementById("modalBackdrop").classList.remove("hidden");
}

function closeModal() { document.getElementById("modalBackdrop").classList.add("hidden"); }

// ==================== INIT (RESTORE SAVED PAGE & MODE ACROSS F5) ====================
document.addEventListener("DOMContentLoaded", () => {
  // Restore saved run mode
  const savedMode = localStorage.getItem("vl_run_mode");
  if (savedMode && document.getElementById("runTargetMode")) {
    document.getElementById("runTargetMode").value = savedMode;
  }
  const savedSub = localStorage.getItem("vl_portals_subtab");
  if (savedSub) switchPortalsSubTab(savedSub);

  // Disable browser address/autofill popups across all app inputs
  document.querySelectorAll("input, textarea").forEach(el => {
    if (!el.getAttribute("autocomplete")) el.setAttribute("autocomplete", "off");
  });

  // Protect ALL Card inputs from being overwritten by background polling
  const cardPage = document.getElementById("page-card");
  if (cardPage) {
    cardPage.addEventListener("input", () => setCardDirty(true));
    cardPage.addEventListener("change", () => setCardDirty(true));
  }

  // Drag & Drop for Photos
  const dz = document.getElementById("photoDropZone");
  if (dz) {
    dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", e => {
      e.preventDefault();
      dz.classList.remove("dragover");
      const files = Array.from(e.dataTransfer.files || []).filter(f => f.type.startsWith("image/"));
      if (files.length) uploadPhotos({ target: { files, value: "" } });
    });
  }

  switchPage(currentPage);
  refreshState(true).then(() => {
    if (currentPage === "card") loadMarketingKit();
    if (currentPage === "reports") renderReportsAndAccounts();
    if (currentPage === "settings") hydrateSettings();
  });
});
