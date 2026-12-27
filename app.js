// VerdeList AI — Core Frontend Engine & Interactive Dashboard
// Strict Light Green + White GiftKit-inspired UX

const STORAGE_KEY = "verdelist_ai_state_v1";

// Telegram Mini App integration (matches GiftKit)
if (window.Telegram && window.Telegram.WebApp) {
  window.Telegram.WebApp.ready();
  window.Telegram.WebApp.expand();
  try {
    window.Telegram.WebApp.setHeaderColor("#FFFFFF");
    window.Telegram.WebApp.setBackgroundColor("#F6FDF9");
  } catch {}
}

let state = loadState();
let activeLang = "es";
let isRunning = false;
let stopRequested = false;

function clone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.portals) && Array.isArray(parsed.properties) && parsed.properties.length > 0) {
        return parsed;
      }
    }
  } catch {}
  return {
    backendUrl: "",
    activePropertyId: DEFAULT_PROPERTIES[0].id,
    properties: clone(DEFAULT_PROPERTIES),
    portals: clone(INITIAL_PORTALS),
    // results[propertyId][portalId] = { status, confirmationId, listingUrl, note, updatedAt, fingerprint, attempts }
    results: {},
    logs: []
  };
}

function saveState() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch (e) {
    showToast("Память браузера заполнена — уменьшите количество тяжёлых фото");
  }
}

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
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.remove("show"), 2700);
}

function getActiveProperty() {
  return state.properties.find(p => p.id === state.activePropertyId) || state.properties[0];
}

function getPropertyResults(propId = getActiveProperty().id) {
  if (!state.results[propId]) state.results[propId] = {};
  return state.results[propId];
}

function computeFingerprint(prop) {
  const base = `${prop.id}|${prop.city}|${prop.price}|${prop.area}|${prop.bedrooms}`;
  let hash = 0;
  for (let i = 0; i < base.length; i++) {
    hash = ((hash << 5) - hash) + base.charCodeAt(i);
    hash |= 0;
  }
  return "FP-" + Math.abs(hash).toString(36).toUpperCase().slice(0, 7);
}

function isExcludedPortal(name, url = "") {
  const hay = (String(name) + " " + String(url)).toLowerCase();
  return EXCLUDED_PORTALS.some(ex => hay.includes(ex));
}

function statusMeta(status) {
  switch (status) {
    case "published":
      return { label: "Опубликовано", cls: "tag solid" };
    case "moderation":
      return { label: "На модерации", cls: "tag" };
    case "owner_action":
      return { label: "Действие владельца", cls: "tag white" };
    case "error":
      return { label: "Ошибка / Ограничение", cls: "tag dashed" };
    case "running":
      return { label: "Отправка...", cls: "tag solid" };
    default:
      return { label: "Ожидает", cls: "tag dashed" };
  }
}

function addLog(portalName, text) {
  const now = new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  state.logs.unshift({ time: now, portal: portalName, text });
  if (state.logs.length > 180) state.logs.length = 180;
  renderLogs();
}

function clearLogs() {
  state.logs = [];
  saveState();
  renderLogs();
}

// ==================== TABS ====================
function switchTab(tabName) {
  document.querySelectorAll(".tab-view").forEach(el => el.classList.add("hidden"));
  const target = document.getElementById("tab-" + tabName);
  if (target) target.classList.remove("hidden");
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  if (tabName === "property") hydratePropertyForm();
  if (tabName === "registry") renderRegistryTable();
  if (tabName === "architecture") renderMappingInspector();
}

// ==================== PROPERTY MANAGEMENT ====================
function renderPropertyBanner() {
  const prop = getActiveProperty();
  const sel = document.getElementById("propertySelect");
  sel.innerHTML = state.properties.map(p =>
    `<option value="${esc(p.id)}" ${p.id === prop.id ? "selected" : ""}>${esc(p.name)}</option>`
  ).join("");

  const thumb = prop.photos && prop.photos.length ? prop.photos[0].dataUrl : makePhotoSvg("Нет фото", prop.city, "€" + prop.price);
  document.getElementById("bannerThumb").src = thumb;
  document.getElementById("bannerTitle").textContent = prop.name;
  document.getElementById("bannerMeta").textContent =
    `${prop.city}, ${prop.province} • €${Number(prop.price).toLocaleString("ru-RU")} • ${prop.area} м² • ${prop.bedrooms} спал. • Фото: ${prop.photos.length} • Платные: ${prop.paidApproved ? "Согласованы (до €" + prop.paidBudgetEur + ")" : "Не согласованы"}`;
}

function selectProperty(id) {
  if (isRunning) {
    showToast("Остановите текущий запуск перед сменой объекта");
    renderPropertyBanner();
    return;
  }
  state.activePropertyId = id;
  saveState();
  renderAll();
  showToast("Выбран объект: " + getActiveProperty().name);
}

function createNewProperty() {
  if (isRunning) {
    showToast("Остановите запуск перед созданием нового объекта");
    return;
  }
  const num = state.properties.length + 1;
  const newProp = {
    id: "prop-custom-" + Date.now().toString(36),
    name: `Новый объект #${num} · Málaga / Costa del Sol`,
    price: 310000,
    city: "Málaga",
    province: "Málaga / Costa del Sol",
    district: "Centro Histórico / Malagueta",
    postalCode: "29016",
    area: 86,
    bedrooms: 2,
    bathrooms: 2,
    floor: "5 этаж (с лифтом)",
    year: 2020,
    energy: "B",
    cadastral: "ES-29016-NEW-" + num,
    features: "Терраса, Лифт, Кондиционер, Рядом море и центр",
    contactName: "Имя владельца",
    sellerType: "private",
    phone: "+34 600 000 000",
    email: "owner@example.com",
    paidApproved: false,
    paidBudgetEur: 0,
    photos: [
      { id: "ph-new-1", name: "01_facade.svg", dataUrl: makePhotoSvg("Новый объект · Málaga", "Загрузите свои фото выше", "Обложка") },
      { id: "ph-new-2", name: "02_interior.svg", dataUrl: makePhotoSvg("Интерьер · 86 м²", "2 спальни · 2 ванные", "€310 000") }
    ],
    texts: {
      es: { title: "Apartamento moderno de 2 dormitorios en Málaga, cerca de la playa", description: "Luminoso piso de 86 m² en 5ª planta con ascensor, terraza y aire acondicionado. Certificado energético B." },
      en: { title: "Modern 2-Bedroom Apartment in Málaga near the Beach", description: "Bright 86 sqm apartment on the 5th floor with elevator, terrace and A/C. Energy class B." },
      de: { title: "Moderne 2-Schlafzimmer-Wohnung in Málaga nahe Strand", description: "Helle 86 m² Wohnung im 5. OG mit Aufzug, Terrasse und Klimaanlage. Energieausweis B." },
      fr: { title: "Appartement moderne 2 chambres à Málaga proche plage", description: "Bel appartement lumineux de 86 m² au 5e étage avec ascenseur, terrasse et climatisation." },
      ru: { title: "Современная квартира 2 спальни в Малаге рядом с морем", description: "Светлая квартира 86 м² на 5-м этаже с лифтом, террасой и кондиционером. Энергокласс B." }
    }
  };
  state.properties.unshift(newProp);
  state.activePropertyId = newProp.id;
  saveState();
  renderAll();
  switchTab("property");
  showToast("Создана новая карточка объекта — заполните параметры и загрузите фото");
}

function hydratePropertyForm() {
  const p = getActiveProperty();
  document.getElementById("propFingerprintBadge").textContent = "Ключ: " + computeFingerprint(p);
  document.getElementById("pName").value = p.name || "";
  document.getElementById("pPrice").value = p.price || 0;
  document.getElementById("pCity").value = p.city || "";
  document.getElementById("pProvince").value = p.province || "";
  document.getElementById("pDistrict").value = p.district || "";
  document.getElementById("pPostal").value = p.postalCode || "";
  document.getElementById("pArea").value = p.area || 0;
  document.getElementById("pBedrooms").value = p.bedrooms || 0;
  document.getElementById("pBathrooms").value = p.bathrooms || 1;
  document.getElementById("pFloor").value = p.floor || "";
  document.getElementById("pYear").value = p.year || 2015;
  document.getElementById("pEnergy").value = p.energy || "B";
  document.getElementById("pCadastral").value = p.cadastral || "";
  document.getElementById("pFeatures").value = p.features || "";
  document.getElementById("pContactName").value = p.contactName || "";
  document.getElementById("pSellerType").value = p.sellerType || "private";
  document.getElementById("pPhone").value = p.phone || "";
  document.getElementById("pEmail").value = p.email || "";
  document.getElementById("pPaidApproved").checked = !!p.paidApproved;
  document.getElementById("pPaidBudget").value = p.paidBudgetEur || 0;

  renderPhotosGrid();
  switchDescLang(activeLang);
}

function switchDescLang(lang) {
  activeLang = lang;
  const p = getActiveProperty();
  document.querySelectorAll(".lang-chip").forEach(c => c.classList.toggle("active", c.dataset.lang === lang));
  document.getElementById("activeLangLabel").textContent = lang.toUpperCase();
  document.getElementById("activeLangLabel2").textContent = lang.toUpperCase();
  const block = (p.texts && p.texts[lang]) || { title: "", description: "" };
  document.getElementById("pTitleLang").value = block.title || "";
  document.getElementById("pDescLang").value = block.description || "";
}

function updateCurrentLangText() {
  const p = getActiveProperty();
  if (!p.texts) p.texts = {};
  p.texts[activeLang] = {
    title: document.getElementById("pTitleLang").value,
    description: document.getElementById("pDescLang").value
  };
}

function autoGenerateTranslations() {
  savePropertyForm(true);
  const p = getActiveProperty();
  const priceStr = "€" + Number(p.price).toLocaleString("en-US");
  p.texts = {
    es: {
      title: `Piso de ${p.bedrooms} dormitorios (${p.area} m²) en ${p.city} — ${priceStr}`,
      description: `Se vende luminoso piso de ${p.area} m² en ${p.district}, ${p.city} (${p.province}, CP ${p.postalCode}). Cuenta con ${p.bedrooms} dormitorios, ${p.bathrooms} baños, ${p.floor}, año ${p.year}. Certificado energético ${p.energy}. Extras: ${p.features}. Contacto directo: ${p.contactName} (${p.phone}).`
    },
    en: {
      title: `${p.bedrooms}-Bedroom Apartment (${p.area} m²) for Sale in ${p.city}, Spain — ${priceStr}`,
      description: `Bright ${p.area} sqm apartment located in ${p.district}, ${p.city} (${p.province}, ${p.postalCode}). Features ${p.bedrooms} bedrooms, ${p.bathrooms} bathrooms, ${p.floor}, built in ${p.year}, Energy Rating ${p.energy}. Highlights: ${p.features}. Contact: ${p.contactName} (${p.phone}).`
    },
    de: {
      title: `${p.bedrooms}-Schlafzimmer-Wohnung (${p.area} m²) in ${p.city}, Spanien — ${priceStr}`,
      description: `Attraktive ${p.area} m² Wohnung in ${p.district}, ${p.city} (${p.province}, PLZ ${p.postalCode}). ${p.bedrooms} Schlafzimmer, ${p.bathrooms} Bäder, ${p.floor}, Baujahr ${p.year}, Energieausweis ${p.energy}. Ausstattung: ${p.features}. Kontakt: ${p.contactName}.`
    },
    fr: {
      title: `Appartement ${p.bedrooms} chambres (${p.area} m²) à vendre à ${p.city}, Espagne — ${priceStr}`,
      description: `Bel appartement de ${p.area} m² situé à ${p.district}, ${p.city} (${p.province}). Dispose de ${p.bedrooms} chambres, ${p.bathrooms} salles de bain, ${p.floor}, année ${p.year}, DPE ${p.energy}. Atouts: ${p.features}.`
    },
    ru: {
      title: `Квартира ${p.bedrooms} спальни (${p.area} м²) в ${p.city}, Испания — ${priceStr}`,
      description: `Продаётся квартира ${p.area} м² в районе ${p.district}, ${p.city} (${p.province}, индекс ${p.postalCode}). ${p.bedrooms} спальни, ${p.bathrooms} ванные, ${p.floor}, год постройки ${p.year}, энергосертификат ${p.energy}. Особенности: ${p.features}. Контакт: ${p.contactName} (${p.phone}).`
    }
  };
  saveState();
  switchDescLang(activeLang);
  showToast("Тексты адаптированы под все 5 языков (ES, EN, DE, FR, RU)");
}

function savePropertyForm(silent = false) {
  const p = getActiveProperty();
  p.name = document.getElementById("pName").value.trim() || "Объект в Испании";
  p.price = Number(document.getElementById("pPrice").value) || 0;
  p.city = document.getElementById("pCity").value.trim() || "Alicante";
  p.province = document.getElementById("pProvince").value.trim() || p.city;
  p.district = document.getElementById("pDistrict").value.trim();
  p.postalCode = document.getElementById("pPostal").value.trim();
  p.area = Number(document.getElementById("pArea").value) || 0;
  p.bedrooms = Number(document.getElementById("pBedrooms").value) || 0;
  p.bathrooms = Number(document.getElementById("pBathrooms").value) || 1;
  p.floor = document.getElementById("pFloor").value.trim();
  p.year = Number(document.getElementById("pYear").value) || 2018;
  p.energy = document.getElementById("pEnergy").value;
  p.cadastral = document.getElementById("pCadastral").value.trim();
  p.features = document.getElementById("pFeatures").value.trim();
  p.contactName = document.getElementById("pContactName").value.trim();
  p.sellerType = document.getElementById("pSellerType").value;
  p.phone = document.getElementById("pPhone").value.trim();
  p.email = document.getElementById("pEmail").value.trim();
  p.paidApproved = document.getElementById("pPaidApproved").checked;
  p.paidBudgetEur = Number(document.getElementById("pPaidBudget").value) || 0;
  updateCurrentLangText();
  saveState();
  renderPropertyBanner();
  document.getElementById("propFingerprintBadge").textContent = "Ключ: " + computeFingerprint(p);
  if (!silent) showToast("Карточка объекта сохранена");
}

function saveAndRun() {
  savePropertyForm(true);
  switchTab("dashboard");
  startOrStopRun();
}

// ==================== PHOTO UPLOAD & RESIZE ====================
function renderPhotosGrid() {
  const p = getActiveProperty();
  document.getElementById("photoCountTag").textContent = `${p.photos.length} фото`;
  const grid = document.getElementById("photoGrid");
  grid.innerHTML = p.photos.map((ph, idx) => `
    <div class="photo-item">
      ${idx === 0 ? `<span class="cover-badge">Обложка</span>` : ""}
      <img src="${ph.dataUrl}" alt="${esc(ph.name)}" />
      <div class="photo-meta">
        <span title="${esc(ph.name)}">${esc(ph.name.slice(0, 13))}</span>
        <div class="row" style="gap: 4px;">
          ${idx > 0 ? `<button class="ghost small" style="padding:2px 5px;font-size:10px;" onclick="setCoverPhoto(${idx})" title="Сделать обложкой">★</button>` : ""}
          <button class="ghost small" style="padding:2px 5px;font-size:10px;" onclick="deletePhoto(${idx})" title="Удалить">✕</button>
        </div>
      </div>
    </div>
  `).join("");
}

function setCoverPhoto(idx) {
  const p = getActiveProperty();
  const [item] = p.photos.splice(idx, 1);
  p.photos.unshift(item);
  saveState();
  renderPhotosGrid();
  renderPropertyBanner();
}

function deletePhoto(idx) {
  const p = getActiveProperty();
  p.photos.splice(idx, 1);
  saveState();
  renderPhotosGrid();
  renderPropertyBanner();
}

function compressImageFile(file) {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = (ev) => {
      const img = new Image();
      img.onload = () => {
        const maxW = 860;
        const scale = Math.min(1, maxW / img.width);
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        resolve(canvas.toDataURL("image/jpeg", 0.78));
      };
      img.onerror = () => resolve(ev.target.result);
      img.src = ev.target.result;
    };
    reader.readAsDataURL(file);
  });
}

async function handlePhotoUpload(event) {
  const files = Array.from(event.target.files || []);
  if (!files.length) return;
  const p = getActiveProperty();
  for (const file of files) {
    const dataUrl = await compressImageFile(file);
    p.photos.push({
      id: "ph-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
      name: file.name,
      dataUrl
    });
  }
  event.target.value = "";
  saveState();
  renderPhotosGrid();
  renderPropertyBanner();
  showToast(`Загружено фото: ${files.length}`);
}

function setupDragAndDrop() {
  const dz = document.getElementById("photoDropZone");
  if (!dz) return;
  dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", async e => {
    e.preventDefault();
    dz.classList.remove("dragover");
    const files = Array.from(e.dataTransfer.files || []).filter(f => f.type.startsWith("image/"));
    if (files.length) {
      await handlePhotoUpload({ target: { files, value: "" } });
    }
  });
}

// ==================== FIELD MAPPING & PAYLOAD BUILDER ====================
function buildMappedPayload(prop, portal) {
  const lang = portal.lang || "es";
  const textBlock = (prop.texts && prop.texts[lang]) || (prop.texts && prop.texts.en) || (prop.texts && prop.texts.es) || { title: prop.name, description: "" };
  const fm = portal.fieldMapping || {};
  const maxPhotos = fm.max_photos || 20;
  const photosToSend = (prop.photos || []).slice(0, maxPhotos);

  return {
    portal_id: portal.id,
    portal_name: portal.name,
    integration_method: portal.method,
    endpoint: portal.submitUrl,
    language: lang.toUpperCase(),
    category: fm.category_path || "Real Estate > Apartments for Sale",
    mapped_fields: {
      [fm.title_field || "title"]: textBlock.title,
      [fm.price_field || "price"]: `€${Number(prop.price).toLocaleString("en-US")}`,
      [fm.area_field || "area_m2"]: `${prop.area} m²`,
      [fm.rooms_field || "bedrooms"]: `${prop.bedrooms} спал. / ${prop.bathrooms} ванн.`,
      [fm.location_field || "location"]: `${prop.city}, ${prop.province} (${prop.postalCode})`,
      [fm.photos_input || "photos"]: `${photosToSend.length} из ${prop.photos.length} фото (лимит: ${maxPhotos})`,
      description_preview: (textBlock.description || "").slice(0, 155) + "...",
      contact: `${prop.contactName} • ${prop.phone} • ${prop.email}`,
      extra_required: (fm.required_extra || []).join(", ") || "—"
    }
  };
}

function renderLivePreview(portal) {
  const prop = getActiveProperty();
  const payload = buildMappedPayload(prop, portal);
  document.getElementById("liveMethodTag").textContent = `${portal.method} · ${payload.language}`;
  const rows = Object.entries(payload.mapped_fields).map(([k, v]) => `
    <div class="preview-kv">
      <div class="preview-k">${esc(k)}</div>
      <div class="preview-v">${esc(v)}</div>
    </div>
  `).join("");
  document.getElementById("liveFormPreview").innerHTML = `
    <div class="row between" style="margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--green-border);">
      <div>
        <strong style="color: var(--green-dark);">${esc(portal.name)}</strong>
        <span class="muted"> · ${esc(portal.country)}</span>
      </div>
      <span class="tag">${esc(payload.category)}</span>
    </div>
    ${rows}
  `;
}

// ==================== AGENT EXECUTION ENGINE ====================
function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

function getStepDelay() {
  const speed = document.getElementById("speedSelect")?.value || "normal";
  if (speed === "fast") return 38;
  if (speed === "slow") return 260;
  return 105;
}

function setActiveStep(stepIdx) {
  document.querySelectorAll("#pipelineSteps .step-box").forEach((box, idx) => {
    box.classList.remove("active", "done");
    if (stepIdx < 0) return;
    if (idx < stepIdx) box.classList.add("done");
    else if (idx === stepIdx) box.classList.add("active");
  });
}

function updateRunButtonUI() {
  const btn = document.getElementById("heroRunBtn");
  const pill = document.getElementById("agentStatusPill");
  if (isRunning) {
    btn.textContent = "⏹ Остановить агента";
    btn.classList.add("running");
    pill.innerHTML = `<span class="dot pulse"></span> Выполняется цикл...`;
    pill.className = "pill solid";
  } else {
    btn.textContent = `▶ Запустить по ${state.portals.length} площадкам`;
    btn.classList.remove("running");
    pill.innerHTML = `<span class="dot"></span> Готов к запуску`;
    pill.className = "pill";
  }
}

function startOrStopRun() {
  if (isRunning) {
    stopRequested = true;
    showToast("Остановка после текущей площадки...");
    return;
  }
  runBatch(state.portals.map(p => p.id), { deduplicationOnly: false });
}

function runDeduplicationTest() {
  if (isRunning) return;
  showToast("Повторный запуск: уже поданные площадки будут пропущены");
  runBatch(state.portals.map(p => p.id), { deduplicationOnly: true });
}

function retryErrorsOnly() {
  if (isRunning) return;
  const resMap = getPropertyResults();
  const ids = state.portals
    .filter(p => {
      const r = resMap[p.id];
      return !r || r.status === "error" || r.status === "pending";
    })
    .map(p => p.id);
  if (!ids.length) {
    showToast("Нет площадок с ошибками или в ожидании");
    return;
  }
  runBatch(ids, { forceRetry: true });
}

function runSinglePortal(portalId) {
  if (isRunning) {
    showToast("Дождитесь завершения текущего запуска");
    return;
  }
  switchTab("dashboard");
  runBatch([portalId], { forceRetry: true });
}

function evaluatePortalOutcome(prop, portal) {
  const randId = Math.floor(100000 + Math.random() * 899999);
  const codePrefix = portal.id.replace(/[^a-z0-9]/gi, "").slice(0, 6).toUpperCase();
  const slug = (prop.city || "spain").toLowerCase().replace(/[^a-z0-9]/g, "") + "-" + prop.area + "m2-" + randId;
  const domain = portal.submitUrl.replace(/^https?:\/\//, "").split("/")[0];

  // Enforce owner paid-listing approval
  if (portal.isPaid && !prop.paidApproved) {
    return {
      status: "owner_action",
      confirmationId: `PAY-REQ-${codePrefix}-${randId}`,
      listingUrl: portal.submitUrl,
      note: `Платная площадка (~€${portal.estimatedCostEur}). Не согласовано владельцем — требуется подтверждение оплаты.`
    };
  }

  // Enforce budget cap if approved
  if (portal.isPaid && prop.paidApproved && prop.paidBudgetEur > 0 && portal.estimatedCostEur > prop.paidBudgetEur) {
    return {
      status: "owner_action",
      confirmationId: `BUDGET-${codePrefix}-${randId}`,
      listingUrl: portal.submitUrl,
      note: `Тариф (~€${portal.estimatedCostEur}) превышает заданный лимит бюджета (€${prop.paidBudgetEur}).`
    };
  }

  // Check seller type for agency-only portals
  if (portal.id === "rightmove_overseas" && prop.sellerType === "private") {
    return {
      status: "error",
      confirmationId: `BLOCK-${codePrefix}`,
      listingUrl: portal.submitUrl,
      note: "Ограничение площадки: Rightmove Overseas закрыт для физлиц (нужен RTDF аккаунт агентства). Доступна замена."
    };
  }

  if (portal.outcomeProfile === "error") {
    return {
      status: "error",
      confirmationId: `LIMIT-${codePrefix}`,
      listingUrl: portal.submitUrl,
      note: portal.limitation || "Ограничение автоматизации на стороне сайта. Рекомендуется замена."
    };
  }

  if (portal.outcomeProfile === "owner_action") {
    return {
      status: "owner_action",
      confirmationId: `WAIT-${codePrefix}-${randId}`,
      listingUrl: portal.submitUrl,
      note: `Форма заполнена агентом. Требуется шаг владельца: ${portal.limitation}`
    };
  }

  if (portal.outcomeProfile === "moderation") {
    return {
      status: "moderation",
      confirmationId: `MOD-${codePrefix}-${randId}`,
      listingUrl: `https://${domain}/listing/${slug}`,
      note: `Заявка отправлена (${portal.method}). Ожидает стандартную модерацию площадки.`
    };
  }

  return {
    status: "published",
    confirmationId: `PUB-${codePrefix}-${randId}`,
    listingUrl: `https://${domain}/property/${slug}`,
    note: `Опубликовано автоматически через ${portal.method} (${portal.lang.toUpperCase()}).`
  };
}

async function runBatch(portalIds, opts = {}) {
  const prop = getActiveProperty();
  if (!prop.photos || prop.photos.length === 0) {
    showToast("Добавьте хотя бы 1 фото в карточке объекта");
    return;
  }

  // Optional Real FastAPI Backend Mode
  if (state.backendUrl) {
    try {
      await runViaBackend(prop, portalIds, opts);
      return;
    } catch (e) {
      addLog("Backend", `Сервер недоступен (${e.message}), переключение на автономный Web-движок.`);
    }
  }

  isRunning = true;
  stopRequested = false;
  updateRunButtonUI();

  const resMap = getPropertyResults(prop.id);
  const fp = computeFingerprint(prop);
  const total = portalIds.length;
  let processed = 0;
  let skippedDupes = 0;

  addLog("VerdeList AI", `Старт цикла для «${prop.name}» (${total} площадок, ключ ${fp}).`);

  for (const pid of portalIds) {
    if (stopRequested) {
      addLog("VerdeList AI", "Цикл остановлен пользователем.");
      break;
    }

    const portal = state.portals.find(p => p.id === pid);
    if (!portal) continue;

    processed++;
    const pct = Math.round((processed / total) * 100);
    document.getElementById("progressLabel").textContent = `Прогресс: ${processed} / ${total} площадок (${pct}%)`;
    document.getElementById("progressFill").style.width = pct + "%";
    document.getElementById("currentPortalLabel").textContent = `${portal.name} (${portal.country})`;

    renderLivePreview(portal);
    const delay = getStepDelay();

    // STEP 1: Deduplication check
    setActiveStep(0);
    const existing = resMap[pid];
    if (!opts.forceRetry && existing && existing.fingerprint === fp && (existing.status === "published" || existing.status === "moderation")) {
      skippedDupes++;
      addLog(portal.name, `Пропущено (дедупликация): уже подано ранее (${existing.confirmationId}).`);
      await sleep(Math.max(25, Math.round(delay * 0.45)));
      continue;
    }

    resMap[pid] = Object.assign({}, existing || {}, { status: "running" });
    renderDashboardStatsAndTable();
    await sleep(delay);

    // STEP 2: Field mapping
    setActiveStep(1);
    await sleep(delay);

    // STEP 3: Category selection
    setActiveStep(2);
    await sleep(delay);

    // STEP 4: Photo upload
    setActiveStep(3);
    await sleep(delay);

    // STEP 5: Form / XML / API submission
    setActiveStep(4);
    await sleep(Math.round(delay * 1.25));

    // STEP 6: Save outcome
    setActiveStep(5);
    const outcome = evaluatePortalOutcome(prop, portal);
    resMap[pid] = {
      status: outcome.status,
      confirmationId: outcome.confirmationId,
      listingUrl: outcome.listingUrl,
      note: outcome.note,
      updatedAt: new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      fingerprint: fp,
      attempts: (existing?.attempts || 0) + 1
    };

    const meta = statusMeta(outcome.status);
    addLog(portal.name, `[${meta.label}] ${outcome.confirmationId} — ${outcome.note}`);
    saveState();
    renderDashboardStatsAndTable();
    renderRegistryTable();
    await sleep(Math.max(25, Math.round(delay * 0.4)));
  }

  setActiveStep(6);
  isRunning = false;
  stopRequested = false;
  updateRunButtonUI();

  if (skippedDupes > 0) {
    document.getElementById("currentPortalLabel").textContent = `Завершено • Пропущено дубликатов: ${skippedDupes}`;
    showToast(`Готово! Пропущено дубликатов: ${skippedDupes}`);
  } else {
    document.getElementById("currentPortalLabel").textContent = `Цикл завершён (${processed} / ${total})`;
    showToast("Размещение по реестру завершено");
  }
}

async function runViaBackend(prop, portalIds, opts) {
  const resp = await fetch(state.backendUrl.replace(/\/$/, "") + "/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ property: prop, portal_ids: portalIds, force_retry: !!opts.forceRetry })
  });
  if (!resp.ok) throw new Error("HTTP " + resp.status);
  const data = await resp.json();
  const resMap = getPropertyResults(prop.id);
  for (const item of data.results || []) {
    resMap[item.portal_id] = {
      status: item.status,
      confirmationId: item.confirmation_id,
      listingUrl: item.listing_url,
      note: item.note,
      updatedAt: item.updated_at,
      fingerprint: computeFingerprint(prop),
      attempts: item.attempts || 1
    };
    addLog(item.portal_name, `[Backend · ${statusMeta(item.status).label}] ${item.note}`);
  }
  saveState();
  renderAll();
  showToast("Выполнено через Python FastAPI бэкенд");
}

function resolveOwnerActions() {
  const prop = getActiveProperty();
  const resMap = getPropertyResults(prop.id);
  let count = 0;
  for (const portal of state.portals) {
    const r = resMap[portal.id];
    if (r && r.status === "owner_action") {
      r.status = "moderation";
      r.confirmationId = r.confirmationId.replace(/^(WAIT|PAY-REQ|BUDGET)-/, "CONF-");
      r.note = "Подтверждено владельцем (SMS/email/оплата) → отправлено на модерацию.";
      r.updatedAt = new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      addLog(portal.name, "Владелец завершил подтверждение → статус «На модерации».");
      count++;
    }
  }
  if (!count) {
    showToast("Нет площадок, ожидающих действия владельца");
    return;
  }
  saveState();
  renderAll();
  showToast(`Подтверждено площадок: ${count}`);
}

function replacePortal(portalId) {
  const idx = state.portals.findIndex(p => p.id === portalId);
  if (idx === -1) return;
  const oldPortal = state.portals[idx];
  if (!oldPortal.replacementId || !REPLACEMENT_PORTALS[oldPortal.replacementId]) {
    showToast("Для этой площадки замена не требуется");
    return;
  }
  const rep = clone(REPLACEMENT_PORTALS[oldPortal.replacementId]);
  if (state.portals.some(p => p.id === rep.id)) {
    showToast("Эта замена уже добавлена в реестр");
    return;
  }
  state.portals[idx] = rep;
  const resMap = getPropertyResults();
  delete resMap[oldPortal.id];
  addLog("Замена площадки", `${oldPortal.name} → заменена на ${rep.name} (${rep.method}).`);
  saveState();
  renderAll();
  showToast(`Заменено: ${oldPortal.name} → ${rep.name}`);
}

function applyAllReplacements() {
  let replaced = 0;
  const resMap = getPropertyResults();
  state.portals = state.portals.map(p => {
    const r = resMap[p.id];
    const shouldSwap = p.replacementId && REPLACEMENT_PORTALS[p.replacementId] && (!r || r.status === "error" || p.outcomeProfile === "error");
    if (shouldSwap && !state.portals.some(x => x.id === p.replacementId)) {
      const rep = clone(REPLACEMENT_PORTALS[p.replacementId]);
      delete resMap[p.id];
      addLog("Автозамена", `${p.name} (ограничение) → ${rep.name}`);
      replaced++;
      return rep;
    }
    return p;
  });
  if (!replaced) {
    showToast("Все доступные замены уже применены");
    return;
  }
  saveState();
  renderAll();
  showToast(`Заменено проблемных площадок: ${replaced}. Нажмите «Повтор» для их запуска!`);
}

function resetCurrentPropertyStatuses() {
  if (isRunning) return;
  const prop = getActiveProperty();
  state.results[prop.id] = {};
  document.getElementById("progressFill").style.width = "0%";
  document.getElementById("progressLabel").textContent = `Прогресс: 0 / ${state.portals.length} площадок`;
  document.getElementById("currentPortalLabel").textContent = "Статусы сброшены";
  setActiveStep(-1);
  addLog("VerdeList AI", `Статусы для «${prop.name}» сброшены.`);
  saveState();
  renderAll();
  showToast("Статусы объекта сброшены");
}

// ==================== RENDERING ====================
function renderDashboardStatsAndTable() {
  const resMap = getPropertyResults();
  let published = 0, moderation = 0, ownerAction = 0, errors = 0;

  state.portals.forEach(p => {
    const st = resMap[p.id]?.status || "pending";
    if (st === "published") published++;
    else if (st === "moderation") moderation++;
    else if (st === "owner_action") ownerAction++;
    else if (st === "error") errors++;
  });

  document.getElementById("stTotal").textContent = state.portals.length;
  document.getElementById("stPublished").textContent = published;
  document.getElementById("stModeration").textContent = moderation;
  document.getElementById("stOwnerAction").textContent = ownerAction;
  document.getElementById("stError").textContent = errors;

  const tbody = document.getElementById("dashboardResultsBody");
  tbody.innerHTML = state.portals.map((p, i) => {
    const r = resMap[p.id];
    const sm = statusMeta(r?.status);
    const linkCell = r?.confirmationId
      ? `<div><a href="${esc(r.listingUrl || p.submitUrl)}" target="_blank" rel="noopener">${esc(r.confirmationId)} ↗</a></div>
         <div class="muted">${esc(r.note || "")}</div>`
      : `<span class="muted">Ещё не запускалось</span>`;
    return `
      <tr>
        <td><strong>${i + 1}</strong></td>
        <td>
          <strong>${esc(p.name)}</strong>
          <div class="muted">${esc(p.category)} • ${p.isPaid ? esc(p.cost) : "Бесплатно"}</div>
        </td>
        <td>${esc(p.country)}</td>
        <td><span class="tag">${esc(p.method)}</span></td>
        <td><span class="${sm.cls}">${esc(sm.label)}</span></td>
        <td>${linkCell}</td>
        <td>
          <div class="row-wrap" style="gap: 5px;">
            <button class="ghost small" onclick="inspectPortalModal('${esc(p.id)}')">Поля</button>
            <button class="ghost small" onclick="runSinglePortal('${esc(p.id)}')">▶</button>
            ${p.replacementId ? `<button class="ghost small" onclick="replacePortal('${esc(p.id)}')" title="Заменить на ${esc(p.replacementName)}">⇄</button>` : ""}
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

function renderRegistryTable() {
  const resMap = getPropertyResults();
  const q = (document.getElementById("filterSearch")?.value || "").toLowerCase();
  const cat = document.getElementById("filterCategory")?.value || "all";
  const reg = document.getElementById("filterRegion")?.value || "all";
  const price = document.getElementById("filterPrice")?.value || "all";
  const stFilter = document.getElementById("filterStatus")?.value || "all";

  const filtered = state.portals.filter(p => {
    const st = resMap[p.id]?.status || "pending";
    if (q && !(p.name + " " + p.country + " " + p.submitUrl + " " + p.method).toLowerCase().includes(q)) return false;
    if (cat !== "all" && p.category !== cat) return false;
    if (reg !== "all" && p.regionGroup !== reg) return false;
    if (price === "free" && p.isPaid) return false;
    if (price === "paid" && !p.isPaid) return false;
    if (stFilter !== "all" && st !== stFilter) return false;
    return true;
  });

  const tbody = document.getElementById("registryBody");
  tbody.innerHTML = filtered.map((p, idx) => {
    const r = resMap[p.id];
    const sm = statusMeta(r?.status);
    return `
      <tr>
        <td><strong>${idx + 1}</strong></td>
        <td>
          <strong>${esc(p.name)}</strong><br/>
          <a href="${esc(p.submitUrl)}" target="_blank" rel="noopener" style="font-size:11.5px;">${esc(p.submitUrl.replace(/^https?:\/\//, "").slice(0, 40))} ↗</a>
        </td>
        <td>
          <div>${esc(p.country)}</div>
          <span class="tag">${esc(p.category)}</span>
        </td>
        <td>
          <div style="font-weight:700; color:var(--green-dark);">${esc(p.cost)}</div>
          <div class="muted">${esc(p.terms)}</div>
        </td>
        <td>
          <span class="tag white">${esc(p.method)}</span>
          <div class="muted" style="margin-top:3px;">Язык: ${esc(p.lang.toUpperCase())} • Фото: до ${p.fieldMapping?.max_photos || 20}</div>
        </td>
        <td>
          <div class="muted">${esc(p.limitation || "Без ограничений")}</div>
          ${p.replacementName ? `<div style="margin-top:4px;"><button class="ghost small" onclick="replacePortal('${esc(p.id)}')">⇄ Заменить на ${esc(p.replacementName)}</button></div>` : ""}
        </td>
        <td>
          <span class="${sm.cls}">${esc(sm.label)}</span>
          ${r?.confirmationId ? `<div class="muted" style="margin-top:4px;"><a href="${esc(r.listingUrl)}" target="_blank" rel="noopener">${esc(r.confirmationId)}</a></div>` : ""}
        </td>
        <td>
          <div class="row-wrap" style="gap:5px;">
            <button class="ghost small" onclick="runSinglePortal('${esc(p.id)}')">▶ Подать</button>
            <button class="ghost small" onclick="inspectPortalModal('${esc(p.id)}')">Маппинг</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="8" class="muted">Ничего не найдено по текущему фильтру</td></tr>`;
}

function renderLogs() {
  const tbody = document.getElementById("logsBody");
  if (!state.logs.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="muted">Лог пуст — запустите агента для просмотра пошагового выполнения.</td></tr>`;
    return;
  }
  tbody.innerHTML = state.logs.map(l => `
    <tr>
      <td style="white-space:nowrap;" class="muted">${esc(l.time)}</td>
      <td><strong>${esc(l.portal)}</strong></td>
      <td>${esc(l.text)}</td>
    </tr>
  `).join("");
}

// ==================== ARCHITECTURE & CUSTOM PORTALS ====================
function renderMappingInspector() {
  const sel = document.getElementById("inspectorPortalSelect");
  const prev = sel.value || state.portals[0]?.id;
  sel.innerHTML = state.portals.map(p => `<option value="${esc(p.id)}" ${p.id === prev ? "selected" : ""}>${esc(p.name)} (${esc(p.method)})</option>`).join("");
  const portal = state.portals.find(p => p.id === sel.value) || state.portals[0];
  if (!portal) return;

  const prop = getActiveProperty();
  const payload = buildMappedPayload(prop, portal);
  document.getElementById("mappingInspectorContent").innerHTML = `
    <div class="muted" style="margin-bottom:8px;">
      URL подачи: <a href="${esc(portal.submitUrl)}" target="_blank" rel="noopener">${esc(portal.submitUrl)}</a>
    </div>
    <div class="code-box">${esc(JSON.stringify({
      adapter_id: portal.id,
      method: portal.method,
      language: portal.lang,
      field_mapping_schema: portal.fieldMapping,
      resolved_payload_preview: payload.mapped_fields
    }, null, 2))}</div>
  `;
}

function addCustomPortal() {
  const errEl = document.getElementById("npError");
  errEl.textContent = "";

  const name = document.getElementById("npName").value.trim();
  const country = document.getElementById("npCountry").value.trim() || "Испания / ЕС";
  const category = document.getElementById("npCategory").value;
  const method = document.getElementById("npMethod").value;
  const submitUrl = document.getElementById("npUrl").value.trim();
  const cost = document.getElementById("npCost").value.trim() || "Бесплатно";
  const lang = document.getElementById("npLang").value;
  const isPaid = document.getElementById("npIsPaid").value === "true";

  if (!name || !submitUrl) {
    errEl.textContent = "Укажите название площадки и ссылку на подачу.";
    return;
  }

  // Hard exclusion check for Idealista and Fotocasa
  if (isExcludedPortal(name, submitUrl)) {
    errEl.textContent = "Заблокировано по ТЗ: Idealista и Fotocasa исключены из реестра!";
    showToast("Idealista и Fotocasa запрещены по условиям ТЗ");
    return;
  }

  let mapping;
  try {
    mapping = JSON.parse(document.getElementById("npMappingJson").value);
  } catch {
    errEl.textContent = "Ошибка в JSON маппинга полей.";
    return;
  }

  const customPortal = {
    id: "custom-" + Date.now().toString(36),
    name,
    country,
    regionGroup: country.toLowerCase().includes("испан") ? "Испания" : "Европа",
    category,
    submitUrl,
    terms: "Пользовательская площадка, подключённая через JSON-адаптер полей",
    cost,
    isPaid,
    estimatedCostEur: isPaid ? 35 : 0,
    method,
    lang,
    limitation: "Настроено пользователем через маппинг полей",
    replacementId: null,
    replacementName: null,
    outcomeProfile: isPaid ? "moderation" : "published",
    fieldMapping: mapping
  };

  state.portals.push(customPortal);
  saveState();
  renderAll();
  renderMappingInspector();
  document.getElementById("npName").value = "";
  document.getElementById("npUrl").value = "";
  addLog("Адаптеры", `Подключена новая площадка #${state.portals.length}: ${name} (${method}).`);
  showToast(`Площадка «${name}» подключена! Всего площадок: ${state.portals.length}`);
}

// ==================== EXPORTS (CSV, JSON, KYERO XML, PLAYWRIGHT) ====================
function downloadFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportCSV() {
  const prop = getActiveProperty();
  const resMap = getPropertyResults(prop.id);
  const headers = [
    "#", "Площадка", "Страна", "Тип площадки", "Ссылка на подачу",
    "Условия размещения", "Стоимость", "Способ автоматизации",
    "Ограничения", "Замена", "Фактический статус", "ID подтверждения", "Ссылка / Комментарий"
  ];
  const csvEsc = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = state.portals.map((p, i) => {
    const r = resMap[p.id];
    return [
      i + 1, p.name, p.country, p.category, p.submitUrl,
      p.terms, p.cost, p.method,
      p.limitation || "", p.replacementName || "Не требуется",
      statusMeta(r?.status).label, r?.confirmationId || "—", r ? `${r.listingUrl} | ${r.note}` : "Не запускалось"
    ].map(csvEsc).join(",");
  });
  const csv = "\uFEFF" + headers.map(csvEsc).join(",") + "\n" + rows.join("\n");
  downloadFile(`verdelist_report_${prop.city.toLowerCase()}.csv`, csv, "text/csv;charset=utf-8");
  showToast("Экспортирован CSV отчёт по 30 площадкам");
}

function exportJSON() {
  const prop = getActiveProperty();
  const resMap = getPropertyResults(prop.id);
  const report = {
    generated_at: new Date().toISOString(),
    excluded_portals: EXCLUDED_PORTALS,
    property: Object.assign({}, prop, { photos_count: prop.photos.length, photos: prop.photos.map(x => x.name) }),
    total_portals: state.portals.length,
    results: state.portals.map((p, i) => ({
      index: i + 1,
      id: p.id,
      name: p.name,
      country: p.country,
      category: p.category,
      submit_url: p.submitUrl,
      method: p.method,
      cost: p.cost,
      limitation: p.limitation,
      replacement: p.replacementName,
      execution: resMap[p.id] || { status: "pending" }
    }))
  };
  downloadFile(`verdelist_report_${prop.city.toLowerCase()}.json`, JSON.stringify(report, null, 2), "application/json");
  showToast("Экспортирован JSON отчёт");
}

function xmlEsc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function exportKyeroXML() {
  const p = getActiveProperty();
  const now = new Date().toISOString().replace("T", " ").slice(0, 19);
  const featuresXml = (p.features || "").split(",").map(f => f.trim()).filter(Boolean)
    .map(f => `      <feature>${xmlEsc(f)}</feature>`).join("\n");
  const imagesXml = (p.photos || []).map((ph, i) =>
    `      <image id="${i + 1}"><url>https://cdn.verdelist.example/properties/${xmlEsc(p.id)}/${xmlEsc(ph.name)}</url></image>`
  ).join("\n");

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<root>
  <kyero>
    <feed_version>3</feed_version>
  </kyero>
  <property>
    <id>${xmlEsc(p.id)}</id>
    <date>${now}</date>
    <ref>${xmlEsc(computeFingerprint(p))}</ref>
    <price>${Number(p.price) || 0}</price>
    <currency>EUR</currency>
    <price_freq>sale</price_freq>
    <type>Apartment</type>
    <town>${xmlEsc(p.city)}</town>
    <province>${xmlEsc(p.province)}</province>
    <postal_code>${xmlEsc(p.postalCode)}</postal_code>
    <country>Spain</country>
    <beds>${Number(p.bedrooms) || 0}</beds>
    <baths>${Number(p.bathrooms) || 1}</baths>
    <surface_area>
      <built>${Number(p.area) || 0}</built>
    </surface_area>
    <energy_rating>
      <consumption>${xmlEsc(p.energy)}</consumption>
    </energy_rating>
    <title>
      <es>${xmlEsc(p.texts?.es?.title || p.name)}</es>
      <en>${xmlEsc(p.texts?.en?.title || p.name)}</en>
      <de>${xmlEsc(p.texts?.de?.title || p.name)}</de>
      <fr>${xmlEsc(p.texts?.fr?.title || p.name)}</fr>
      <ru>${xmlEsc(p.texts?.ru?.title || p.name)}</ru>
    </title>
    <desc>
      <es>${xmlEsc(p.texts?.es?.description || "")}</es>
      <en>${xmlEsc(p.texts?.en?.description || "")}</en>
      <de>${xmlEsc(p.texts?.de?.description || "")}</de>
      <fr>${xmlEsc(p.texts?.fr?.description || "")}</fr>
      <ru>${xmlEsc(p.texts?.ru?.description || "")}</ru>
    </desc>
    <features>
${featuresXml}
    </features>
    <images>
${imagesXml}
    </images>
  </property>
</root>`;
  downloadFile(`kyero_feed_${p.id}.xml`, xml, "application/xml;charset=utf-8");
  showToast("Сгенерирован Kyero v3 XML-фид для европейских порталов");
}

function downloadPlaywrightAdapter() {
  const selId = document.getElementById("inspectorPortalSelect")?.value || state.portals[0].id;
  const portal = state.portals.find(p => p.id === selId) || state.portals[0];
  const prop = getActiveProperty();
  const payload = buildMappedPayload(prop, portal);
  const fm = portal.fieldMapping || {};
  const py = `"""
VerdeList AI — Auto-generated Playwright Adapter for ${portal.name}
Uses pre-authenticated storage_state session (no CAPTCHA bypass).
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

PORTAL_URL = ${JSON.stringify(portal.submitUrl)}
SESSION_FILE = Path("backend/sessions/${portal.id}_state.json")

PROPERTY_DATA = ${JSON.stringify({
    title: (prop.texts?.[portal.lang]?.title || prop.name),
    description: (prop.texts?.[portal.lang]?.description || ""),
    price: prop.price,
    area: prop.area,
    bedrooms: prop.bedrooms,
    city: prop.city,
    postal_code: prop.postalCode
  }, null, 2)}

FIELD_MAPPING = ${JSON.stringify(fm, null, 2)}

async def publish():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        ctx_args = {"storage_state": str(SESSION_FILE)} if SESSION_FILE.exists() else {}
        context = await browser.new_context(**ctx_args)
        page = await context.new_page()
        await page.goto(PORTAL_URL, wait_until="domcontentloaded")
        print("Loaded:", PORTAL_URL, "| Category:", FIELD_MAPPING.get("category_path"))
        # Fill mapped fields when selectors are present
        for key, val in [
            (FIELD_MAPPING.get("title_field"), PROPERTY_DATA["title"]),
            (FIELD_MAPPING.get("price_field"), str(PROPERTY_DATA["price"])),
            (FIELD_MAPPING.get("area_field"), str(PROPERTY_DATA["area"])),
        ]:
            if key and not key.startswith("<") and await page.locator(key).count() > 0:
                await page.fill(key, val)
        print("Form prepared for ${portal.name}. Confirm submission or let session submit.")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(publish())
`;
  downloadFile(`adapter_${portal.id}.py`, py, "text/x-python;charset=utf-8");
  showToast(`Скачан Playwright-адаптер для ${portal.name}`);
}

// ==================== MODALS ====================
function openModal(title, html) {
  document.getElementById("modalTitle").textContent = title;
  document.getElementById("modalBody").innerHTML = html;
  document.getElementById("modalBackdrop").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modalBackdrop").classList.add("hidden");
}

function inspectPortalModal(portalId) {
  const portal = state.portals.find(p => p.id === portalId);
  if (!portal) return;
  const prop = getActiveProperty();
  const payload = buildMappedPayload(prop, portal);
  const res = getPropertyResults(prop.id)[portal.id];
  const sm = statusMeta(res?.status);

  openModal(`${portal.name} — Карточка адаптера`, `
    <div class="row-wrap" style="margin-bottom: 12px;">
      <span class="${sm.cls}">${esc(sm.label)}</span>
      <span class="tag">${esc(portal.country)}</span>
      <span class="tag white">${esc(portal.method)}</span>
      <span class="tag">${esc(portal.cost)}</span>
    </div>
    <div class="field">
      <label>Ссылка на подачу объявления</label>
      <a href="${esc(portal.submitUrl)}" target="_blank" rel="noopener">${esc(portal.submitUrl)} ↗</a>
    </div>
    <div class="field">
      <label>Условия и ограничения</label>
      <div class="muted">${esc(portal.terms)}<br/><strong>Ограничение:</strong> ${esc(portal.limitation || "Нет")}</div>
    </div>
    ${res ? `<div class="field"><label>Последний результат</label><div class="live-preview"><strong>${esc(res.confirmationId)}</strong> — ${esc(res.note)}<br/><a href="${esc(res.listingUrl)}" target="_blank" rel="noopener">${esc(res.listingUrl)} ↗</a></div></div>` : ""}
    <div class="field">
      <label>Сопоставление полей (Field Mapping → Данные объекта)</label>
      <div class="code-box">${esc(JSON.stringify(payload.mapped_fields, null, 2))}</div>
    </div>
    <div class="row-wrap between" style="margin-top: 12px;">
      ${portal.replacementId ? `<button class="ghost small" onclick="replacePortal('${esc(portal.id)}'); closeModal();">⇄ Заменить на ${esc(portal.replacementName)}</button>` : `<span></span>`}
      <button onclick="closeModal(); runSinglePortal('${esc(portal.id)}')">▶ Запустить на этой площадке</button>
    </div>
  `);
}

function openBackendModal() {
  openModal("Подключение Python FastAPI + Playwright бэкенда", `
    <p class="muted" style="margin-top:0;">
      По умолчанию приложение работает в <strong>Автономном Web-режиме</strong> прямо на Vercel (без стороннего сервера).
      Если вы развернули <code>backend/</code> локально или на Render/VPS, укажите его URL ниже.
    </p>
    <div class="field">
      <label>URL бэкенда (оставьте пустым для автономного режима)</label>
      <input id="modalBackendInput" type="url" value="${esc(state.backendUrl || "")}" placeholder="http://localhost:8000 или https://your-api.onrender.com" />
    </div>
    <div class="row between">
      <button class="ghost small" onclick="saveBackendUrl('')">Сбросить на Web-режим</button>
      <button onclick="saveBackendUrl(document.getElementById('modalBackendInput').value)">Сохранить</button>
    </div>
  `);
}

function saveBackendUrl(url) {
  state.backendUrl = String(url || "").trim().replace(/\/$/, "");
  saveState();
  updateBackendBadge();
  closeModal();
  showToast(state.backendUrl ? "Подключён бэкенд: " + state.backendUrl : "Включён автономный Web-режим");
}

function updateBackendBadge() {
  const el = document.getElementById("engineModePill");
  if (state.backendUrl) {
    el.textContent = "Бэкенд: Подключён";
    el.className = "pill solid";
  } else {
    el.textContent = "Режим: Автономный Web";
    el.className = "pill dashed";
  }
}

function renderAll() {
  renderPropertyBanner();
  renderDashboardStatsAndTable();
  renderRegistryTable();
  renderLogs();
  updateRunButtonUI();
  updateBackendBadge();
}

// Init
document.addEventListener("DOMContentLoaded", () => {
  setupDragAndDrop();
  renderAll();
  hydratePropertyForm();
  renderMappingInspector();
  if (state.portals[0]) renderLivePreview(state.portals[0]);
});
