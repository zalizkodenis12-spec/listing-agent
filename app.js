// VerdeList AI — Frontend Controller (Connected to Real FastAPI + Playwright + SQLite Backend)

if (window.Telegram && window.Telegram.WebApp) {
  window.Telegram.WebApp.ready();
  window.Telegram.WebApp.expand();
  try {
    window.Telegram.WebApp.setHeaderColor("#FFFFFF");
    window.Telegram.WebApp.setBackgroundColor("#F5FCF8");
  } catch {}
}

let appState = null;
let activeListingId = "";
let activeCardLang = "es";
let currentPage = "dashboard";
let pollTimer = null;
let cardDirty = false;
let draftTexts = {};
let draftSpecs = [];

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__vlToast);
  window.__vlToast = setTimeout(() => el.classList.remove("show"), 2800);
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

function formatTs(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function getActiveListing() {
  if (!appState || !appState.listings) return null;
  return appState.listings.find(x => x.id === activeListingId) || appState.listings[0] || null;
}

// ==================== NAVIGATION ====================
function switchPage(page) {
  currentPage = page;
  document.querySelectorAll(".page-view").forEach(el => el.classList.add("hidden"));
  const target = document.getElementById("page-" + page);
  if (target) target.classList.remove("hidden");

  document.querySelectorAll("#sideNav .nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  document.querySelectorAll("#mobileNav .mob-btn").forEach(b => b.classList.toggle("active", b.dataset.page === page));

  if (page === "card") hydrateCardForm();
  if (page === "portals") renderPortalsTable();
  if (page === "errors") renderErrorsAndLogs();
  if (page === "adapters") renderInspector();
  if (page === "settings") hydrateSettings();
}

function switchPortalsSubTab(sub) {
  document.getElementById("sub-registry").classList.toggle("hidden", sub !== "registry");
  document.getElementById("sub-discovery").classList.toggle("hidden", sub !== "discovery");
  document.getElementById("subTabRegBtn").classList.toggle("active", sub === "registry");
  document.getElementById("subTabDiscBtn").classList.toggle("active", sub === "discovery");
}

// ==================== STATE SYNC ====================
async function refreshState(forceHydrateCard = false) {
  try {
    const q = activeListingId ? `?listing_id=${encodeURIComponent(activeListingId)}` : "";
    const data = await api("/api/state" + q);
    appState = data;
    if (!activeListingId || !data.listings.some(x => x.id === activeListingId)) {
      activeListingId = data.active_listing_id;
    }
    renderTopbar();
    renderDashboard();
    if (currentPage === "card" && (forceHydrateCard || !cardDirty)) hydrateCardForm();
    if (currentPage === "portals") renderPortalsTable();
    if (currentPage === "errors") renderErrorsAndLogs();
    if (currentPage === "adapters") renderInspector();

    // Adaptive polling: fast (1s) while Playwright is actively running, slow (6s) when idle
    const desiredMs = data.live && data.live.running ? 900 : 6000;
    if (window.__pollMs !== desiredMs) {
      window.__pollMs = desiredMs;
      if (pollTimer) clearInterval(pollTimer);
      pollTimer = setInterval(() => refreshState(false), desiredMs);
    }
  } catch (e) {
    console.error("State load error:", e);
  }
}

function renderTopbar() {
  const listings = appState.listings || [];
  const sel = document.getElementById("listingSelect");
  sel.innerHTML = listings.map(l =>
    `<option value="${esc(l.id)}" ${l.id === activeListingId ? "selected" : ""}>${esc(l.name)} (${Number(l.price).toLocaleString("ru-RU")} ${esc(l.currency)})</option>`
  ).join("");

  const live = appState.live || {};
  const heroBtn = document.getElementById("heroRunBtn");
  const statusPill = document.getElementById("liveStatusPill");
  if (live.running) {
    heroBtn.textContent = "⏹ Остановить агента";
    heroBtn.classList.add("running");
    statusPill.innerHTML = `<span class="dot pulse"></span> Работает (${live.processed}/${live.total})`;
    statusPill.className = "pill solid";
  } else {
    heroBtn.textContent = `▶ Запустить (${(appState.portals || []).length})`;
    heroBtn.classList.remove("running");
    statusPill.innerHTML = `<span class="dot"></span> Готов`;
    statusPill.className = "pill";
  }

  document.getElementById("navPortalsCount").textContent = (appState.portals || []).length;
  const unresolvedErrors = (appState.errors || []).filter(e => !e.resolved).length;
  document.getElementById("navErrorsCount").textContent = unresolvedErrors;

  const cdp = appState.cdp || {};
  const cdpBadge = document.getElementById("cdpBadge");
  const cdpHint = document.getElementById("cdpHint");
  if (cdp.connected) {
    cdpBadge.textContent = "Подключено";
    cdpBadge.className = "tag solid";
    cdpHint.textContent = `${cdp.browser || "Chrome"} • Вкладок: ${cdp.tabs_count || 0}`;
  } else {
    cdpBadge.textContent = "Оффлайн";
    cdpBadge.className = "tag dashed";
    cdpHint.textContent = "Откройте Chrome CDP — увидите работу Playwright в одном окне.";
  }
}

// ==================== DASHBOARD ====================
function renderDashboard() {
  const portals = appState.portals || [];
  const pubs = appState.publications || {};
  const live = appState.live || {};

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

  const total = live.total || portals.length || 1;
  const processed = live.processed || 0;
  const pct = live.total ? Math.round((processed / total) * 100) : 0;
  document.getElementById("progressText").textContent = `Прогресс: ${processed} / ${live.total || portals.length} (${pct}%)`;
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("currentPortalText").textContent = live.current_portal || "Ожидание запуска";
  document.getElementById("liveStepText").textContent = live.current_step_text || "Нажмите «Запустить агента» для старта живого Playwright-цикла.";

  document.querySelectorAll("#pipelineSteps .step-card").forEach((el, idx) => {
    el.classList.remove("active", "done");
    if (live.current_step < 0) return;
    if (idx < live.current_step) el.classList.add("done");
    else if (idx === live.current_step) el.classList.add("active");
  });

  // Live screenshot & AI thoughts
  const shotBox = document.getElementById("liveScreenshotBox");
  const thoughtBox = document.getElementById("aiThoughtBox");
  const filled = live.last_filled_fields || [];
  document.getElementById("filledCountTag").textContent = `${filled.length} полей`;

  if (live.last_screenshot_url) {
    shotBox.innerHTML = `<img src="${esc(live.last_screenshot_url)}" alt="Playwright Screenshot" onclick="openScreenshotModal('${esc(live.last_screenshot_url)}')" />`;
  } else {
    shotBox.innerHTML = `<div class="muted">После запуска агента здесь появится реальный скриншот страницы из Playwright.</div>`;
  }

  if (live.last_ai_summary) {
    thoughtBox.classList.remove("hidden");
    thoughtBox.innerHTML = `<strong>Анализ агента:</strong> ${esc(live.last_ai_summary)}` +
      (filled.length ? `<div class="muted" style="margin-top:4px;">Заполнено: ${esc(filled.join(", "))}</div>` : "");
  } else {
    thoughtBox.classList.add("hidden");
  }

  // Mini logs
  const logs = (appState.logs || []).slice(0, 25);
  document.getElementById("miniLogsBody").innerHTML = logs.length
    ? logs.map(l => `<tr><td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td><td><strong>${esc(l.portal_name)}</strong></td><td>${esc(l.message)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="muted">Лог пуст</td></tr>`;

  // Results table
  document.getElementById("dashboardResultsBody").innerHTML = portals.map((p, idx) => {
    const pub = pubs[p.id];
    const sb = statusBadge(pub?.status);
    const resCell = pub
      ? `<div><strong>${esc(pub.confirmation_id || "—")}</strong> ${pub.listing_url ? `<a href="${esc(pub.listing_url)}" target="_blank" rel="noopener">↗</a>` : ""}</div>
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
          <div class="action-bar" style="gap:5px;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal('${esc(p.id)}')" title="Запустить на этой площадке">▶</button>
            ${pub?.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal('${esc(pub.screenshot_path)}')" title="Скриншот">Фото</button>` : ""}
            ${p.replacement_id ? `<button class="btn btn-ghost btn-sm" onclick="replacePortal('${esc(p.id)}')" title="Заменить на ${esc(p.replacement_name)}">⇄</button>` : ""}
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

// ==================== AGENT ACTIONS ====================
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
      body: JSON.stringify({
        listing_id: activeListingId,
        portal_ids: [],
        force_retry: false,
        use_sandbox_urls: useSandbox,
      }),
    });
    showToast(useSandbox ? "Запущен реальный Playwright по 30 формам-песочнице" : "Запущен реальный Playwright / XML по реестру");
    refreshState();
  } catch (e) {
    showToast(e.message);
  }
}

async function runDeduplication() {
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({
        listing_id: activeListingId,
        portal_ids: [],
        force_retry: false,
        use_sandbox_urls: useSandbox,
      }),
    });
    showToast("Повторный запуск: уже поданные площадки будут пропущены");
    refreshState();
  } catch (e) {
    showToast(e.message);
  }
}

async function retryErrorsOnly() {
  const pubs = appState.publications || {};
  const ids = (appState.portals || []).filter(p => !pubs[p.id] || pubs[p.id].status === "error").map(p => p.id);
  if (!ids.length) return showToast("Нет площадок с ошибками");
  const useSandbox = document.getElementById("runTargetMode").value === "sandbox";
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: ids, force_retry: true, use_sandbox_urls: useSandbox }),
    });
    showToast(`Перезапуск проблемных площадок (${ids.length})`);
    refreshState();
  } catch (e) {
    showToast(e.message);
  }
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
  } catch (e) {
    showToast(e.message);
  }
}

async function resolveOwnerActions() {
  const res = await api(`/api/runs/resolve-owner?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
  showToast(res.confirmed ? `Подтверждено площадок: ${res.confirmed}` : "Нет ожидающих действий владельца");
  refreshState();
}

async function replacePortal(portalId) {
  try {
    const res = await api(`/api/portals/${encodeURIComponent(portalId)}/replace`, { method: "POST" });
    showToast(`Заменена на ${res.portal.name}`);
    refreshState();
  } catch (e) {
    showToast(e.message);
  }
}

async function replaceAllRestricted() {
  const res = await api("/api/portals/replace-all", { method: "POST" });
  showToast(res.replaced ? `Заменено площадок: ${res.replaced}` : "Все замены уже применены");
  refreshState();
}

async function resetStatuses() {
  await api(`/api/runs/reset?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
  showToast("Статусы сброшены");
  refreshState();
}

async function launchChromeCDP() {
  try {
    const res = await api("/api/cdp/launch", { method: "POST" });
    showToast(res.ok ? res.message : res.error);
    setTimeout(refreshState, 1600);
  } catch (e) {
    showToast(e.message);
  }
}

// ==================== LISTING CARD PAGE ====================
function selectListing(id) {
  activeListingId = id;
  cardDirty = false;
  refreshState(true);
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
    texts: {
      es: { title: "Nuevo anuncio en venta", description: "Descripción detallada del artículo o vivienda." },
      en: { title: "New Listing for Sale", description: "Detailed description of your product or property." },
      de: { title: "Neues Angebot zum Verkauf", description: "Ausführliche Beschreibung." },
      fr: { title: "Nouvelle annonce à vendre", description: "Description détaillée." },
      ru: { title: "Новое объявление", description: "Подробное описание товара или объекта." },
    },
  };
  const res = await api("/api/listings", { method: "POST", body: JSON.stringify(newItem) });
  activeListingId = res.listing.id;
  cardDirty = false;
  await refreshState(true);
  switchPage("card");
  showToast("Создана новая карточка");
}

async function deleteActiveListing() {
  if (!confirm("Удалить текущую карточку?")) return;
  try {
    await api(`/api/listings/${encodeURIComponent(activeListingId)}`, { method: "DELETE" });
    activeListingId = "";
    cardDirty = false;
    await refreshState(true);
    showToast("Карточка удалена");
  } catch (e) {
    showToast(e.message);
  }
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
  switchCardLang(activeCardLang);
  cardDirty = false;
}

function renderSpecsRows() {
  const box = document.getElementById("specsContainer");
  box.innerHTML = draftSpecs.map((row, idx) => `
    <div class="spec-row">
      <input type="text" value="${esc(row.k)}" placeholder="Параметр (напр. Площадь)" oninput="draftSpecs[${idx}].k=this.value;cardDirty=true;" />
      <input type="text" value="${esc(row.v)}" placeholder="Значение" oninput="draftSpecs[${idx}].v=this.value;cardDirty=true;" />
      <button class="btn btn-ghost btn-sm" style="padding:0;" onclick="removeSpecRow(${idx})">✕</button>
    </div>
  `).join("");
}

function addSpecRow() {
  draftSpecs.push({ k: "", v: "" });
  cardDirty = true;
  renderSpecsRows();
}

function removeSpecRow(idx) {
  draftSpecs.splice(idx, 1);
  cardDirty = true;
  renderSpecsRows();
}

function switchCardLang(lang) {
  activeCardLang = lang;
  document.querySelectorAll("#page-card .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.lang === lang));
  document.getElementById("cardLangLbl").textContent = lang.toUpperCase();
  document.getElementById("cardLangLbl2").textContent = lang.toUpperCase();
  const block = draftTexts[lang] || { title: "", description: "" };
  document.getElementById("cTitleLang").value = block.title || "";
  document.getElementById("cDescLang").value = block.description || "";
}

function syncCurrentLangDraft() {
  cardDirty = true;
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
      <img src="${esc(ph.url)}" alt="${esc(ph.name)}" />
      <div class="photo-tile-foot">
        <span title="${esc(ph.name)}">${esc((ph.name || "").slice(0, 12))}</span>
        <button class="btn btn-ghost btn-sm" style="height:24px;padding:0 6px;" onclick="deletePhoto('${esc(ph.filename)}')">✕</button>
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
    await api(`/api/listings/${encodeURIComponent(activeListingId)}/photos`, { method: "POST", body: fd });
    event.target.value = "";
    await refreshState(true);
    showToast(`Загружено фото: ${files.length}`);
  } catch (e) {
    showToast(e.message);
  }
}

async function deletePhoto(filename) {
  await api(`/api/listings/${encodeURIComponent(activeListingId)}/photos/${encodeURIComponent(filename)}`, { method: "DELETE" });
  await refreshState(true);
  showToast("Фото удалено");
}

function collectListingPayload() {
  const current = getActiveListing() || { id: activeListingId, photos: [] };
  syncCurrentLangDraft();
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
  cardDirty = false;
  await refreshState(true);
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
  showToast("Тексты обновлены на всех 5 языках");
}

// ==================== PORTALS & CONTROLLED DISCOVERY ====================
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
    return `
      <tr>
        <td><strong>${idx + 1}</strong></td>
        <td>
          <strong>${esc(p.name)}</strong><br/>
          <a href="${esc(p.submit_url)}" target="_blank" rel="noopener" style="font-size:11px;">${esc(p.submit_url.replace(/^https?:\/\//, "").slice(0, 32))} ↗</a>
        </td>
        <td>
          <div style="font-weight:700;">${esc(p.country)} · <span style="color:var(--green-dark);">${esc(p.cost)}</span></div>
          <div class="muted">${esc(p.category)} — ${esc(p.terms)}</div>
        </td>
        <td><span class="tag white">${esc(p.method)}</span><div class="muted">${esc((p.lang || "es").toUpperCase())}</div></td>
        <td>
          <div class="muted">${esc(p.limitation || "Без ограничений")}</div>
          ${p.replacement_name ? `<button class="btn btn-ghost btn-sm" style="margin-top:4px;" onclick="replacePortal('${esc(p.id)}')">⇄ ${esc(p.replacement_name)}</button>` : ""}
        </td>
        <td><span class="${sb.cls}">${esc(sb.label)}</span></td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal('${esc(p.id)}')" title="Запустить">▶</button>
            <button class="btn btn-ghost btn-sm" onclick="deletePortal('${esc(p.id)}')" title="Удалить">✕</button>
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
        <td>
          <span class="tag white">${esc(c.source || "Каталог")}</span>
          ${c.http_status !== undefined ? `<div class="muted">HTTP: ${c.http_status || "timeout"}</div>` : ""}
        </td>
        <td><button class="btn btn-sm" onclick="approveDiscovered(${idx})">+ В реестр</button></td>
      </tr>
    `).join("") || `<tr><td colspan="5" class="muted">Новых площадок не найдено</td></tr>`;
    showToast(`Найдено кандидатов: ${lastDiscovered.length}`);
  } catch (e) {
    showToast(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Найти площадки";
  }
}

async function approveDiscovered(idx) {
  const item = lastDiscovered[idx];
  if (!item) return;
  try {
    await api("/api/portals", { method: "POST", body: JSON.stringify(item) });
    showToast(`Добавлено в реестр: ${item.name}`);
    await refreshState();
  } catch (e) {
    showToast(e.message);
  }
}

// ==================== DEDICATED ERRORS & LOGS ====================
function renderErrorsAndLogs() {
  const errs = appState.errors || [];
  const box = document.getElementById("errorsList");
  if (!errs.length) {
    box.innerHTML = `<div class="muted">Ошибок пока нет — все сбои валидации, CAPTCHA/вход или таймауты фиксируются здесь отдельно со скриншотами.</div>`;
  } else {
    box.innerHTML = errs.map(e => `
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
          ${e.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal('${esc(e.screenshot_path)}')">Скриншот</button>` : ""}
          <button class="btn btn-ghost btn-sm" onclick="runSinglePortal('${esc(e.portal_id)}')">↻ Повторить</button>
          ${!e.resolved ? `<button class="btn btn-sm" onclick="markErrorResolved(${e.id})">✓ Решено</button>` : `<span class="tag solid">Решено</span>`}
        </div>
      </div>
    `).join("");
  }

  const logs = appState.logs || [];
  document.getElementById("fullLogsBody").innerHTML = logs.map(l => `
    <tr>
      <td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td>
      <td><strong>${esc(l.portal_name)}</strong></td>
      <td><span class="tag ${l.level === "error" ? "dashed" : "white"}">${esc(l.level)}</span></td>
      <td>${esc(l.message)}</td>
    </tr>
  `).join("") || `<tr><td colspan="4" class="muted">Журнал пуст</td></tr>`;
}

async function markErrorResolved(id) {
  await api(`/api/errors/${id}/resolve`, { method: "POST" });
  refreshState();
}

async function clearErrors() {
  await api("/api/errors", { method: "DELETE" });
  showToast("Журнал ошибок очищен");
  refreshState();
}

async function clearLogs() {
  await api("/api/logs", { method: "DELETE" });
  showToast("Логи очищены");
  refreshState();
}

// ==================== ADAPTERS & EXPORTS ====================
function renderInspector() {
  const portals = appState.portals || [];
  const sel = document.getElementById("inspectorSelect");
  const prev = sel.value || portals[0]?.id;
  sel.innerHTML = portals.map(p => `<option value="${esc(p.id)}" ${p.id === prev ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  const p = portals.find(x => x.id === sel.value) || portals[0];
  if (!p) return;
  document.getElementById("inspectorBox").textContent = JSON.stringify({
    id: p.id,
    name: p.name,
    country: p.country,
    method: p.method,
    submit_url: p.submit_url,
    lang: p.lang,
    limitation: p.limitation,
    replacement: p.replacement_name,
    field_mapping: p.field_mapping,
  }, null, 2);
}

async function addCustomPortal() {
  const msg = document.getElementById("npStatusMsg");
  msg.textContent = "";
  let mapping = {};
  try {
    mapping = JSON.parse(document.getElementById("npMapping").value);
  } catch {
    msg.textContent = "Ошибка в JSON маппинга";
    return;
  }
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
  } catch (e) {
    msg.textContent = e.message;
    showToast(e.message);
  }
}

function exportCSV() { window.location.href = `/api/export/report.csv?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportJSON() { window.location.href = `/api/export/report.json?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportKyeroXML() { window.location.href = `/api/export/kyero.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportOpenImmoXML() { window.location.href = `/api/export/openimmo.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function downloadPlaywrightScript() {
  const pid = document.getElementById("inspectorSelect").value;
  window.location.href = `/api/export/playwright/${encodeURIComponent(pid)}.py?listing_id=${encodeURIComponent(activeListingId)}`;
}

// ==================== SETTINGS ====================
function hydrateSettings() {
  const s = appState?.settings || {};
  document.getElementById("sCdpUrl").value = s.cdp_url || "http://127.0.0.1:9222";
  document.getElementById("sTypingSpeed").value = s.typing_speed || "normal";
  document.getElementById("sBrowserMode").value = s.browser_mode || "cdp_or_visible";
  document.getElementById("sExcluded").value = s.excluded_keywords || "idealista,fotocasa";
  document.getElementById("sDryRun").checked = s.dry_run === "1";
  document.getElementById("sGeminiHint").textContent = s.gemini_api_key_set === "1"
    ? "Ключ сохранён на сервере (оставьте поле пустым, чтобы не перезаписывать)."
    : "Ключ не задан — агент использует встроенный DOM-анализатор без API.";
}

async function saveSettings() {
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
  refreshState();
}

// ==================== MODAL ====================
function openScreenshotModal(url) {
  document.getElementById("modalTitle").textContent = "Скриншот из Playwright";
  document.getElementById("modalBody").innerHTML = `<img src="${esc(url)}" style="width:100%;border-radius:10px;border:1px solid var(--green-border);" />`;
  document.getElementById("modalBackdrop").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modalBackdrop").classList.add("hidden");
}

// Drag & Drop for Photos
document.addEventListener("DOMContentLoaded", () => {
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
  refreshState(true);
});
