// VerdeList AI — Український інтерфейс і контролер (персистентність F5, захист полів, акаунти та звіти)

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
let activeCardLang = localStorage.getItem("vl_card_lang") || "uk";
let currentPage = localStorage.getItem("vl_page") || "dashboard";
let pollTimer = null;
let pollInFlight = false;
let stateReqSeq = 0;
let cardDirty = false;
let draftTexts = {};
let draftSpecs = [];
let lastListingOptsKey = "";
let lastScreenshotRendered = "";
let lastAccPortalOptsKey = "";
let lastInspectorOptsKey = "";

// Chrome Live Agent v2.0 Extension Bridge State
let extConnected = Boolean(document.documentElement.dataset.verdelistExtVersion);
let extVersion = document.documentElement.dataset.verdelistExtVersion || "";
let extRunning = false;
let extPauseInfo = null;
let extPingWaiters = [];

// Multi-select portals state (1, several, or all)
let selectedPortalIds = new Set();
let portalSelectionInitialized = false;
let lastAddedReportId = null;
let lastAddedChannelId = null;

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
    let detail = `Помилка HTTP ${resp.status}`;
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
    case "published": return { label: "Опубліковано", cls: "tag solid" };
    case "moderation": return { label: "На модерації", cls: "tag" };
    case "owner_action": return { label: "Дія власника", cls: "tag white" };
    case "error": return { label: "Помилка", cls: "tag dashed" };
    default: return { label: "Очікує", cls: "tag dashed" };
  }
}

function healthBadge(st) {
  switch (st) {
    case "active": return { label: "Активний", cls: "tag solid" };
    case "limited": return { label: "Обмеження", cls: "tag white" };
    case "warning": return { label: "Попередження", cls: "tag dashed" };
    case "banned": return { label: "Бан (Пауза)", cls: "tag dashed" };
    default: return { label: "Потрібен вхід", cls: "tag" };
  }
}

function authTypeLabel(t) {
  switch (t) {
    case "cookies_json": return "Cookies JSON";
    case "cdp_session": return "Chrome CDP";
    case "api_token": return "API / XML токен";
    case "playwright_session": return "Playwright сесія";
    default: return t || "Сесія";
  }
}

function logLevelLabel(lvl) {
  switch (lvl) {
    case "error": return "Помилка";
    case "warn": return "Увага";
    default: return "Інфо";
  }
}

function formatTs(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function getActiveListing() {
  if (!appState || !appState.listings) return null;
  return appState.listings.find(x => x.id === activeListingId) || appState.listings[0] || null;
}

// ==================== НАВІГАЦІЯ ====================
function switchPage(page) {
  const target = document.getElementById("page-" + page);
  if (!target) page = "dashboard";
  currentPage = page;
  saveUiPref("vl_page", page);

  document.querySelectorAll(".page-view").forEach(el => el.classList.add("hidden"));
  document.getElementById("page-" + page).classList.remove("hidden");

  document.querySelectorAll("#sideNav .nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  const mobPage = (page === "errors" || page === "adapters") ? "settings" : page;
  document.querySelectorAll("#mobileNav .mob-btn").forEach(b => b.classList.toggle("active", b.dataset.page === mobPage));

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

// ==================== СИНХРОНІЗАЦІЯ СТАНУ ====================
async function refreshState(forceHydrateCard = false) {
  if (pollInFlight && !forceHydrateCard) return;
  const reqId = ++stateReqSeq;
  pollInFlight = true;
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
  let nextMs = 6000;
  try {
    const q = activeListingId ? `?listing_id=${encodeURIComponent(activeListingId)}` : "";
    const data = await api("/api/state" + q);
    if (reqId !== stateReqSeq) return;
    appState = data;
    if (!activeListingId || !data.listings.some(x => x.id === activeListingId)) {
      activeListingId = data.active_listing_id;
    }
    saveUiPref("vl_listing_id", activeListingId);
    syncSelectedPortals(data.portals || []);

    renderTopbar();
    renderDashboard();
    if (currentPage === "card" && (forceHydrateCard || !cardDirty)) {
      hydrateCardForm();
    }
    if (currentPage === "portals") renderPortalsTable();
    if (currentPage === "reports") renderReportsAndAccounts();
    if (currentPage === "errors") renderErrorsAndLogs();
    if (currentPage === "adapters") renderInspector();
    if (currentPage === "settings") renderExtensionCardStatus();

    nextMs = (extRunning || (data.live && data.live.running)) ? 1200 : 6000;
  } catch (e) {
    console.error("Помилка завантаження стану:", e);
  } finally {
    pollInFlight = false;
    pollTimer = setTimeout(() => refreshState(false), nextMs);
  }
}

function syncSelectedPortals(portals) {
  const validIds = new Set(portals.map(p => p.id));
  if (!portalSelectionInitialized) {
    portalSelectionInitialized = true;
    const raw = localStorage.getItem("vl_selected_portals");
    if (raw === null) {
      selectedPortalIds = new Set(portals.map(p => p.id));
    } else {
      try {
        const arr = JSON.parse(raw);
        selectedPortalIds = new Set(Array.isArray(arr) ? arr.filter(id => validIds.has(id)) : []);
      } catch {
        selectedPortalIds = new Set(portals.map(p => p.id));
      }
    }
  } else {
    selectedPortalIds = new Set(Array.from(selectedPortalIds).filter(id => validIds.has(id)));
  }
}

function persistSelectedPortals() {
  saveUiPref("vl_selected_portals", JSON.stringify(Array.from(selectedPortalIds)));
}

function isSpainPortal(p) {
  return /іспан|испан|spain/i.test(`${p.region_group || ""} ${p.country || ""}`);
}

function isEuropePortal(p) {
  return /європ|европ|europe/i.test(`${p.region_group || ""}`);
}

function updateSelectionUi() {
  const portals = appState?.portals || [];
  const selCnt = selectedPortalIds.size;
  const total = portals.length;

  const dashBadge = document.getElementById("dashSelectedBadge");
  const regBadge = document.getElementById("regSelectedBadge");
  if (dashBadge) dashBadge.textContent = `Обрано: ${selCnt}`;
  if (regBadge) regBadge.textContent = `Обрано: ${selCnt}`;

  const dashBtn = document.getElementById("dashRunSelectedBtn");
  const regBtn = document.getElementById("regRunSelectedBtn");
  const isRunning = extRunning || Boolean(appState?.live?.running);
  const runLabel = isRunning ? "Зупинити" : (selCnt === 0 ? "Оберіть майданчики (0)" : `Запустити обрані (${selCnt})`);
  if (dashBtn) dashBtn.textContent = runLabel;
  if (regBtn) regBtn.textContent = runLabel;

  const heroBtn = document.getElementById("heroRunBtn");
  if (heroBtn && !isRunning) {
    if (selCnt === 0) heroBtn.textContent = "Оберіть майданчики (0)";
    else if (selCnt === total && total > 0) heroBtn.textContent = `Запустити всі (${total})`;
    else heroBtn.textContent = `Запустити обрані (${selCnt})`;
  }

  const dashAll = document.getElementById("dashSelectAllChk");
  if (dashAll) {
    dashAll.checked = total > 0 && selCnt === total;
    dashAll.indeterminate = selCnt > 0 && selCnt < total;
  }

  const regAll = document.getElementById("regSelectAllChk");
  if (regAll) {
    const visibleIds = getFilteredPortals().map(p => p.id);
    const visSel = visibleIds.filter(id => selectedPortalIds.has(id)).length;
    regAll.checked = visibleIds.length > 0 && visSel === visibleIds.length;
    regAll.indeterminate = visSel > 0 && visSel < visibleIds.length;
  }
}

function togglePortalSelection(portalId, checked) {
  if (checked) selectedPortalIds.add(portalId);
  else selectedPortalIds.delete(portalId);
  persistSelectedPortals();
  document.querySelectorAll(`.portal-select-chk[data-portal-id="${CSS.escape(portalId)}"]`).forEach(el => { el.checked = !!checked; });
  updateSelectionUi();
}

function toggleSelectAllVisible(scope, checked) {
  const list = scope === "registry" ? getFilteredPortals() : (appState?.portals || []);
  list.forEach(p => {
    if (checked) selectedPortalIds.add(p.id);
    else selectedPortalIds.delete(p.id);
  });
  persistSelectedPortals();
  renderDashboard();
  if (currentPage === "portals") renderPortalsTable();
  updateSelectionUi();
}

function selectPortalsPreset(preset) {
  const portals = appState?.portals || [];
  if (preset === "all") selectedPortalIds = new Set(portals.map(p => p.id));
  else if (preset === "none") selectedPortalIds = new Set();
  else if (preset === "free") selectedPortalIds = new Set(portals.filter(p => !p.is_paid).map(p => p.id));
  else if (preset === "spain") selectedPortalIds = new Set(portals.filter(isSpainPortal).map(p => p.id));
  persistSelectedPortals();
  renderDashboard();
  if (currentPage === "portals") renderPortalsTable();
  updateSelectionUi();
  showToast(`Обрано майданчиків: ${selectedPortalIds.size}`);
}

function launchSelectedFromPortals() {
  if (selectedPortalIds.size === 0) return showToast("Оберіть хоча б один майданчик галочкою");
  switchPage("dashboard");
  startOrStopAgent();
}

function renderExtensionCardStatus() {
  const badge = document.getElementById("extStatusBadge");
  const hint = document.getElementById("extStatusHint");
  if (badge && hint) {
    if (extConnected) {
      badge.textContent = `Підключено (v${extVersion || "2.0"})`;
      badge.className = "tag solid";
      hint.innerHTML = "<strong>Готово до роботи!</strong> Ваш Google Chrome напряму підключений до VerdeList AI. Коли ви натискаєте «Запустити обрані», розширення відкриває реальний сайт у вкладці Chrome на ваших очах, заповнює форму, прикріплює фото і робить справжній скріншот.";
    } else {
      badge.textContent = "Не підключено";
      badge.className = "tag dashed";
      hint.innerHTML = "<strong>Розширення не знайдено на цій сторінці.</strong> Встановіть або оновіть розширення <strong>VerdeList AI — Chrome Live Agent v2.0</strong> у <code>chrome://extensions</code> і натисніть F5.";
    }
  }
  const cdpBadge = document.getElementById("cdpBadge");
  const cdpHint = document.getElementById("cdpHint");
  const cdpBtn = document.getElementById("cdpLaunchBtn");
  if (cdpBadge && cdpHint && extConnected) {
    cdpBadge.textContent = `v${extVersion || "2.0"}`;
    cdpBadge.className = "tag solid";
    cdpHint.textContent = extRunning
      ? "Виконує розміщення у вашій вкладці Chrome наживо."
      : "Підключено до вашого Chrome (спить на 0% у простої).";
    if (cdpBtn) { cdpBtn.classList.remove("hidden"); cdpBtn.textContent = "Налаштування Chrome"; }
  }
}

function renderTopbar() {
  const listings = appState.listings || [];
  const sel = document.getElementById("listingSelect");
  const optsKey = listings.map(l => `${l.id}:${l.name}:${l.price}:${l.currency}`).join("|") + "::" + activeListingId;
  if (optsKey !== lastListingOptsKey && document.activeElement !== sel) {
    lastListingOptsKey = optsKey;
    sel.innerHTML = listings.map(l =>
      `<option value="${esc(l.id)}" ${l.id === activeListingId ? "selected" : ""}>${esc(l.name)} (${Number(l.price).toLocaleString("uk-UA")} ${esc(l.currency)})</option>`
    ).join("");
  }

  const live = appState.live || {};
  const isRunning = extRunning || Boolean(live.running);
  const heroBtn = document.getElementById("heroRunBtn");
  const statusPill = document.getElementById("liveStatusPill");
  if (isRunning) {
    heroBtn.textContent = "Зупинити агента";
    heroBtn.classList.add("running");
    statusPill.innerHTML = `<span class="dot pulse"></span> Працює (${live.processed || 0}/${live.total || selectedPortalIds.size || 1})`;
    statusPill.className = "pill solid";
  } else {
    heroBtn.classList.remove("running");
    statusPill.className = "pill hidden";
  }
  updateSelectionUi();

  const cdp = appState.cdp || {};
  const cdpBadge = document.getElementById("cdpBadge");
  const cdpHint = document.getElementById("cdpHint");
  const cdpBtn = document.getElementById("cdpLaunchBtn");

  if (extConnected) {
    cdpBadge.textContent = `v${extVersion || "2.0"}`;
    cdpBadge.className = "tag solid";
    cdpHint.textContent = extRunning
      ? "Виконує розміщення у вашій вкладці Chrome наживо."
      : "Підключено до вашого Chrome (спить на 0% у простої).";
    if (cdpBtn) { cdpBtn.classList.remove("hidden"); cdpBtn.textContent = "Налаштування Chrome"; }
  } else if (!appState.is_cloud && cdp.connected) {
    cdpBadge.textContent = "CDP ПК";
    cdpBadge.className = "tag solid";
    cdpHint.textContent = `${cdp.browser || "Chrome"} • Вкладок: ${cdp.tabs_count || 0}`;
    if (cdpBtn) { cdpBtn.classList.remove("hidden"); cdpBtn.textContent = "Перевірити розширення"; }
  } else {
    cdpBadge.textContent = "Офлайн";
    cdpBadge.className = "tag dashed";
    cdpHint.textContent = "Оновіть розширення Chrome v2.0 і перезавантажте сторінку (F5).";
    if (cdpBtn) { cdpBtn.classList.remove("hidden"); cdpBtn.textContent = "Підключити Chrome"; }
  }
  renderExtensionCardStatus();
}

// ==================== ПАНЕЛЬ АГЕНТА ====================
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
  document.getElementById("stIssuesSub").textContent = `Власник: ${ownerAction} • Помилки: ${errors}`;

  const liveRaw = appState.live || {};
  const liveMatches = liveRaw.running || !liveRaw.listing_id || liveRaw.listing_id === activeListingId;
  const live = liveMatches ? liveRaw : {
    running: false, current_portal: "", current_step: -1,
    current_step_text: "Готовий до запуску для обраного об'єкта.",
    processed: 0, total: portals.length, last_screenshot_url: "", last_ai_summary: "", last_filled_fields: []
  };

  const total = live.total || portals.length || 1;
  const processed = live.processed || 0;
  const pct = live.total ? Math.round((processed / total) * 100) : 0;
  document.getElementById("progressText").textContent = `Прогрес: ${processed} / ${live.total || portals.length} (${pct}%)`;
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("currentPortalText").textContent = live.current_portal || "Очікування запуску";
  document.getElementById("liveStepText").textContent = live.current_step_text || "Стан і скріншот зберігаються в базі навіть після перезавантаження сторінки.";

  document.querySelectorAll("#pipelineSteps .step-card").forEach((el, idx) => {
    el.classList.remove("active", "done");
    if (live.current_step < 0) return;
    if (idx < live.current_step) el.classList.add("done");
    else if (idx === live.current_step) el.classList.add("active");
  });

  const shotBox = document.getElementById("liveScreenshotBox");
  const thoughtBox = document.getElementById("aiThoughtBox");
  const filled = live.last_filled_fields || [];
  document.getElementById("filledCountTag").textContent = `${filled.length} полів`;

  const shotUrl = live.last_screenshot_url ? safeUrl(live.last_screenshot_url) : "";
  if (shotUrl !== lastScreenshotRendered) {
    lastScreenshotRendered = shotUrl;
    if (shotUrl && shotUrl !== "#") {
      shotBox.innerHTML = `<img src="${esc(shotUrl)}" alt="Скріншот агента" onclick="openScreenshotModal(${jsAttr(shotUrl)})" onerror="this.outerHTML='<div class=muted>Файл скріншота недоступний — запустіть агента для оновлення.</div>'" />`;
    } else {
      shotBox.innerHTML = `<div class="muted">Після запуску агента тут з'явиться реальний скріншот сторінки.</div>`;
    }
  }

  if (live.last_ai_summary) {
    thoughtBox.classList.remove("hidden");
    thoughtBox.innerHTML = `<strong>Аналіз агента:</strong> ${esc(live.last_ai_summary)}` +
      (filled.length ? `<div class="muted" style="margin-top:4px;">Заповнено: ${esc(filled.join(", "))}</div>` : "");
  } else {
    thoughtBox.classList.add("hidden");
  }

  const logs = (appState.logs || []).slice(0, 25);
  document.getElementById("miniLogsBody").innerHTML = logs.length
    ? logs.map(l => `<tr><td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td><td><strong>${esc(l.portal_name)}</strong></td><td>${esc(l.message)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="muted">Журнал порожній</td></tr>`;

  document.getElementById("dashboardResultsBody").innerHTML = portals.map((p, idx) => {
    const pub = pubs[p.id];
    const sb = statusBadge(pub?.status);
    const pubHref = pub?.listing_url ? safeUrl(pub.listing_url) : "";
    const isChecked = selectedPortalIds.has(p.id);
    const resCell = pub
      ? `<div><strong>${esc(pub.confirmation_id || "—")}</strong> ${pubHref && pubHref !== "#" ? `<a href="${esc(pubHref)}" target="_blank" rel="noopener">Відкрити</a>` : ""}</div>
         <div class="muted">${esc(pub.note || "")}</div>`
      : `<span class="muted">Ще не запускалося</span>`;
    return `
      <tr>
        <td style="text-align:center;"><input type="checkbox" class="portal-select-chk" data-portal-id="${esc(p.id)}" ${isChecked ? "checked" : ""} onchange="togglePortalSelection(${jsAttr(p.id)}, this.checked)" /></td>
        <td><strong>${idx + 1}</strong></td>
        <td><strong>${esc(p.name)}</strong><div class="muted">${esc(p.cost)}</div></td>
        <td>${esc(p.country)}</td>
        <td><span class="tag">${esc(p.method)}</span></td>
        <td><span class="${sb.cls}">${esc(sb.label)}</span></td>
        <td>${resCell}</td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(p.id)})" title="Запустити ТІЛЬКИ цей майданчик">Запуск</button>
            ${pub?.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal(${jsAttr(safeUrl(pub.screenshot_path))})" title="Справжній скріншот">Фото</button>` : ""}
            ${p.replacement_id ? `<button class="btn btn-ghost btn-sm" onclick="replacePortal(${jsAttr(p.id)})" title="Замінити на ${esc(p.replacement_name)}">Заміна</button>` : ""}
          </div>
        </td>
      </tr>
    `;
  }).join("");
  updateSelectionUi();
}

// ==================== CHROME LIVE AGENT BRIDGE ====================
function pingChromeExtension(timeoutMs = 700) {
  return new Promise((resolve) => {
    const reqId = "ping-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6);
    const timer = setTimeout(() => {
      extPingWaiters = extPingWaiters.filter(w => w.reqId !== reqId);
      resolve(extConnected);
    }, timeoutMs);
    extPingWaiters.push({ reqId, resolve: (ok) => { clearTimeout(timer); resolve(ok); } });
    window.postMessage({ source: "verdelist-web", type: "VL_PING", reqId }, window.location.origin);
  });
}

async function checkExtensionConnection(showFeedback = false) {
  const ok = await pingChromeExtension(800);
  renderTopbar();
  renderExtensionCardStatus();
  if (showFeedback) {
    showToast(ok ? `Chrome Live Agent v${extVersion || "2.0"} підключено та готовий!` : "Розширення не знайдено — завантажте або оновіть його у chrome://extensions і натисніть F5");
  }
  return ok;
}

function handleSidebarBrowserAction() {
  if (extConnected) {
    switchPage("settings");
  } else {
    checkExtensionConnection(true).then(ok => { if (!ok) openExtensionInstallModal(); });
  }
}

function openExtensionInstallModal() {
  document.getElementById("modalTitle").textContent = "Підключіть Chrome Live Agent v2.0";
  document.getElementById("modalBody").innerHTML = `
    <div class="info-banner" style="margin-bottom:12px;">
      Щоб агент <strong>відкривав реальні сайти прямо у вашому Chrome на ваших очах</strong>, заповнював форми, прикріплював фото і робив справжні скріншоти, потрібне розширення <strong>VerdeList AI v2.0</strong> (воно спить на 0% у простої).
    </div>
    <ul class="arch-list" style="margin-bottom:14px;">
      <li><strong>1. Оновіть або завантажте розширення</strong>Якщо ви вже закидали папку <code>chrome-extension</code> — просто натисніть значок оновлення <b>↻</b> на картці VerdeList AI у <code>chrome://extensions</code>. Або завантажте готовий архів нижче.</li>
      <li><strong>2. Увімкніть «Режим розробника» в chrome://extensions</strong>Натисніть «Завантажити розпаковане» і оберіть папку <code>chrome-extension</code>.</li>
      <li><strong>3. Натисніть F5 на цій сторінці</strong>У лівому нижньому кутку з'явиться зелений статус <b>Chrome Live Agent v2.0</b>.</li>
    </ul>
    <div class="action-bar">
      <a class="btn" href="/api/extension/download.zip">Завантажити розширення (.zip)</a>
      <button class="btn btn-ghost" onclick="closeModal(); checkExtensionConnection(true);">Перевірити підключення</button>
      <button class="btn btn-ghost" onclick="closeModal(); document.getElementById('runTargetMode').value='local_playwright'; saveUiPref('vl_run_mode','local_playwright'); showToast('Перемкнуто на режим локального ПК / XML');">Локальний ПК / XML</button>
    </div>
  `;
  document.getElementById("modalBackdrop").classList.remove("hidden");
}

function renderPauseBanner() {
  const box = document.getElementById("extPauseBanner");
  if (!box) return;
  if (!extPauseInfo) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  document.getElementById("extPauseTitle").textContent = `Пауза на «${extPauseInfo.portalName}» — потрібна ваша дія у вкладці Chrome`;
  document.getElementById("extPauseText").textContent = extPauseInfo.message || "Увійдіть в акаунт або пройдіть перевірку у відкритій вкладці, потім натисніть «Продовжити».";
}

function resumeExtensionPortal(action = "continue") {
  window.postMessage({ source: "verdelist-web", type: "VL_RESUME_PORTAL", action }, window.location.origin);
  extPauseInfo = null;
  renderPauseBanner();
  showToast(action === "submitted" ? "Фіксуємо результат і переходимо далі..." : "Продовжуємо заповнення у вкладці Chrome...");
}

function skipExtensionPortal() {
  window.postMessage({ source: "verdelist-web", type: "VL_SKIP_PORTAL" }, window.location.origin);
  extPauseInfo = null;
  renderPauseBanner();
  showToast("Майданчик пропущено");
}

window.addEventListener("message", (event) => {
  if (event.source !== window || !event.data || event.data.source !== "verdelist-ext") return;
  const msg = event.data;

  if (msg.type === "VL_EXT_READY" || msg.type === "VL_PONG") {
    extConnected = true;
    extVersion = msg.version || "2.0.0";
    if (typeof msg.running === "boolean") extRunning = msg.running;
    if (msg.activeBatch?.awaitingUserResume && msg.activeBatch?.pauseContext) {
      extPauseInfo = msg.activeBatch.pauseContext;
      renderPauseBanner();
    }
    extPingWaiters.forEach(w => w.resolve(true));
    extPingWaiters = [];
    renderExtensionCardStatus();
    if (appState) renderTopbar();
    return;
  }

  if (msg.type === "VL_BATCH_STARTED") {
    extRunning = true;
    extPauseInfo = null;
    renderPauseBanner();
    if (appState) renderTopbar();
    return;
  }

  if (msg.type === "VL_STEP") {
    extRunning = true;
    if (appState?.live) {
      appState.live.running = true;
      appState.live.current_portal = msg.portalName || "";
      appState.live.current_step = msg.step ?? 2;
      appState.live.current_step_text = msg.stepText || "";
      appState.live.processed = msg.index || 0;
      appState.live.total = msg.total || 1;
      if (msg.filledFields) appState.live.last_filled_fields = msg.filledFields;
      renderDashboard();
      renderTopbar();
    }
    return;
  }

  if (msg.type === "VL_PORTAL_PAUSED") {
    extPauseInfo = { portalId: msg.portalId, portalName: msg.portalName, message: msg.message, reason: msg.reason };
    renderPauseBanner();
    if (msg.screenshotDataUrl) {
      const shotBox = document.getElementById("liveScreenshotBox");
      if (shotBox) shotBox.innerHTML = `<img src="${esc(msg.screenshotDataUrl)}" alt="Скріншот вкладки Chrome" onclick="openScreenshotModal(${jsAttr(msg.screenshotDataUrl)})" />`;
    }
    showToast(`Пауза на ${msg.portalName}: потрібна ваша дія у вкладці Chrome`);
    refreshState(false);
    return;
  }

  if (msg.type === "VL_PORTAL_DONE") {
    extPauseInfo = null;
    renderPauseBanner();
    if (msg.screenshotDataUrl) {
      const shotBox = document.getElementById("liveScreenshotBox");
      if (shotBox) shotBox.innerHTML = `<img src="${esc(msg.screenshotDataUrl)}" alt="Скріншот вкладки Chrome" onclick="openScreenshotModal(${jsAttr(msg.screenshotDataUrl)})" />`;
    }
    refreshState(false);
    return;
  }

  if (msg.type === "VL_BATCH_DONE") {
    extRunning = false;
    extPauseInfo = null;
    renderPauseBanner();
    const s = msg.summary || {};
    showToast(msg.stopped
      ? `Зупинено (${msg.processed}/${msg.total})`
      : `Готово у Chrome: опубліковано ${s.published || 0}, модерація ${s.moderation || 0}, дія власника ${s.owner_action || 0}`
    );
    refreshState(false);
    return;
  }

  if (msg.type === "VL_ERROR") {
    extRunning = false;
    extPauseInfo = null;
    renderPauseBanner();
    showToast(msg.message || "Помилка розширення Chrome");
    if (appState) renderTopbar();
  }
});

// ==================== КЕРУВАННЯ АГЕНТОМ ====================
async function launchPortalsInternal(portalIds, forceRetry = false) {
  const mode = document.getElementById("runTargetMode")?.value || "extension";
  const allPortals = appState?.portals || [];
  const chosen = allPortals.filter(p => portalIds.includes(p.id));
  if (!chosen.length) return showToast("Оберіть хоча б один майданчик галочкою");

  const listing = getActiveListing();
  if (!listing) return showToast("Оберіть картку оголошення");

  if (mode === "extension") {
    const pubs = appState?.publications || {};
    const filtered = forceRetry
      ? chosen
      : chosen.filter(p => !["published", "moderation"].includes(pubs[p.id]?.status));
    if (!filtered.length) return showToast("Усі обрані майданчики вже подано раніше (дедуплікація).");

    const xmlPortals = filtered.filter(p => p.method === "Kyero XML Feed" || p.method === "OpenImmo XML");
    const browserPortals = filtered.filter(p => p.method !== "Kyero XML Feed" && p.method !== "OpenImmo XML");

    if (browserPortals.length > 0 && !extConnected) {
      const ok = await pingChromeExtension(700);
      if (!ok) {
        openExtensionInstallModal();
        return;
      }
    }

    // Handle XML feeds directly on server (real downloadable XML files)
    if (xmlPortals.length > 0) {
      for (const xp of xmlPortals) {
        try {
          await api("/api/runs/xml-portal", {
            method: "POST",
            body: JSON.stringify({ listing_id: listing.id, portal_id: xp.id, force_retry: forceRetry }),
          });
        } catch (e) { showToast(`${xp.name}: ${e.message}`); }
      }
      await refreshState(false);
    }

    if (browserPortals.length > 0) {
      const settings = appState?.settings || {};
      extRunning = true;
      renderTopbar();
      window.postMessage(
        {
          source: "verdelist-web",
          type: "VL_RUN_BATCH",
          batchId: "vl-" + Date.now(),
          serverUrl: window.location.origin,
          listing,
          portals: browserPortals,
          dryRun: settings.dry_run === "1",
          typingSpeed: settings.typing_speed || "normal",
          autoSubmit: settings.dry_run !== "1",
        },
        window.location.origin
      );
      showToast(`Відкриваємо ${browserPortals.length} сайт(ів) у вашому Chrome наживо...`);
    } else {
      showToast(`Сформовано XML-фідів: ${xmlPortals.length}`);
    }
    return;
  }

  // Local Playwright / XML mode (strictly real URLs, never fake sandbox!)
  try {
    await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({ listing_id: activeListingId, portal_ids: chosen.map(p => p.id), force_retry: forceRetry, use_sandbox_urls: false }),
    });
    showToast(`Запущено локальний Playwright / XML для ${chosen.length} майданчиків`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function startOrStopAgent() {
  if (extRunning) {
    window.postMessage({ source: "verdelist-web", type: "VL_STOP_BATCH" }, window.location.origin);
    extRunning = false;
    extPauseInfo = null;
    renderPauseBanner();
    showToast("Зупиняємо роботу у вкладці Chrome...");
    renderTopbar();
    return;
  }
  if (appState?.live?.running) {
    try {
      await api("/api/runs/stop", { method: "POST" });
      showToast("Надіслано сигнал зупинки");
      refreshState();
    } catch (e) { showToast(e.message); }
    return;
  }
  const ids = Array.from(selectedPortalIds);
  if (!ids.length) return showToast("Поставте галочки навпроти потрібних майданчиків нижче");
  await launchPortalsInternal(ids, false);
}

async function runDeduplication() {
  const ids = Array.from(selectedPortalIds);
  if (!ids.length) return showToast("Оберіть хоча б один майданчик");
  await launchPortalsInternal(ids, false);
}

async function retryErrorsOnly() {
  const pubs = appState.publications || {};
  const ids = (appState.portals || []).filter(p => pubs[p.id]?.status === "error").map(p => p.id);
  if (!ids.length) return showToast("Немає майданчиків зі статусом «Помилка»");
  await launchPortalsInternal(ids, true);
}

async function runSinglePortal(portalId) {
  switchPage("dashboard");
  await launchPortalsInternal([portalId], true);
}

async function resolveOwnerActions() {
  try {
    const res = await api(`/api/runs/resolve-owner?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
    showToast(res.confirmed ? `Підтверджено майданчиків: ${res.confirmed}` : "Немає очікуваних дій власника");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function replacePortal(portalId) {
  try {
    const res = await api(`/api/portals/${encodeURIComponent(portalId)}/replace`, { method: "POST" });
    if (selectedPortalIds.has(portalId)) {
      selectedPortalIds.delete(portalId);
      selectedPortalIds.add(res.portal.id);
      persistSelectedPortals();
    }
    showToast(`Замінено на ${res.portal.name}`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function replaceAllRestricted() {
  try {
    const res = await api("/api/portals/replace-all", { method: "POST" });
    showToast(res.replaced ? `Замінено майданчиків: ${res.replaced}` : "Усі заміни вже застосовано");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function resetStatuses() {
  try {
    await api(`/api/runs/reset?listing_id=${encodeURIComponent(activeListingId)}`, { method: "POST" });
    lastScreenshotRendered = "";
    showToast("Статуси скинуто");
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

// ==================== КАРТКА ТА КОНТЕНТ ====================
function selectListing(id) {
  activeListingId = id;
  saveUiPref("vl_listing_id", id);
  setCardDirty(false);
  refreshState(true).then(() => { if (currentPage === "card") loadMarketingKit(); });
}

async function createRandomSpainDemo() {
  const topBtn = document.getElementById("topRandomBtn");
  const cardBtn = document.getElementById("cardRandomBtn");
  if (topBtn) { topBtn.disabled = true; topBtn.textContent = "Пошук..."; }
  if (cardBtn) { cardBtn.disabled = true; cardBtn.textContent = "Шукаємо реальну квартиру..."; }
  try {
    const res = await api("/api/listings/random-spain", { method: "POST" });
    activeListingId = res.listing.id;
    saveUiPref("vl_listing_id", activeListingId);
    setCardDirty(false);
    await refreshState(true);
    switchPage("card");
    loadMarketingKit();
    const phCnt = (res.listing.photos || []).length;
    const src = (res.listing.specs || {})["Портал-джерело"] || "Іспанія";
    showToast(`Завантажено реальну квартиру (${src}): ${phCnt} фото`);
  } catch (e) { showToast(e.message); }
  finally {
    if (topBtn) { topBtn.disabled = false; topBtn.textContent = "+ Реальна квартира"; }
    if (cardBtn) { cardBtn.disabled = false; cardBtn.textContent = "Реальна квартира (Іспанія + фото)"; }
  }
}

async function importListingFromUrl() {
  const inp = document.getElementById("importListingUrl");
  const btn = document.getElementById("importUrlBtn");
  const url = (inp?.value || "").trim();
  if (!url) return showToast("Вставте посилання на оголошення (https://...)");
  if (btn) { btn.disabled = true; btn.textContent = "Імпорт..."; }
  try {
    const res = await api("/api/listings/import-url", {
      method: "POST",
      body: JSON.stringify({ url, max_photos: 6 }),
    });
    activeListingId = res.listing.id;
    saveUiPref("vl_listing_id", activeListingId);
    setCardDirty(false);
    if (inp) inp.value = "";
    await refreshState(true);
    loadMarketingKit();
    showToast(`Імпортовано: ${res.listing.name} (фото: ${res.photos_downloaded || 0})`);
  } catch (e) { showToast(e.message); }
  finally {
    if (btn) { btn.disabled = false; btn.textContent = "Імпортувати по URL"; }
  }
}

async function createNewListing() {
  const newItem = {
    id: "item-" + Date.now().toString(36),
    item_type: "product",
    name: "Новий товар / об'єкт",
    price: 150,
    currency: "EUR",
    country: "Europe",
    city: "Barcelona",
    province: "Catalonia",
    district: "",
    postal_code: "08001",
    category_hint: "General > For Sale",
    condition: "Новий",
    specs: { "Бренд": "Custom", "Доставка": "ЄС та світ" },
    contact_name: "Власник",
    seller_type: "private",
    phone: "+34 600 000 000",
    email: "owner@example.com",
    paid_approved: false,
    paid_budget_eur: 0,
    photos: [],
    texts: {},
  };
  try {
    const res = await api("/api/listings", { method: "POST", body: JSON.stringify(newItem) });
    activeListingId = res.listing.id;
    saveUiPref("vl_listing_id", activeListingId);
    setCardDirty(false);
    await refreshState(true);
    switchPage("card");
    showToast("Створено нову картку");
  } catch (e) { showToast(e.message); }
}

async function deleteActiveListing() {
  if (!confirm("Видалити поточну картку?")) return;
  try {
    await api(`/api/listings/${encodeURIComponent(activeListingId)}`, { method: "DELETE" });
    activeListingId = "";
    setCardDirty(false);
    await refreshState(true);
    showToast("Картку видалено");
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
      <input type="text" autocomplete="off" value="${esc(row.k)}" placeholder="Параметр" oninput="draftSpecs[${idx}].k=this.value;setCardDirty(true);" />
      <input type="text" autocomplete="off" value="${esc(row.v)}" placeholder="Значення" oninput="draftSpecs[${idx}].v=this.value;setCardDirty(true);" />
      <button class="btn btn-ghost btn-sm" style="padding:0;" onclick="removeSpecRow(${idx})">✕</button>
    </div>
  `).join("");
}

function addSpecRow() { draftSpecs.push({ k: "", v: "" }); setCardDirty(true); renderSpecsRows(); }
function removeSpecRow(idx) { draftSpecs.splice(idx, 1); setCardDirty(true); renderSpecsRows(); }

function switchCardLang(lang, silent = false) {
  if (!["uk", "es", "en", "de", "fr"].includes(lang)) lang = "uk";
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
  document.getElementById("photoGrid").innerHTML = photos.map(ph => {
    const u = safeUrl(ph.url);
    return `
    <div class="photo-tile">
      <img src="${esc(u)}" alt="${esc(ph.name)}" style="cursor:zoom-in;" onclick="openScreenshotModal(${jsAttr(u)})" onerror="this.style.opacity='0.35'" />
      <div class="photo-tile-foot">
        <span title="${esc(ph.name)}">${esc((ph.name || "").slice(0, 12))}</span>
        <button class="btn btn-ghost btn-sm" style="height:24px;padding:0 6px;" onclick="deletePhoto(${jsAttr(ph.filename)})">✕</button>
      </div>
    </div>
  `;
  }).join("");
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
    showToast(`Завантажено фото: ${files.length}`);
  } catch (e) { showToast(e.message); }
}

async function deletePhoto(filename) {
  try {
    const res = await api(`/api/listings/${encodeURIComponent(activeListingId)}/photos/${encodeURIComponent(filename)}`, { method: "DELETE" });
    const cur = getActiveListing();
    if (cur && res.listing) { cur.photos = res.listing.photos; renderPhotos(cur); }
    refreshState(false);
    showToast("Фото видалено");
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
    name: document.getElementById("cName").value.trim() || "Оголошення",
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
  try {
    const payload = collectListingPayload();
    await api("/api/listings", { method: "POST", body: JSON.stringify(payload) });
    setCardDirty(false);
    await refreshState(true);
    loadMarketingKit();
    if (!silent) showToast("Картку збережено в базі");
    return true;
  } catch (e) { showToast(e.message); return false; }
}

async function saveAndLaunch() {
  const ok = await saveListingForm(true);
  if (!ok) return;
  switchPage("dashboard");
  startOrStopAgent();
}

async function aiTranslateListing() {
  try {
    const ok = await saveListingForm(true);
    if (!ok) return;
    await api(`/api/listings/${encodeURIComponent(activeListingId)}/translate`, { method: "POST" });
    await refreshState(true);
    showToast("Згенеровано продаючі тексти на 5 мовах");
  } catch (e) { showToast(e.message); }
}

async function loadMarketingKit(fromButton = false) {
  if (!activeListingId) return;
  const btn = document.getElementById("refreshKitBtn");
  if (fromButton && btn) {
    btn.disabled = true;
    btn.textContent = "Оновлюємо...";
  }
  try {
    if (fromButton && cardDirty) {
      const ok = await saveListingForm(true);
      if (!ok) return;
    }
    const res = await api(`/api/listings/${encodeURIComponent(activeListingId)}/marketing-kit?t=${Date.now()}`);
    const kit = res.kit;
    window.__lastKit = kit;
    const box = document.getElementById("marketingKitBox");
    box.innerHTML = `
      <div class="card" style="padding:14px;background:var(--bg);">
        <div class="card-head" style="margin-bottom:8px;">
          <h3>WhatsApp агентствам (ES)</h3>
          <button class="btn btn-ghost btn-sm" onclick="copyText(window.__lastKit.whatsapp_es)">Копіювати</button>
        </div>
        <div class="code-box" style="max-height:150px;">${esc(kit.whatsapp_es)}</div>
        <div class="card-head" style="margin:12px 0 8px;">
          <h3>Пост у групи Facebook</h3>
          <button class="btn btn-ghost btn-sm" onclick="copyText(window.__lastKit.facebook_post)">Копіювати</button>
        </div>
        <div class="code-box" style="max-height:160px;">${esc(kit.facebook_post)}</div>
      </div>
      <div class="card" style="padding:14px;background:var(--bg);">
        <h3 style="margin-bottom:10px;">3 сценарії роликів (Reels / TikTok / Shorts)</h3>
        <ul class="arch-list">
          ${(kit.video_scripts || []).map((v, i) => `
            <li>
              <strong>${esc(v.title)}</strong>
              <div>${esc(v.hook)}</div>
              <div class="muted" style="margin-top:3px;">${esc(v.body)}</div>
              <div style="margin-top:4px;font-weight:600;color:var(--green-dark);">${esc(v.cta)}</div>
              <button class="btn btn-ghost btn-sm" style="margin-top:6px;" onclick="copyText(window.__lastKit.video_scripts[${i}].title + '\\n' + window.__lastKit.video_scripts[${i}].hook + '\\n' + window.__lastKit.video_scripts[${i}].body + '\\n' + window.__lastKit.video_scripts[${i}].cta)">Копіювати сценарій</button>
            </li>
          `).join("")}
        </ul>
      </div>
    `;
    if (fromButton) showToast("Маркетингові тексти оновлено під поточну картку");
  } catch (e) {
    if (fromButton) showToast("Помилка оновлення текстів: " + e.message);
  } finally {
    if (fromButton && btn) {
      btn.disabled = false;
      btn.textContent = "Оновити під картку";
    }
  }
}

function copyText(t) {
  navigator.clipboard?.writeText(String(t || "")).then(() => showToast("Скопійовано в буфер")).catch(() => showToast("Скопіюйте вручну"));
}

// ==================== АКАУНТИ ТА ЗВІТИ ====================
function renderReportsAndAccounts() {
  const portals = appState.portals || [];
  const pSel = document.getElementById("accPortalSelect");
  const curVal = pSel.value;
  const pKey = portals.map(p => `${p.id}:${p.name}`).join("|");
  if (pKey !== lastAccPortalOptsKey && document.activeElement !== pSel) {
    lastAccPortalOptsKey = pKey;
    pSel.innerHTML = `<option value="">Соцмережа / Без прив'язки до порталу</option>` +
      portals.map(p => `<option value="${esc(p.id)}" ${p.id === curVal ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  }

  const accs = appState.accounts || [];
  document.getElementById("accountsTableBody").innerHTML = accs.length ? accs.map(a => {
    const hb = healthBadge(a.health_status);
    return `
      <tr>
        <td><strong>${esc(a.platform_name)}</strong><div class="muted">${esc(a.login_identifier || "—")}</div></td>
        <td><span class="tag white">${esc(authTypeLabel(a.auth_type))}</span>${a.cookies_count ? `<div class="muted">${a.cookies_count} cookies</div>` : ""}</td>
        <td><span class="${hb.cls}">${esc(hb.label)}</span><div class="muted">${esc(a.restrictions_note || "")}</div></td>
        <td class="muted">${formatTs(a.last_checked_ts)}</td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="testAccountConnection(${jsAttr(a.id)})" title="Перевірити підключення наживо">Тест</button>
            <button class="btn btn-ghost btn-sm" onclick="cycleAccountHealth(${jsAttr(a.id)})" title="Змінити статус перевірки">Статус</button>
            <button class="btn btn-ghost btn-sm" onclick="deleteAccount(${jsAttr(a.id)})" title="Видалити">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") : `<tr><td colspan="5" class="muted">Немає збережених акаунтів. Додайте акаунт у формі вище (або просто увійдіть на сайт у своєму Chrome — розширення використає вашу сесію автоматично).</td></tr>`;

  const reps = appState.interim_reports || [];
  const repBadge = document.getElementById("reportsCountBadge");
  if (repBadge) repBadge.textContent = `${reps.length} звітів`;
  document.getElementById("reportsTableBody").innerHTML = reps.length ? reps.map(r => `
    <tr class="${lastAddedReportId === r.id ? "row-flash" : ""}">
      <td class="muted" style="white-space:nowrap;">${formatTs(r.created_ts)}</td>
      <td><strong>${esc(r.report_label)}</strong><div class="muted">${esc(r.done_summary.slice(0, 110))}</div></td>
      <td>${esc(r.result_summary || "—")}</td>
      <td><button class="btn btn-ghost btn-sm" onclick="deleteReport(${Number(r.id)})">✕</button></td>
    </tr>
  `).join("") : `<tr><td colspan="4" class="muted">Звітів ще немає — заповніть поля вище та натисніть «+ Зберегти звіт».</td></tr>`;

  renderChannelTable();
}

async function saveAccount() {
  try {
    await api("/api/accounts", {
      method: "POST",
      body: JSON.stringify({
        platform_name: document.getElementById("accName").value.trim() || "Підключений акаунт",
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
    showToast("Акаунт / сесію підключено");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function cycleAccountHealth(id) {
  const acc = (appState.accounts || []).find(a => a.id === id);
  if (!acc) return;
  const order = ["active", "limited", "warning", "banned", "needs_login"];
  const notes = {
    active: "Акаунт перевірено, обмежень показів немає",
    limited: "Виявлено обмеження показів / рекомендацій",
    warning: "Попередження майданчика — автоматизація на паузі",
    banned: "Акаунт заблоковано — автоматизацію зупинено",
    needs_login: "Потрібен вхід / оновлення сесії",
  };
  const next = order[(order.indexOf(acc.health_status) + 1) % order.length];
  try {
    await api("/api/accounts", {
      method: "POST",
      body: JSON.stringify(Object.assign({}, acc, { health_status: next, restrictions_note: notes[next] })),
    });
    showToast(`${acc.platform_name} — ${healthBadge(next).label}`);
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function testAccountConnection(id) {
  showToast("Перевіряємо підключення акаунта...");
  try {
    const res = await api(`/api/accounts/${encodeURIComponent(id)}/test`, { method: "POST" });
    showToast(res.note || "Перевірку акаунта завершено");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function deleteAccount(id) {
  try {
    await api(`/api/accounts/${encodeURIComponent(id)}`, { method: "DELETE" });
    showToast("Акаунт видалено");
    refreshState();
  } catch (e) { showToast(e.message); }
}

async function saveInterimReport() {
  const label = document.getElementById("repLabel").value.trim() || `Звіт (${new Date().toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })})`;
  const done = document.getElementById("repDone").value.trim();
  const result = document.getElementById("repResult").value.trim();
  const prog = document.getElementById("repProg").value.trim();
  const url = document.getElementById("repUrl").value.trim();
  if (!done) return showToast("Опишіть, що зроблено за період");
  try {
    const res = await api("/api/reports", {
      method: "POST",
      body: JSON.stringify({ report_label: label, done_summary: done, result_summary: result, in_progress: prog, sheet_url: url }),
    });
    lastAddedReportId = res.report?.id || null;
    document.getElementById("repLabel").value = "";
    document.getElementById("repDone").value = "";
    document.getElementById("repResult").value = "";
    document.getElementById("repProg").value = "";
    await refreshState(false);
    const totalReps = (appState?.interim_reports || []).length;
    const fb = document.getElementById("reportFeedbackBox");
    if (fb) {
      fb.classList.remove("hidden");
      fb.innerHTML = `<strong>Звіт «${esc(label)}» збережено!</strong> Він з'явився першим у таблиці нижче (усього: ${totalReps}) і вже автоматично включений до вкладки <strong>«Проміжні звіти»</strong> у файлі Excel (.xlsx).`;
    }
    showToast("Проміжний звіт збережено в таблицю та Excel");
  } catch (e) { showToast(e.message); }
}

async function deleteReport(id) {
  try { await api(`/api/reports/${id}`, { method: "DELETE" }); refreshState(); }
  catch (e) { showToast(e.message); }
}

function copyLatestReportText() {
  const latest = (appState.interim_reports || [])[0];
  if (!latest) return showToast("Немає збережених звітів");
  const txt = `Проміжний звіт (${latest.report_label})\n- Зроблено: ${latest.done_summary}\n- Результат: ${latest.result_summary}\n- У роботі: ${latest.in_progress}` + (latest.sheet_url ? `\n- Актуальна таблиця: ${latest.sheet_url}` : "");
  copyText(txt);
}

function switchChannelTab(ch) {
  const inp = document.getElementById("chSelect");
  if (inp) inp.value = ch;
  document.querySelectorAll("#channelSegBar .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.ch === ch));
  const titleEl = document.getElementById("chTitle");
  const contactEl = document.getElementById("chContact");
  if (titleEl && contactEl) {
    if (ch === "whatsapp") { titleEl.placeholder = "Назва агентства в Іспанії..."; contactEl.placeholder = "+34 600 ..."; }
    else if (ch === "facebook") { titleEl.placeholder = "Назва групи Facebook..."; contactEl.placeholder = "https://facebook.com/groups/..."; }
    else { titleEl.placeholder = "Назва ролика (TikTok / Reels / Shorts)..."; contactEl.placeholder = "https://tiktok.com/... або YouTube"; }
  }
  renderChannelTable();
}

function renderChannelTable() {
  const all = appState.channel_items || [];
  const cntWa = all.filter(x => x.channel === "whatsapp").length;
  const cntFb = all.filter(x => x.channel === "facebook").length;
  const cntSoc = all.filter(x => x.channel === "socials").length;
  if (document.getElementById("chCntWhatsapp")) document.getElementById("chCntWhatsapp").textContent = cntWa;
  if (document.getElementById("chCntFacebook")) document.getElementById("chCntFacebook").textContent = cntFb;
  if (document.getElementById("chCntSocials")) document.getElementById("chCntSocials").textContent = cntSoc;

  const ch = document.getElementById("chSelect")?.value || "whatsapp";
  const items = all.filter(x => x.channel === ch);
  document.getElementById("channelsTableBody").innerHTML = items.map(x => `
    <tr class="${lastAddedChannelId === x.id ? "row-flash" : ""}">
      <td><strong>${esc(x.title)}</strong><div class="muted">${esc(x.contact_or_url)}</div></td>
      <td><span class="tag white">${esc(x.status)}</span><div class="muted">${esc(x.action_dt)}</div></td>
      <td><div>${esc(x.response_or_metrics)}</div><div class="muted">${esc(x.reason_or_note)}</div></td>
      <td><button class="btn btn-ghost btn-sm" onclick="deleteChannelItem(${Number(x.id)})">✕</button></td>
    </tr>
  `).join("") || `<tr><td colspan="4" class="muted">Записів для цього каналу поки немає.</td></tr>`;
}

async function saveChannelItem() {
  const title = document.getElementById("chTitle").value.trim();
  if (!title) return showToast("Вкажіть назву");
  const ch = document.getElementById("chSelect").value;
  try {
    const res = await api("/api/channels", {
      method: "POST",
      body: JSON.stringify({
        channel: ch,
        title,
        contact_or_url: document.getElementById("chContact").value.trim(),
        status: document.getElementById("chStatus").value.trim() || "У роботі",
        response_or_metrics: document.getElementById("chMetrics").value.trim(),
        reason_or_note: document.getElementById("chNote").value.trim(),
      }),
    });
    lastAddedChannelId = res.item?.id || null;
    document.getElementById("chTitle").value = "";
    document.getElementById("chContact").value = "";
    document.getElementById("chMetrics").value = "";
    document.getElementById("chNote").value = "";
    await refreshState(false);
    const chName = ch === "whatsapp" ? "WhatsApp" : (ch === "facebook" ? "Facebook" : "Соціальні мережі");
    const fb = document.getElementById("channelFeedbackBox");
    if (fb) {
      fb.classList.remove("hidden");
      fb.innerHTML = `<strong>Додано «${esc(title)}»!</strong> Запис збережено в таблиці нижче та на аркуші <strong>«${chName}»</strong> в Excel (.xlsx).`;
    }
    showToast(`Запис додано в таблицю «${chName}»`);
  } catch (e) { showToast(e.message); }
}

async function deleteChannelItem(id) {
  try { await api(`/api/channels/${id}`, { method: "DELETE" }); refreshState(); }
  catch (e) { showToast(e.message); }
}

// ==================== МАЙДАНЧИКИ ТА ПОШУК ====================
function getFilteredPortals() {
  const portals = appState?.portals || [];
  const pubs = appState?.publications || {};
  const q = (document.getElementById("fSearch")?.value || "").toLowerCase();
  const reg = document.getElementById("fRegion")?.value || "all";
  const cat = document.getElementById("fCategory")?.value || "all";
  const st = document.getElementById("fStatus")?.value || "all";

  return portals.filter(p => {
    const pSt = pubs[p.id]?.status || "pending";
    if (q && !(p.name + " " + p.country + " " + p.submit_url + " " + p.method).toLowerCase().includes(q)) return false;
    if (reg === "Іспанія" && !isSpainPortal(p)) return false;
    if (reg === "Європа" && !isEuropePortal(p)) return false;
    if (reg === "other" && (isSpainPortal(p) || isEuropePortal(p))) return false;
    if (cat !== "all" && p.category !== cat) return false;
    if (st !== "all" && pSt !== st) return false;
    return true;
  });
}

function renderPortalsTable() {
  const portals = appState.portals || [];
  const pubs = appState.publications || {};
  document.getElementById("regCountLbl").textContent = portals.length;

  const filtered = getFilteredPortals();

  document.getElementById("portalsTableBody").innerHTML = filtered.map((p, idx) => {
    const pub = pubs[p.id];
    const sb = statusBadge(pub?.status);
    const pUrl = safeUrl(p.submit_url);
    const isChecked = selectedPortalIds.has(p.id);
    return `
      <tr>
        <td style="text-align:center;"><input type="checkbox" class="portal-select-chk" data-portal-id="${esc(p.id)}" ${isChecked ? "checked" : ""} onchange="togglePortalSelection(${jsAttr(p.id)}, this.checked)" /></td>
        <td><strong>${idx + 1}</strong></td>
        <td>
          <strong>${esc(p.name)}</strong><br/>
          <a href="${esc(pUrl)}" target="_blank" rel="noopener" style="font-size:11px;">${esc(p.submit_url.replace(/^https?:\/\//, "").slice(0, 32))}</a>
        </td>
        <td>
          <div style="font-weight:700;">${esc(p.country)} · <span style="color:var(--green-dark);">${esc(p.cost)}</span></div>
          <div class="muted">${esc(p.category)} — ${esc(p.terms)}</div>
        </td>
        <td><span class="tag white">${esc(p.method)}</span><div class="muted">${esc((p.lang || "es").toUpperCase())}</div></td>
        <td>
          <div class="muted">${esc(p.limitation || "Без обмежень")}</div>
          ${p.replacement_name ? `<button class="btn btn-ghost btn-sm" style="margin-top:4px;" onclick="replacePortal(${jsAttr(p.id)})">Замінити на ${esc(p.replacement_name)}</button>` : ""}
        </td>
        <td><span class="${sb.cls}">${esc(sb.label)}</span></td>
        <td>
          <div class="action-bar" style="gap:4px;flex-wrap:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(p.id)})" title="Запустити ТІЛЬКИ цей майданчик">Запуск</button>
            <button class="btn btn-ghost btn-sm" onclick="deletePortal(${jsAttr(p.id)})" title="Видалити">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="8" class="muted">Майданчиків за фільтром не знайдено</td></tr>`;
  updateSelectionUi();
}

async function inspectPortalUrl() {
  const inp = document.getElementById("inspectUrlInput");
  const btn = document.getElementById("inspectUrlBtn");
  const box = document.getElementById("inspectResultBox");
  const url = (inp?.value || "").trim();
  if (!url) return showToast("Введіть URL порталу для перевірки");
  if (btn) { btn.disabled = true; btn.textContent = "Аналіз..."; }
  try {
    const res = await api("/api/portals/inspect-url", { method: "POST", body: JSON.stringify({ url }) });
    const fields = (res.sample_fields || []).map(f => f.label || f.name || f.tag).filter(Boolean).slice(0, 8);
    box.classList.remove("hidden");
    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
        <strong>${esc(res.title || res.url)}</strong>
        <span class="tag solid">HTTP ${Number(res.http_status || 0)} · Полів: ${Number(res.inputs_count || 0)}</span>
      </div>
      <div>${esc(res.summary)}</div>
      ${fields.length ? `<div class="muted" style="margin-top:5px;">Знайдені поля: ${esc(fields.join(", "))}</div>` : ""}
    `;
  } catch (e) { showToast(e.message); }
  finally {
    if (btn) { btn.disabled = false; btn.textContent = "Перевірити URL"; }
  }
}

async function deletePortal(pid) {
  try {
    await api(`/api/portals/${encodeURIComponent(pid)}`, { method: "DELETE" });
    showToast("Майданчик видалено з реєстру");
    refreshState();
  } catch (e) { showToast(e.message); }
}

let lastDiscovered = [];
async function runDiscovery() {
  const btn = document.getElementById("discRunBtn");
  btn.disabled = true;
  btn.textContent = "Пошук...";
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
        <td><strong>${esc(c.name)}</strong><br/><a href="${esc(safeUrl(c.submit_url))}" target="_blank" rel="noopener" style="font-size:11.5px;">${esc(c.submit_url)}</a></td>
        <td>${esc(c.country)}<br/><span class="tag">${esc(c.category)}</span></td>
        <td><strong>${esc(c.cost)}</strong><div class="muted">${esc(c.terms)}</div></td>
        <td><span class="tag white">${esc(c.source || "Каталог")}</span>${c.http_status !== undefined ? `<div class="muted">HTTP: ${c.http_status || "timeout"}</div>` : ""}</td>
        <td><button class="btn btn-sm" id="discAddBtn-${idx}" onclick="approveDiscovered(${idx})">+ До реєстру</button></td>
      </tr>
    `).join("") || `<tr><td colspan="5" class="muted">Нових майданчиків не знайдено</td></tr>`;
    showToast(`Знайдено кандидатів: ${lastDiscovered.length}`);
  } catch (e) { showToast(e.message); }
  finally { btn.disabled = false; btn.textContent = "Знайти майданчики"; }
}

async function approveDiscovered(idx) {
  const item = lastDiscovered[idx];
  if (!item) return;
  const btn = document.getElementById(`discAddBtn-${idx}`);
  if (btn) btn.disabled = true;
  try {
    await api("/api/portals", { method: "POST", body: JSON.stringify(item) });
    if (btn) btn.textContent = "Додано";
    showToast(`Додано до реєстру: ${item.name}`);
    refreshState();
  } catch (e) {
    if (btn) btn.disabled = false;
    showToast(e.message);
  }
}

// ==================== ПОМИЛКИ ТА ЛОГИ ====================
function renderErrorsAndLogs() {
  const errs = appState.errors || [];
  const portalIds = new Set((appState.portals || []).map(p => p.id));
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
        ${e.screenshot_path ? `<button class="btn btn-ghost btn-sm" onclick="openScreenshotModal(${jsAttr(safeUrl(e.screenshot_path))})">Скріншот</button>` : ""}
        ${portalIds.has(e.portal_id) ? `<button class="btn btn-ghost btn-sm" onclick="runSinglePortal(${jsAttr(e.portal_id)})">Повторити</button>` : ""}
        ${!e.resolved ? `<button class="btn btn-sm" onclick="markErrorResolved(${Number(e.id)})">Вирішено</button>` : `<span class="tag solid">Вирішено</span>`}
      </div>
    </div>
  `).join("") : `<div class="muted">Помилок поки немає.</div>`;

  const logs = appState.logs || [];
  document.getElementById("fullLogsBody").innerHTML = logs.map(l => `
    <tr><td class="muted" style="white-space:nowrap;">${formatTs(l.created_ts)}</td><td><strong>${esc(l.portal_name)}</strong></td><td><span class="tag ${l.level === "error" ? "dashed" : "white"}">${esc(logLevelLabel(l.level))}</span></td><td>${esc(l.message)}</td></tr>
  `).join("") || `<tr><td colspan="4" class="muted">Журнал порожній</td></tr>`;
}

async function markErrorResolved(id) { try { await api(`/api/errors/${id}/resolve`, { method: "POST" }); refreshState(); } catch (e) { showToast(e.message); } }
async function clearErrors() { try { await api("/api/errors", { method: "DELETE" }); showToast("Журнал помилок очищено"); refreshState(); } catch (e) { showToast(e.message); } }
async function clearLogs() { try { await api("/api/logs", { method: "DELETE" }); showToast("Логи очищено"); refreshState(); } catch (e) { showToast(e.message); } }

// ==================== АДАПТЕРИ ТА ЕКСПОРТ ====================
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
  const fm = p.field_mapping || {};
  const sumEl = document.getElementById("inspectorHumanSummary");
  if (sumEl) {
    sumEl.innerHTML =
      `<strong>${esc(p.name)}</strong> (${esc(p.country)})<br/>` +
      `Спосіб роботи: <strong>${esc(p.method)}</strong> · Мова: <strong>${esc((p.lang || "es").toUpperCase())}</strong> · Ліміт фото: <strong>${Number(fm.max_photos || 15)}</strong><br/>` +
      `URL подачі: <a href="${esc(safeUrl(p.submit_url))}" target="_blank" rel="noopener">${esc(p.submit_url)}</a>` +
      (p.limitation ? `<div class="muted" style="margin-top:4px;">Особливості: ${esc(p.limitation)}</div>` : "");
  }
  document.getElementById("inspectorBox").textContent = JSON.stringify({
    id: p.id, name: p.name, country: p.country, method: p.method,
    submit_url: p.submit_url, lang: p.lang, limitation: p.limitation,
    replacement: p.replacement_name, field_mapping: fm,
  }, null, 2);
}

async function addCustomPortal() {
  const msg = document.getElementById("npStatusMsg");
  msg.textContent = "";
  const rawMap = (document.getElementById("npMapping")?.value || "").trim();
  let mapping = { max_photos: 15 };
  if (rawMap) {
    try { mapping = JSON.parse(rawMap); }
    catch { msg.textContent = "Помилка в JSON мапінгу"; return; }
  }
  try {
    const res = await api("/api/portals", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("npName").value.trim(),
        country: (document.getElementById("npCountry")?.value || "").trim() || "Європа",
        category: document.getElementById("npCategory")?.value || "Портал нерухомості",
        method: document.getElementById("npMethod")?.value || "Playwright Form",
        submit_url: document.getElementById("npUrl").value.trim(),
        lang: document.getElementById("npLang")?.value || "es",
        field_mapping: mapping,
      }),
    });
    document.getElementById("npName").value = "";
    document.getElementById("npUrl").value = "";
    selectedPortalIds.add(res.portal.id);
    persistSelectedPortals();
    showToast(`Сайт «${res.portal.name}» додано та обрано для запуску`);
    refreshState();
  } catch (e) { msg.textContent = e.message; showToast(e.message); }
}

function exportMasterXlsx() { window.location.href = `/api/export/master_report.xlsx?listing_id=${encodeURIComponent(activeListingId || "")}`; }
function exportCSV() { if (!activeListingId) return showToast("Оберіть картку"); window.location.href = `/api/export/report.csv?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportJSON() { if (!activeListingId) return showToast("Оберіть картку"); window.location.href = `/api/export/report.json?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportKyeroXML() { if (!activeListingId) return showToast("Оберіть картку"); window.location.href = `/api/export/kyero.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function exportOpenImmoXML() { if (!activeListingId) return showToast("Оберіть картку"); window.location.href = `/api/export/openimmo.xml?listing_id=${encodeURIComponent(activeListingId)}`; }
function downloadPlaywrightScript() {
  const pid = document.getElementById("inspectorSelect")?.value;
  if (!pid || !activeListingId) return showToast("Оберіть картку та майданчик");
  window.location.href = `/api/export/playwright/${encodeURIComponent(pid)}.py?listing_id=${encodeURIComponent(activeListingId)}`;
}

// ==================== НАЛАШТУВАННЯ ТА БЕКАП ====================
function hydrateSettings() {
  const s = appState?.settings || {};
  document.getElementById("sCdpUrl").value = s.cdp_url || "http://127.0.0.1:9222";
  document.getElementById("sTypingSpeed").value = s.typing_speed || "normal";
  document.getElementById("sBrowserMode").value = s.browser_mode || "cdp_or_visible";
  document.getElementById("sExcluded").value = s.excluded_keywords || "idealista,fotocasa";
  document.getElementById("sDryRun").checked = s.dry_run === "1";
  document.getElementById("sGeminiHint").textContent = s.gemini_api_key_set === "1"
    ? "Ключ збережено на сервері."
    : "Ключ не задано — використовується вбудований DOM-аналізатор і Content Studio без API.";
  renderExtensionCardStatus();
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
    showToast("Налаштування збережено");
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
    showToast(`Відновлено: об'єктів ${res.restored.listings}, публікацій ${res.restored.publications}`);
    refreshState(true);
  } catch (e) { showToast("Помилка відновлення: " + e.message); }
  event.target.value = "";
}

// ==================== МОДАЛКА ====================
function openScreenshotModal(url) {
  const isDataImg = /^data:image\/(jpeg|jpg|png|webp);base64,/i.test(String(url || ""));
  const safe = isDataImg ? url : safeUrl(url);
  if (safe === "#") return showToast("Зображення недоступне");
  document.getElementById("modalTitle").textContent = "Перегляд зображення";
  document.getElementById("modalBody").innerHTML = `<img src="${esc(safe)}" style="width:100%;border-radius:10px;border:1px solid var(--green-border);" onerror="this.outerHTML='<div class=muted>Файл зображення недоступний.</div>'" />`;
  document.getElementById("modalBackdrop").classList.remove("hidden");
}

function closeModal() { document.getElementById("modalBackdrop").classList.add("hidden"); }

// ==================== ІНІЦІАЛІЗАЦІЯ ====================
document.addEventListener("DOMContentLoaded", () => {
  const savedMode = localStorage.getItem("vl_run_mode");
  const modeSel = document.getElementById("runTargetMode");
  if (modeSel) {
    if (savedMode === "extension" || savedMode === "local_playwright") {
      modeSel.value = savedMode;
    } else {
      modeSel.value = "extension";
      saveUiPref("vl_run_mode", "extension");
    }
  }
  const savedSub = localStorage.getItem("vl_portals_subtab");
  if (savedSub) switchPortalsSubTab(savedSub);

  pingChromeExtension(600);

  document.querySelectorAll("input, textarea").forEach(el => {
    if (!el.getAttribute("autocomplete")) el.setAttribute("autocomplete", "off");
  });

  const cardPage = document.getElementById("page-card");
  if (cardPage) {
    const markDirtyIfCardField = (e) => {
      if (e.target && (e.target.id === "photoFileInput" || e.target.id === "importListingUrl")) return;
      setCardDirty(true);
    };
    cardPage.addEventListener("input", markDirtyIfCardField);
    cardPage.addEventListener("change", markDirtyIfCardField);
  }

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
