// VerdeList AI Chrome Live Agent v2.0.0 — Lightweight Page Bridge
// Runs ONLY on VerdeList web app origins. Zero background timers when idle!

(() => {
  if (window.__vlBridgeLoaded) return;
  window.__vlBridgeLoaded = true;

  const EXT_VERSION = chrome.runtime.getManifest().version || "2.0.0";
  document.documentElement.dataset.verdelistExtVersion = EXT_VERSION;

  let batchPort = null;
  let keepaliveTimer = null;

  function postToPage(payload) {
    try {
      window.postMessage({ source: "verdelist-ext", ...payload }, window.location.origin);
    } catch {}
  }

  function cleanupPort() {
    if (keepaliveTimer) {
      clearInterval(keepaliveTimer);
      keepaliveTimer = null;
    }
    if (batchPort) {
      try { batchPort.disconnect(); } catch {}
      batchPort = null;
    }
  }

  function attachBatchPort(initialPayload) {
    cleanupPort();
    try {
      batchPort = chrome.runtime.connect({ name: "vl-batch" });
    } catch (err) {
      postToPage({ type: "VL_ERROR", code: "EXT_RELOAD_REQUIRED", message: "Розширення оновлено — оновіть сторінку (F5)." });
      return;
    }

    batchPort.onMessage.addListener((msg) => {
      if (!msg || !msg.type) return;
      postToPage(msg);
      if (msg.type === "VL_BATCH_DONE" || msg.type === "VL_ERROR") {
        cleanupPort();
      }
    });

    batchPort.onDisconnect.addListener(() => {
      cleanupPort();
    });

    // Keep MV3 service worker awake ONLY while an active batch is running
    keepaliveTimer = setInterval(() => {
      if (!batchPort) return;
      try {
        batchPort.postMessage({ type: "VL_KEEPALIVE" });
      } catch {
        cleanupPort();
      }
    }, 20000);

    if (initialPayload) {
      try {
        batchPort.postMessage(initialPayload);
      } catch (err) {
        cleanupPort();
        postToPage({ type: "VL_ERROR", code: "SEND_FAILED", message: String(err?.message || err) });
      }
    }
  }

  // One-shot handshake on page load (no idle timers!)
  try {
    chrome.runtime.sendMessage({ type: "VL_PING" }, (resp) => {
      if (chrome.runtime.lastError) return;
      const running = Boolean(resp && resp.running);
      postToPage({
        type: "VL_EXT_READY",
        version: EXT_VERSION,
        running,
        activeBatch: resp?.activeBatch || null,
      });
      if (running) {
        attachBatchPort({ type: "VL_REATTACH" });
      }
    });
  } catch {}

  // Listen for commands from the VerdeList web app
  window.addEventListener("message", (event) => {
    if (event.source !== window || !event.data || event.data.source !== "verdelist-web") return;
    const msg = event.data;

    if (msg.type === "VL_PING") {
      try {
        chrome.runtime.sendMessage({ type: "VL_PING" }, (resp) => {
          if (chrome.runtime.lastError) {
            postToPage({ type: "VL_PONG", reqId: msg.reqId, version: EXT_VERSION, running: false, activeBatch: null });
            return;
          }
          postToPage({
            type: "VL_PONG",
            reqId: msg.reqId,
            version: EXT_VERSION,
            running: Boolean(resp?.running),
            activeBatch: resp?.activeBatch || null,
          });
          postToPage({
            type: "VL_EXT_READY",
            version: EXT_VERSION,
            running: Boolean(resp?.running),
            activeBatch: resp?.activeBatch || null,
          });
        });
      } catch {
        postToPage({ type: "VL_ERROR", code: "EXT_RELOAD_REQUIRED", message: "Оновіть сторінку (F5) для повторного зв'язку з розширенням." });
      }
      return;
    }

    if (msg.type === "VL_RUN_BATCH") {
      attachBatchPort({
        type: "VL_RUN_BATCH",
        batchId: msg.batchId || `batch-${Date.now()}`,
        serverUrl: msg.serverUrl || window.location.origin,
        listing: msg.listing,
        portals: msg.portals || [],
        dryRun: Boolean(msg.dryRun),
        typingSpeed: msg.typingSpeed || "normal",
        autoSubmit: msg.autoSubmit !== false,
      });
      return;
    }

    if (msg.type === "VL_STOP_BATCH" || msg.type === "VL_RESUME_PORTAL" || msg.type === "VL_SKIP_PORTAL") {
      if (batchPort) {
        try {
          batchPort.postMessage(msg);
          return;
        } catch {}
      }
      try {
        chrome.runtime.sendMessage(msg);
      } catch {}
    }
  });

  window.addEventListener("beforeunload", cleanupPort);
})();
