// VerdeList AI Chrome Live Agent v2.0.0 — Popup Controller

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

async function refreshBatchBanner() {
  try {
    const resp = await chrome.runtime.sendMessage({ type: "VL_POPUP_GET_STATUS" });
    const card = document.getElementById("activeBatchCard");
    if (resp && resp.running && resp.activeBatch) {
      const b = resp.activeBatch;
      card.classList.remove("hidden");
      document.getElementById("activeBatchText").textContent =
        `${b.currentPortal || "Майданчик"} (${b.processed}/${b.total})` + (b.awaitingUserResume ? " · очікує підтвердження" : " · виконується");
    } else {
      card.classList.add("hidden");
    }
  } catch {}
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
    let tabHost = "";
    try {
      tabHost = currentTab?.url ? new URL(currentTab.url).hostname.replace(/^www\./, "").toLowerCase() : "";
    } catch {}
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
    const resp = await chrome.runtime.sendMessage({
      type: "VL_POPUP_FILL_CURRENT",
      tabId: currentTab.id,
      serverUrl: base,
      listing,
      portal: portal || { id: "current", name: "Поточна сторінка", lang: "es" },
    });
    if (!resp?.ok) throw new Error(resp?.error || "Не вдалося заповнити сторінку");
    const r = resp.result || {};
    const cnt = (r.filledFields || []).length;
    const ph = r.filesAttached || 0;
    setStatus(r.note || `Готово! Заповнено полів: ${cnt}, прикріплено фото: ${ph}.`);
  } catch (err) {
    setStatus(`Помилка заповнення: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Заповнити форму на цій сторінці";
  }
}

async function handleOpenApp() {
  const base = normalizeServerUrl(document.getElementById("serverUrl").value);
  try {
    const tabs = await chrome.tabs.query({});
    const existing = tabs.find((t) => t.url && t.url.startsWith(base));
    if (existing) {
      await chrome.tabs.update(existing.id, { active: true });
      await chrome.windows.update(existing.windowId, { focused: true });
    } else {
      await chrome.tabs.create({ url: base, active: true });
    }
    window.close();
  } catch (err) {
    setStatus(`Не вдалося відкрити вкладку: ${err.message}`);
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
  let hostLabel = "не визначено";
  try {
    if (currentTab?.url) hostLabel = new URL(currentTab.url).hostname;
  } catch {}
  document.getElementById("tabHostInfo").textContent = `Вкладка: ${hostLabel}`;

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
  document.getElementById("openAppBtn").addEventListener("click", handleOpenApp);
  document.getElementById("cookiesBtn").addEventListener("click", handleSendCookies);
  document.getElementById("importBtn").addEventListener("click", handleImportPage);
  document.getElementById("popupResumeBtn").addEventListener("click", async () => {
    await chrome.runtime.sendMessage({ type: "VL_RESUME_PORTAL", action: "continue" });
    await refreshBatchBanner();
  });
  document.getElementById("popupStopBtn").addEventListener("click", async () => {
    await chrome.runtime.sendMessage({ type: "VL_STOP_BATCH" });
    await refreshBatchBanner();
  });

  await refreshBatchBanner();
  await loadServerState();
});
