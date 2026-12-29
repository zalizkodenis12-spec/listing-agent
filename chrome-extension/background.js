// VerdeList AI Chrome Live Agent v2.0.0 — Event-Driven MV3 Service Worker
// Zero idle timers, zero alarms: sleeps completely when no batch is running!

const EXT_VERSION = chrome.runtime.getManifest().version || "2.0.0";

let batch = null;
const attachedPorts = new Set();
let lastCaptureTs = 0;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function broadcast(msg) {
  for (const port of Array.from(attachedPorts)) {
    try {
      port.postMessage(msg);
    } catch {
      attachedPorts.delete(port);
    }
  }
}

function getActiveBatchSummary() {
  if (!batch || !batch.active) return null;
  return {
    batchId: batch.batchId,
    listingId: batch.listing?.id || "",
    processed: batch.processed,
    total: batch.portals.length,
    currentPortal: batch.currentPortal?.name || "",
    currentPortalId: batch.currentPortal?.id || "",
    awaitingUserResume: Boolean(batch.awaitingUserResume),
    pauseContext: batch.pauseContext || null,
  };
}

function setBadge(text, color = "#32C973") {
  try {
    chrome.action.setBadgeText({ text: String(text || "") });
    if (text) chrome.action.setBadgeBackgroundColor({ color });
  } catch {}
}

async function safeTabCall(fn, retries = 5) {
  for (let i = 0; i < retries; i++) {
    try {
      return await fn();
    } catch (err) {
      const m = String(err?.message || err);
      if (i < retries - 1 && /Tabs cannot be edited right now/i.test(m)) {
        await sleep(350);
        continue;
      }
      throw err;
    }
  }
}

async function findPreferredWindowId(senderTab) {
  if (senderTab && senderTab.windowId) {
    try {
      const w = await chrome.windows.get(senderTab.windowId);
      if (w && !w.incognito && w.type === "normal") return w.id;
    } catch {}
  }
  try {
    const wins = await chrome.windows.getAll({ windowTypes: ["normal"] });
    const focused = wins.find((w) => !w.incognito && w.focused);
    if (focused) return focused.id;
    const anyNormal = wins.find((w) => !w.incognito);
    if (anyNormal) return anyNormal.id;
  } catch {}
  return undefined;
}

async function suppressBeforeUnload(tabId) {
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      func: () => {
        try {
          window.onbeforeunload = null;
          window.addEventListener("beforeunload", (e) => { e.stopImmediatePropagation(); }, true);
        } catch {}
      },
    });
  } catch {}
}

async function waitForTabComplete(tabId, timeoutMs = 24000, expectReload = true) {
  const start = Date.now();
  let sawLoading = !expectReload;
  while (Date.now() - start < timeoutMs) {
    if (batch && batch.stopRequested) return false;
    let tab;
    try {
      tab = await chrome.tabs.get(tabId);
    } catch {
      throw new Error("Робочу вкладку закрито користувачем.");
    }
    if (tab.status === "loading") sawLoading = true;
    if (tab.status === "complete" && !tab.pendingUrl) {
      const u = String(tab.url || "");
      if (u.startsWith("chrome-error://")) {
        throw new Error("Сторінка не завантажилась (помилка мережі або блокування).");
      }
      if ((sawLoading || Date.now() - start > 1800) && !u.startsWith("about:")) {
        await sleep(850); // SPA settle delay
        return true;
      }
    }
    await sleep(300);
  }
  return true;
}

async function ensureWorkerTab(url) {
  if (batch.workerTabId) {
    try {
      await chrome.tabs.get(batch.workerTabId);
      await suppressBeforeUnload(batch.workerTabId);
      await safeTabCall(() => chrome.tabs.update(batch.workerTabId, { url, active: true }));
      await waitForTabComplete(batch.workerTabId, 24000, true);
      return batch.workerTabId;
    } catch {
      batch.workerTabId = null;
    }
  }
  const createOpts = { url, active: true };
  if (batch.preferredWindowId) createOpts.windowId = batch.preferredWindowId;
  const tab = await safeTabCall(() => chrome.tabs.create(createOpts));
  batch.workerTabId = tab.id;
  await waitForTabComplete(batch.workerTabId, 24000, false);
  return batch.workerTabId;
}

async function captureWorkerTabScreenshot(tabId) {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (!tab) return "";
      try {
        const win = await chrome.windows.get(tab.windowId);
        if (win && win.state === "minimized") {
          await chrome.windows.update(tab.windowId, { state: "normal", focused: true });
          await sleep(300);
        } else if (win && !win.focused) {
          await chrome.windows.update(tab.windowId, { focused: true });
          await sleep(180);
        }
      } catch {}
      if (!tab.active) {
        try {
          await safeTabCall(() => chrome.tabs.update(tabId, { active: true }));
          await sleep(300);
        } catch {}
      }
      const delta = Date.now() - lastCaptureTs;
      if (delta < 700) await sleep(700 - delta);
      lastCaptureTs = Date.now();
      let dataUrl = "";
      try {
        dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "jpeg", quality: 76 });
      } catch {
        dataUrl = await chrome.tabs.captureVisibleTab({ format: "jpeg", quality: 76 });
      }
      if (dataUrl && dataUrl.startsWith("data:image/")) return dataUrl;
    } catch {
      if (attempt === 0) await sleep(650);
    }
  }
  return "";
}

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  const chunkSize = 0x8000;
  let bin = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize));
  }
  return btoa(bin);
}

async function fetchListingPhotos(serverUrl, listing) {
  const base = String(serverUrl || "").replace(/\/+$/, "");
  const photos = (listing?.photos || []).slice(0, 6);
  const out = [];
  let totalBytes = 0;
  for (const ph of photos) {
    try {
      const rawUrl = String(ph.url || "");
      const fullUrl = rawUrl.startsWith("http") ? rawUrl : `${base}${rawUrl}`;
      const resp = await fetch(fullUrl);
      if (!resp.ok) continue;
      const buf = await resp.arrayBuffer();
      if (buf.byteLength === 0 || buf.byteLength > 4 * 1024 * 1024) continue;
      if (totalBytes + buf.byteLength > 14 * 1024 * 1024) break;
      totalBytes += buf.byteLength;
      out.push({
        name: ph.name || "photo.jpg",
        mime: resp.headers.get("content-type") || "image/jpeg",
        b64: arrayBufferToBase64(buf),
      });
    } catch {}
  }
  return out;
}

async function injectPhotosMainWorld(tabId, photos) {
  if (!photos || !photos.length) return { attached: 0 };
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId },
      world: "MAIN",
      args: [photos],
      func: (photoList) => {
        const makeFiles = () =>
          photoList.map((item) => {
            const bin = atob(item.b64);
            const arr = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
            return new File([arr], item.name, { type: item.mime || "image/jpeg" });
          });

        const inputs = Array.from(document.querySelectorAll('input[type="file"]')).filter((el) => {
          if (el.disabled) return false;
          if (el.closest("#vl-agent-hud, .cke, .tox, [class*='chat' i], [id*='chat' i]")) return false;
          const acc = (el.getAttribute("accept") || "").toLowerCase();
          if (acc && !acc.includes("image") && !acc.includes("*") && !acc.includes("jpg") && !acc.includes("png")) return false;
          return true;
        });

        // Prefer multiple-file photo uploaders first
        inputs.sort((a, b) => (b.multiple ? 1 : 0) - (a.multiple ? 1 : 0));

        for (const inp of inputs) {
          try {
            const files = makeFiles();
            const dt = new DataTransfer();
            const limit = inp.multiple ? files.length : 1;
            for (let i = 0; i < limit; i++) dt.items.add(files[i]);
            inp.files = dt.files;
            inp.dispatchEvent(new Event("input", { bubbles: true }));
            inp.dispatchEvent(new Event("change", { bubbles: true }));
            return { attached: dt.files.length };
          } catch {}
        }

        // Fallback: DragEvent drop on visible dropzone
        const dz = document.querySelector('[class*="dropzone" i], [data-testid*="upload" i], [class*="photo-upload" i]');
        if (dz) {
          try {
            const files = makeFiles();
            const dt = new DataTransfer();
            files.forEach((f) => dt.items.add(f));
            dz.dispatchEvent(new DragEvent("dragenter", { bubbles: true, dataTransfer: dt }));
            dz.dispatchEvent(new DragEvent("dragover", { bubbles: true, dataTransfer: dt }));
            dz.dispatchEvent(new DragEvent("drop", { bubbles: true, dataTransfer: dt }));
            return { attached: files.length };
          } catch {}
        }
        return { attached: 0 };
      },
    });
    return res?.[0]?.result || { attached: 0 };
  } catch {
    return { attached: 0 };
  }
}

async function postLiveProgress(serverUrl, payload) {
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 8000);
    await fetch(`${String(serverUrl).replace(/\/+$/, "")}/api/runs/live-progress`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    clearTimeout(t);
  } catch {}
}

async function postPublicationReport(serverUrl, payload) {
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 14000);
    const resp = await fetch(`${String(serverUrl).replace(/\/+$/, "")}/api/publications/report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    clearTimeout(t);
    if (!resp.ok) return { saved: false, screenshotUrl: "" };
    const data = await resp.json();
    return { saved: true, screenshotUrl: data.screenshot_url || "" };
  } catch {
    return { saved: false, screenshotUrl: "" };
  }
}

function waitForUserDecision() {
  return new Promise((resolve) => {
    if (!batch) return resolve("stop");
    batch.resumeResolver = resolve;
  });
}

function resolveUserDecision(decision) {
  if (batch && batch.resumeResolver) {
    const fn = batch.resumeResolver;
    batch.resumeResolver = null;
    batch.awaitingUserResume = false;
    fn(decision);
  }
}

async function ensurePageAgentInjected(tabId) {
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["page_agent.js"],
  });
}

async function runBatch(cfg, senderTab) {
  if (batch && batch.active) {
    broadcast({ type: "VL_ERROR", code: "ALREADY_RUNNING", message: "Агент уже виконує активну задачу у Chrome." });
    return;
  }

  const portals = Array.isArray(cfg.portals) ? cfg.portals : [];
  if (!portals.length || !cfg.listing) {
    broadcast({ type: "VL_ERROR", code: "EMPTY_BATCH", message: "Не обрано жодного майданчика або картки." });
    return;
  }

  const preferredWindowId = await findPreferredWindowId(senderTab);
  batch = {
    active: true,
    batchId: cfg.batchId || `batch-${Date.now()}`,
    serverUrl: String(cfg.serverUrl || "https://listing-agent-oclw.onrender.com").replace(/\/+$/, ""),
    listing: cfg.listing,
    portals,
    dryRun: Boolean(cfg.dryRun),
    typingSpeed: cfg.typingSpeed || "normal",
    autoSubmit: cfg.autoSubmit !== false,
    workerTabId: null,
    preferredWindowId,
    processed: 0,
    currentPortal: null,
    stopRequested: false,
    awaitingUserResume: false,
    pauseContext: null,
    resumeResolver: null,
    photoCache: null,
    stats: { published: 0, moderation: 0, owner_action: 0, error: 0 },
  };

  setBadge("LIVE", "#32C973");
  broadcast({
    type: "VL_BATCH_STARTED",
    batchId: batch.batchId,
    total: portals.length,
    listingId: batch.listing.id,
  });

  await postLiveProgress(batch.serverUrl, {
    listing_id: batch.listing.id,
    running: true,
    portal_name: portals[0].name,
    step: 0,
    step_text: `Chrome Live Agent: запуск по ${portals.length} майданчиках...`,
    processed: 0,
    total: portals.length,
    engine_mode: "chrome_extension",
    log_message: `Запуск у вашому Chrome по ${portals.length} обраних майданчиках для «${batch.listing.name}»`,
  });

  try {
    // Pre-fetch listing photos once in SW (zero page CORS)
    batch.photoCache = await fetchListingPhotos(batch.serverUrl, batch.listing);

    for (let idx = 0; idx < portals.length; idx++) {
      if (!batch || batch.stopRequested) break;
      const portal = portals[idx];
      batch.currentPortal = portal;
      batch.processed = idx + 1;

      const emitStep = async (step, stepText) => {
        broadcast({
          type: "VL_STEP",
          batchId: batch.batchId,
          portalId: portal.id,
          portalName: portal.name,
          index: idx + 1,
          total: portals.length,
          step,
          stepText,
        });
        await postLiveProgress(batch.serverUrl, {
          listing_id: batch.listing.id,
          running: true,
          portal_id: portal.id,
          portal_name: portal.name,
          step,
          step_text: stepText,
          processed: idx + 1,
          total: portals.length,
          engine_mode: "chrome_extension",
        });
      };

      try {
        await emitStep(1, `Відкриваю ${portal.name} у вашому Chrome...`);
        const tabId = await ensureWorkerTab(portal.submit_url);
        if (batch.stopRequested) break;

        await emitStep(2, `Аналізую форму на ${portal.name}...`);
        await ensurePageAgentInjected(tabId);

        let agentRes = await chrome.tabs.sendMessage(tabId, {
          type: "VL_AGENT_RUN",
          batchId: batch.batchId,
          index: idx + 1,
          total: portals.length,
          portal,
          listing: batch.listing,
          dryRun: batch.dryRun,
          typingSpeed: batch.typingSpeed,
          autoSubmit: batch.autoSubmit,
        });

        // Handle honest pause on Login / CAPTCHA / SMS / Dry-Run / Manual Review
        if (agentRes && agentRes.needsPause && !batch.stopRequested) {
          const pauseShot = await captureWorkerTabScreenshot(tabId);
          batch.awaitingUserResume = true;
          batch.pauseContext = {
            portalId: portal.id,
            portalName: portal.name,
            index: idx + 1,
            total: portals.length,
            reason: agentRes.pauseReason || "manual_review",
            message: agentRes.note || "Потрібна ваша дія у вкладці Chrome.",
            filledAlready: Boolean(agentRes.filledAlready),
          };
          setBadge("WAIT", "#F59E0B");

          broadcast({
            type: "VL_PORTAL_PAUSED",
            batchId: batch.batchId,
            portalId: portal.id,
            portalName: portal.name,
            reason: batch.pauseContext.reason,
            message: batch.pauseContext.message,
            url: agentRes.url || portal.submit_url,
            filledFields: agentRes.filledFields || [],
            screenshotDataUrl: pauseShot,
          });

          await postLiveProgress(batch.serverUrl, {
            listing_id: batch.listing.id,
            running: true,
            portal_id: portal.id,
            portal_name: portal.name,
            step: 3,
            step_text: `Пауза на ${portal.name}: ${batch.pauseContext.message}`,
            processed: idx + 1,
            total: portals.length,
            engine_mode: "chrome_extension",
            log_message: `[Очікує вас у Chrome] ${batch.pauseContext.message}`,
            log_level: "warn",
          });

          const decision = await waitForUserDecision();
          batch.pauseContext = null;
          setBadge("LIVE", "#32C973");

          if (decision === "stop" || batch.stopRequested) {
            batch.stopRequested = true;
            break;
          }
          if (decision === "tab_closed") {
            agentRes = {
              status: "error",
              errorCode: "WORKER_TAB_CLOSED",
              note: "Робочу вкладку було закрито користувачем.",
              url: portal.submit_url,
              filledFields: agentRes.filledFields || [],
              filesAttached: agentRes.filesAttached || 0,
            };
          } else if (decision === "skip") {
            agentRes = {
              status: "owner_action",
              errorCode: "SKIPPED_BY_USER",
              note: "Пропущено користувачем у вкладці Chrome.",
              url: agentRes.url || portal.submit_url,
              filledFields: agentRes.filledFields || [],
              filesAttached: agentRes.filesAttached || 0,
            };
          } else if (decision === "continue" || decision === "submitted") {
            try {
              await ensurePageAgentInjected(tabId);
              if (!agentRes.filledAlready && decision === "continue") {
                // User logged in / passed CAPTCHA — now fill the unlocked form!
                await emitStep(3, `Заповнюю форму після входу на ${portal.name}...`);
                agentRes = await chrome.tabs.sendMessage(tabId, {
                  type: "VL_AGENT_RUN",
                  batchId: batch.batchId,
                  index: idx + 1,
                  total: portals.length,
                  portal,
                  listing: batch.listing,
                  dryRun: batch.dryRun,
                  typingSpeed: batch.typingSpeed,
                  autoSubmit: batch.autoSubmit,
                  skipPauseOnFilled: true,
                });
              } else {
                // User verified / clicked submit — check actual DOM result
                agentRes = await chrome.tabs.sendMessage(tabId, {
                  type: "VL_AGENT_CHECK_RESULT",
                  portal,
                  filledFields: agentRes.filledFields || [],
                  filesAttached: agentRes.filesAttached || 0,
                  userMarkedSubmitted: decision === "submitted",
                });
              }
            } catch (resumeErr) {
              agentRes = {
                status: "owner_action",
                note: `Завершено після вашого підтвердження (${String(resumeErr?.message || "перевірте вкладку")}).`,
                url: portal.submit_url,
                filledFields: agentRes.filledFields || [],
                filesAttached: agentRes.filesAttached || 0,
              };
            }
          }
        }

        await emitStep(5, `Роблю реальний скріншот ${portal.name} і зберігаю результат...`);
        let finalUrl = agentRes?.url || portal.submit_url;
        let finalShot = "";
        if (batch.workerTabId) {
          try {
            const liveTab = await chrome.tabs.get(batch.workerTabId);
            if (liveTab?.url) finalUrl = liveTab.url;
            // Hide HUD briefly so screenshot shows clean actual portal page
            try { await chrome.tabs.sendMessage(batch.workerTabId, { type: "VL_HUD_VISIBILITY", visible: false }); } catch {}
            await sleep(120);
            finalShot = await captureWorkerTabScreenshot(batch.workerTabId);
            try { await chrome.tabs.sendMessage(batch.workerTabId, { type: "VL_HUD_VISIBILITY", visible: true }); } catch {}
          } catch {}
        }

        const st = ["published", "moderation", "owner_action", "error"].includes(agentRes?.status)
          ? agentRes.status
          : "owner_action";
        batch.stats[st] = (batch.stats[st] || 0) + 1;

        const filled = Array.isArray(agentRes?.filledFields) ? agentRes.filledFields : [];
        const note = String(agentRes?.note || `Оброблено у Chrome (полів: ${filled.length}).`);
        const aiSummary = `Chrome Live Agent · ${portal.name}: ${note}`;
        const confId =
          agentRes?.confirmationId ||
          `${st === "published" ? "LIVE" : st === "moderation" ? "MOD" : st === "error" ? "ERR" : "CHK"}-${portal.id.slice(0, 5).toUpperCase()}-${Math.floor(10000 + Math.random() * 89999)}`;

        const saved = await postPublicationReport(batch.serverUrl, {
          listing_id: batch.listing.id,
          portal_id: portal.id,
          portal_name: portal.name,
          status: st,
          confirmation_id: confId,
          listing_url: finalUrl,
          note,
          filled_fields: filled,
          ai_summary: aiSummary,
          screenshot_data_url: finalShot,
          error_code: agentRes?.errorCode || (st === "error" ? "CHROME_AGENT_ERROR" : ""),
          processed: idx + 1,
          total: portals.length,
        });

        broadcast({
          type: "VL_PORTAL_DONE",
          batchId: batch.batchId,
          portalId: portal.id,
          portalName: portal.name,
          index: idx + 1,
          total: portals.length,
          status: st,
          confirmationId: confId,
          listingUrl: finalUrl,
          note,
          filledFields: filled,
          filesAttached: agentRes?.filesAttached || 0,
          aiSummary,
          screenshotDataUrl: finalShot,
          serverScreenshotUrl: saved.screenshotUrl,
          savedToServer: saved.saved,
        });
      } catch (portalErr) {
        const errText = String(portalErr?.message || portalErr);
        batch.stats.error += 1;
        await postPublicationReport(batch.serverUrl, {
          listing_id: batch.listing.id,
          portal_id: portal.id,
          portal_name: portal.name,
          status: "error",
          confirmation_id: `ERR-${portal.id.slice(0, 5).toUpperCase()}`,
          listing_url: portal.submit_url,
          note: `Помилка відкриття/заповнення у Chrome: ${errText}`,
          filled_fields: [],
          ai_summary: errText,
          error_code: "CHROME_TAB_ERROR",
          processed: idx + 1,
          total: portals.length,
        });
        broadcast({
          type: "VL_PORTAL_DONE",
          batchId: batch.batchId,
          portalId: portal.id,
          portalName: portal.name,
          index: idx + 1,
          total: portals.length,
          status: "error",
          note: errText,
          filledFields: [],
        });
      }
    }
  } finally {
    const summary = batch ? { ...batch.stats } : { published: 0, moderation: 0, owner_action: 0, error: 0 };
    const processed = batch ? batch.processed : 0;
    const total = batch ? batch.portals.length : 0;
    const stopped = Boolean(batch?.stopRequested);
    const serverUrl = batch?.serverUrl;
    const listingId = batch?.listing?.id || "";
    const batchId = batch?.batchId || "";

    if (serverUrl && listingId) {
      await postLiveProgress(serverUrl, {
        listing_id: listingId,
        running: false,
        portal_name: batch?.currentPortal?.name || "",
        step: stopped ? 3 : 6,
        step_text: stopped ? `Зупинено користувачем (${processed}/${total})` : `Завершено у Chrome (${processed}/${total})`,
        processed,
        total,
        engine_mode: "chrome_extension",
        log_message: stopped
          ? `Запуск у Chrome зупинено (${processed}/${total}).`
          : `Завершено у Chrome: опубліковано ${summary.published}, модерація ${summary.moderation}, дія власника ${summary.owner_action}, помилок ${summary.error}.`,
      });
    }

    setBadge("");
    batch = null;
    broadcast({ type: "VL_BATCH_DONE", batchId, stopped, processed, total, summary });
  }
}

// ==================== EVENT LISTENERS (ZERO IDLE WORK) ====================
chrome.runtime.onConnect.addListener((port) => {
  if (port.name === "vl-batch") {
    attachedPorts.add(port);
    port.onDisconnect.addListener(() => {
      attachedPorts.delete(port);
    });
    port.onMessage.addListener((msg) => {
      if (!msg || !msg.type) return;
      if (msg.type === "VL_KEEPALIVE" || msg.type === "VL_REATTACH") return;
      if (msg.type === "VL_RUN_BATCH") {
        runBatch(msg, port.sender?.tab);
      } else if (msg.type === "VL_STOP_BATCH") {
        if (batch) {
          batch.stopRequested = true;
          if (batch.workerTabId) {
            chrome.tabs.sendMessage(batch.workerTabId, { type: "VL_AGENT_CANCEL" }).catch(() => {});
          }
          resolveUserDecision("stop");
        }
      } else if (msg.type === "VL_RESUME_PORTAL") {
        resolveUserDecision(msg.action || "continue");
      } else if (msg.type === "VL_SKIP_PORTAL") {
        resolveUserDecision("skip");
      }
    });
  } else if (port.name === "vl-hud") {
    // Temporary keepalive port held ONLY while paused on a login/CAPTCHA gate
    port.onMessage.addListener(() => {});
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (msg.type === "VL_PING" || msg.type === "VL_POPUP_GET_STATUS") {
    sendResponse({ ok: true, version: EXT_VERSION, running: Boolean(batch?.active), activeBatch: getActiveBatchSummary() });
    return false;
  }

  if (msg.type === "VL_STOP_BATCH") {
    if (batch) {
      batch.stopRequested = true;
      if (batch.workerTabId) {
        chrome.tabs.sendMessage(batch.workerTabId, { type: "VL_AGENT_CANCEL" }).catch(() => {});
      }
      resolveUserDecision("stop");
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "VL_RESUME_PORTAL") {
    resolveUserDecision(msg.action || "continue");
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "VL_SKIP_PORTAL") {
    resolveUserDecision("skip");
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "VL_HUD_ACTION") {
    if (msg.action === "stop") {
      if (batch) batch.stopRequested = true;
      resolveUserDecision("stop");
    } else if (msg.action === "skip") {
      resolveUserDecision("skip");
    } else {
      resolveUserDecision(msg.action || "continue");
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "VL_PAGE_PROGRESS") {
    if (batch && batch.active) {
      broadcast({
        type: "VL_STEP",
        batchId: batch.batchId,
        portalId: batch.currentPortal?.id || "",
        portalName: batch.currentPortal?.name || "",
        index: batch.processed,
        total: batch.portals.length,
        step: msg.step ?? 3,
        stepText: msg.stepText || "",
        filledFields: msg.filledFields || [],
      });
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "VL_FETCH_PHOTOS") {
    if (batch && batch.photoCache) {
      sendResponse({ ok: true, photos: batch.photoCache });
      return false;
    }
    if (msg.serverUrl && msg.listing) {
      fetchListingPhotos(msg.serverUrl, msg.listing).then((photos) => sendResponse({ ok: true, photos })).catch(() => sendResponse({ ok: false, photos: [] }));
      return true;
    }
    sendResponse({ ok: true, photos: [] });
    return false;
  }

  if (msg.type === "VL_UPLOAD_PHOTOS_MAIN") {
    const tabId = sender?.tab?.id || msg.tabId;
    const photos = msg.photos || batch?.photoCache || [];
    if (!tabId || !photos.length) {
      sendResponse({ attached: 0 });
      return false;
    }
    injectPhotosMainWorld(tabId, photos).then((r) => sendResponse(r)).catch(() => sendResponse({ attached: 0 }));
    return true;
  }

  if (msg.type === "VL_POPUP_FILL_CURRENT") {
    (async () => {
      try {
        const tabId = msg.tabId;
        await ensurePageAgentInjected(tabId);
        const photos = await fetchListingPhotos(msg.serverUrl, msg.listing);
        const res = await chrome.tabs.sendMessage(tabId, {
          type: "VL_AGENT_RUN",
          batchId: "popup-single",
          index: 1,
          total: 1,
          portal: msg.portal || { id: "current", name: "Поточна сторінка", lang: "es" },
          listing: msg.listing,
          dryRun: true,
          typingSpeed: "fast",
          autoSubmit: false,
          standalonePhotos: photos,
        });
        sendResponse({ ok: true, result: res });
      } catch (err) {
        sendResponse({ ok: false, error: String(err?.message || err) });
      }
    })();
    return true;
  }

  return false;
});

// Re-inject HUD if user navigates/redirects (e.g. OAuth login) while paused on a gate
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (!batch || !batch.active || !batch.awaitingUserResume || tabId !== batch.workerTabId) return;
  if (changeInfo.status !== "complete") return;
  ensurePageAgentInjected(tabId)
    .then(() => {
      if (!batch || !batch.pauseContext) return;
      chrome.tabs.sendMessage(tabId, {
        type: "VL_AGENT_RESTORE_HUD",
        pauseContext: batch.pauseContext,
      }).catch(() => {});
    })
    .catch(() => {});
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (!batch || !batch.active || tabId !== batch.workerTabId) return;
  batch.workerTabId = null;
  if (batch.awaitingUserResume) {
    resolveUserDecision("tab_closed");
  }
});
