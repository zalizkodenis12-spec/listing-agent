// VerdeList AI Chrome Extension (MV3) — Popup Controller & In-Page Form Filler

const DEFAULT_SERVER = "https://listing-agent-oclw.onrender.com";

let stateData = null;
let currentTab = null;

function setStatus(msg) {
  const box = document.getElementById("statusBox");
  box.textContent = msg;
  box.classList.remove("hidden");
}

function normalizeServerUrl(raw) {
  return String(raw || DEFAULT_SERVER).trim().replace(/\/+$/, "");
}

async function getSavedServer() {
  const res = await chrome.storage.local.get(["vl_server_url"]);
  return normalizeServerUrl(res.vl_server_url || DEFAULT_SERVER);
}

async function saveServer(url) {
  const clean = normalizeServerUrl(url);
  await chrome.storage.local.set({ vl_server_url: clean });
  document.getElementById("serverUrl").value = clean;
  return clean;
}

async function loadServerState() {
  const base = normalizeServerUrl(document.getElementById("serverUrl").value);
  const pill = document.getElementById("connPill");
  pill.textContent = "Перевірка...";
  pill.className = "pill";

  try {
    const resp = await fetch(`${base}/api/state`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    stateData = data;
    pill.textContent = "Підключено";
    pill.className = "pill ok";

    const lSel = document.getElementById("listingSelect");
    const listings = data.listings || [];
    lSel.innerHTML = listings
      .map(
        (l) =>
          `<option value="${l.id}" ${l.id === data.active_listing_id ? "selected" : ""}>${l.name} (${Number(l.price).toLocaleString("uk-UA")} ${l.currency})</option>`
      )
      .join("");

    const pSel = document.getElementById("portalSelect");
    const portals = data.portals || [];
    const tabHost = currentTab?.url ? new URL(currentTab.url).hostname.replace(/^www\./, "").toLowerCase() : "";
    let matchedId = "";
    for (const p of portals) {
      try {
        const ph = new URL(p.submit_url).hostname.replace(/^www\./, "").toLowerCase();
        if (tabHost && (tabHost.includes(ph) || ph.includes(tabHost))) {
          matchedId = p.id;
          break;
        }
      } catch {}
    }

    pSel.innerHTML =
      `<option value="">Автовизначення за сторінкою</option>` +
      portals
        .map((p) => `<option value="${p.id}" ${p.id === matchedId ? "selected" : ""}>${p.name} (${(p.lang || "es").toUpperCase()})</option>`)
        .join("");
  } catch (err) {
    pill.textContent = "Немає зв'язку";
    pill.className = "pill";
    setStatus(`Не вдалося підключитися до ${base}: ${err.message}`);
  }
}

// Executed directly inside the user's active Chrome tab
function inPageFillForm(payload) {
  const { listing, lang, photoDataUrls } = payload;
  const texts = listing.texts || {};
  const blk = texts[lang] || texts.es || texts.en || texts.uk || {};
  const title = (blk.title || listing.name || "").trim();
  const specs = listing.specs || {};
  const findSpec = (...keys) => {
    for (const [k, v] of Object.entries(specs)) {
      const kl = k.toLowerCase();
      if (keys.some((w) => kl.includes(w)) && String(v).trim()) return String(v).trim();
    }
    return "";
  };
  const description =
    (blk.description || "").trim() ||
    `${title}. ${listing.city || ""}, ${listing.country || ""}. ${Object.entries(specs).map(([k, v]) => `${k}: ${v}`).join(", ")}`;

  const vals = {
    contact_name: String(listing.contact_name || ""),
    email: String(listing.email || ""),
    phone: String(listing.phone || ""),
    bathrooms: findSpec("ванн", "bath").replace(/[^\d]/g, ""),
    bedrooms: findSpec("спальн", "bed", "кімнат", "комнат", "room").replace(/[^\d]/g, ""),
    title,
    description,
    price: String(Math.round(Number(listing.price) || 0)),
    currency: String(listing.currency || "EUR"),
    category: String(listing.category_hint || "Apartment"),
    condition: String(listing.condition || "Новий"),
    postal_code: String(listing.postal_code || ""),
    country: String(listing.country || ""),
    province: String(listing.province || ""),
    city: String(listing.city || ""),
    district: String(listing.district || ""),
    area: findSpec("площ", "area", "m2", "м²").replace(/[^\d.]/g, ""),
    floor: findSpec("поверх", "этаж", "floor"),
    year: findSpec("рік", "год", "year").replace(/[^\d]/g, ""),
    energy: findSpec("енерго", "энерго", "cee", "energy"),
  };

  const rules = [
    ["contact_name", ["contact_name", "seller_name", "your_name", "nombre", "контакт", "ім'я"]],
    ["email", ["email", "e-mail", "correo", "пошта", "почта"]],
    ["phone", ["phone", "telefono", "teléfono", "mobile", "whatsapp", "телефон", "movil"]],
    ["bathrooms", ["bathrooms", "bathroom", "banos", "baños", "baths", "ванн"]],
    ["bedrooms", ["bedrooms", "bedroom", "dormitorios", "habitaciones", "rooms", "спальн", "кімнат"]],
    ["title", ["title", "titulo", "título", "headline", "заголовок", "назва", "название", "subject"]],
    ["description", ["description", "descripcion", "descripción", "опис", "описание", "details", "body"]],
    ["price", ["price", "precio", "prezzo", "ціна", "цена", "amount"]],
    ["currency", ["currency", "moneda", "валюта"]],
    ["category", ["category", "categoria", "categoría", "категорія", "категория"]],
    ["condition", ["condition", "estado", "стан", "состояние"]],
    ["postal_code", ["postal_code", "codigo_postal", "postal", "zip", "plz", "індекс"]],
    ["country", ["country", "pais", "país", "країна", "страна"]],
    ["province", ["province", "provincia", "region", "регіон", "область"]],
    ["city", ["city", "town", "ciudad", "poblacion", "місто", "город"]],
    ["district", ["district", "address", "direccion", "dirección", "район", "адреса"]],
    ["area", ["area", "surface", "superficie", "metros", "m2", "sqm", "площа", "площадь"]],
    ["floor", ["floor", "planta", "поверх", "этаж"]],
    ["year", ["year", "baujahr", "рік", "год"]],
    ["energy", ["energy", "cee", "epc", "енерго", "энерго"]],
  ];

  const setNativeValue = (el, v) => {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, v);
    else el.value = v;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.style.outline = "2px solid #32C973";
  };

  let filledCount = 0;
  let filesAttached = 0;
  const controls = document.querySelectorAll("input, textarea, select");

  for (const el of controls) {
    if (el.disabled) continue;
    const type = (el.getAttribute("type") || "").toLowerCase();
    const tag = el.tagName.toLowerCase();

    if (type === "file" && photoDataUrls && photoDataUrls.length && filesAttached === 0) {
      try {
        const dt = new DataTransfer();
        const limit = el.multiple ? photoDataUrls.length : 1;
        for (let i = 0; i < limit; i++) {
          const item = photoDataUrls[i];
          const byteStr = atob(item.b64);
          const arr = new Uint8Array(byteStr.length);
          for (let j = 0; j < byteStr.length; j++) arr[j] = byteStr.charCodeAt(j);
          dt.items.add(new File([arr], item.name, { type: item.mime }));
        }
        el.files = dt.files;
        el.dispatchEvent(new Event("change", { bubbles: true }));
        filesAttached = dt.files.length;
      } catch {}
      continue;
    }

    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0 || type === "hidden" || type === "password") continue;

    let labelTxt = el.getAttribute("aria-label") || "";
    if (!labelTxt && el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) labelTxt = l.textContent || "";
    }
    const hay = [el.name, el.id, labelTxt, el.placeholder].join(" ").toLowerCase();

    if (type === "checkbox") {
      if (["terms", "agree", "condicion", "умов", "правил", "погод"].some((k) => hay.includes(k))) {
        if (!el.checked) el.click();
        filledCount++;
      }
      continue;
    }

    let matchedVal = "";
    for (const [canon, kws] of rules) {
      if (!vals[canon]) continue;
      if (canon === "title" && tag === "textarea") continue;
      if (kws.some((kw) => hay.includes(kw))) {
        matchedVal = vals[canon];
        break;
      }
    }

    if (!matchedVal) continue;

    if (tag === "select") {
      const target = matchedVal.toLowerCase();
      const opts = Array.from(el.options || []).filter((o) => o.value && !o.disabled);
      const hit =
        opts.find((o) => o.value.toLowerCase() === target || o.textContent.trim().toLowerCase() === target) ||
        opts.find((o) => o.textContent.trim().toLowerCase().includes(target) || target.includes(o.textContent.trim().toLowerCase())) ||
        opts[0];
      if (hit) {
        el.value = hit.value;
        el.dispatchEvent(new Event("change", { bubbles: true }));
        el.style.outline = "2px solid #32C973";
        filledCount++;
      }
    } else {
      if (type === "number") matchedVal = matchedVal.replace(/[^\d.]/g, "");
      if (matchedVal) {
        setNativeValue(el, matchedVal);
        filledCount++;
      }
    }
  }

  return { filledCount, filesAttached };
}

async function handleFillPage() {
  if (!stateData || !currentTab?.id) return setStatus("Спочатку підключіться до сервера VerdeList.");
  const lid = document.getElementById("listingSelect").value;
  const pid = document.getElementById("portalSelect").value;
  const listing = (stateData.listings || []).find((l) => l.id === lid);
  const portal = (stateData.portals || []).find((p) => p.id === pid);
  if (!listing) return setStatus("Оберіть картку оголошення.");

  const base = normalizeServerUrl(document.getElementById("serverUrl").value);
  const btn = document.getElementById("fillBtn");
  btn.disabled = true;
  btn.textContent = "Заповнюємо форму...";

  try {
    // Download up to 5 real photos as base64 to pass into <input type="file">
    const photoDataUrls = [];
    for (const ph of (listing.photos || []).slice(0, 5)) {
      try {
        const r = await fetch(`${base}${ph.url}`);
        if (!r.ok) continue;
        const blob = await r.blob();
        const buf = await blob.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let bin = "";
        for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
        photoDataUrls.push({
          name: ph.name || "photo.jpg",
          mime: blob.type || "image/jpeg",
          b64: btoa(bin),
        });
      } catch {}
    }

    const lang = portal?.lang || "es";
    const results = await chrome.scripting.executeScript({
      target: { tabId: currentTab.id },
      func: inPageFillForm,
      args: [{ listing, lang, photoDataUrls }],
    });
    const out = results?.[0]?.result || { filledCount: 0, filesAttached: 0 };
    if (out.filledCount === 0 && out.filesAttached === 0) {
      setStatus("На цій сторінці не знайдено відкритих полів форми. Відкрийте сторінку подачі оголошення.");
    } else {
      setStatus(`Готово! Заповнено полів: ${out.filledCount}, прикріплено фото: ${out.filesAttached}. Перевірте форму і натисніть «Опублікувати».`);
    }
  } catch (err) {
    setStatus(`Помилка заповнення: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Заповнити форму на цій сторінці";
  }
}

async function handleSendCookies() {
  if (!currentTab?.url || !currentTab.url.startsWith("http")) {
    return setStatus("Відкрийте сайт майданчика (http/https), з якого треба передати сесію.");
  }
  const base = normalizeServerUrl(document.getElementById("serverUrl").value);
  const pid = document.getElementById("portalSelect").value;
  const portal = (stateData?.portals || []).find((p) => p.id === pid);
  const host = new URL(currentTab.url).hostname.replace(/^www\./, "");

  const btn = document.getElementById("cookiesBtn");
  btn.disabled = true;
  try {
    const rawCookies = await chrome.cookies.getAll({ url: currentTab.url });
    if (!rawCookies.length) {
      setStatus(`Для ${host} не знайдено Cookies. Увійдіть в акаунт на цьому сайті та повторіть.`);
      return;
    }
    const cleanCookies = rawCookies.map((c) => ({
      name: c.name,
      value: c.value,
      domain: c.domain,
      path: c.path || "/",
      secure: !!c.secure,
      httpOnly: !!c.httpOnly,
      sameSite: c.sameSite === "no_restriction" ? "None" : c.sameSite === "strict" ? "Strict" : "Lax",
      expires: c.expirationDate || undefined,
    }));

    const resp = await fetch(`${base}/api/accounts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: `acc-ext-${(pid || host).replace(/[^a-z0-9_-]/gi, "")}`,
        platform_name: portal ? portal.name : host,
        portal_id: pid || "",
        category: pid ? "portal" : "social",
        auth_type: "cookies_json",
        login_identifier: `Chrome (${host})`,
        health_status: "active",
        cookies: cleanCookies,
        restrictions_note: `Імпортовано з Chrome (${cleanCookies.length} cookies)`,
      }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    setStatus(`Успішно передано ${cleanCookies.length} cookies для «${portal ? portal.name : host}» у VerdeList AI!`);
  } catch (err) {
    setStatus(`Помилка передачі Cookies: ${err.message}`);
  } finally {
    btn.disabled = false;
  }
}

async function handleImportPage() {
  if (!currentTab?.url || !currentTab.url.startsWith("http")) {
    return setStatus("Відкрийте сторінку оголошення для імпорту.");
  }
  const base = normalizeServerUrl(document.getElementById("serverUrl").value);
  const btn = document.getElementById("importBtn");
  btn.disabled = true;
  btn.textContent = "Імпортуємо...";
  try {
    const resp = await fetch(`${base}/api/listings/import-url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: currentTab.url, max_photos: 6 }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    await loadServerState();
    setStatus(`Імпортовано «${data.listing.name}» (фото: ${data.photos_downloaded || 0}).`);
  } catch (err) {
    setStatus(`Помилка імпорту: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Імпортувати це оголошення в VerdeList";
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  currentTab = tab || null;
  document.getElementById("tabHostInfo").textContent = currentTab?.url
    ? `Вкладка: ${new URL(currentTab.url).hostname}`
    : "Вкладка: не визначено";

  const savedUrl = await getSavedServer();
  document.getElementById("serverUrl").value = savedUrl;

  document.getElementById("saveServerBtn").addEventListener("click", async () => {
    await saveServer(document.getElementById("serverUrl").value);
    await loadServerState();
  });

  document.querySelectorAll(".chip").forEach((b) => {
    b.addEventListener("click", async () => {
      await saveServer(b.dataset.url);
      await loadServerState();
    });
  });

  document.getElementById("fillBtn").addEventListener("click", handleFillPage);
  document.getElementById("cookiesBtn").addEventListener("click", handleSendCookies);
  document.getElementById("importBtn").addEventListener("click", handleImportPage);

  await loadServerState();
});
