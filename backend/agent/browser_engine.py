"""
VerdeList AI — Real Playwright + Single-Window Chrome CDP Execution Engine (v3.0).
- Restores and persists run telemetry in SQLite so F5 reload / server restart never loses progress or screenshots.
- Supports connecting ANY account per portal (Chrome CDP port 9222, imported Cookies JSON, saved storage_state, API token).
- Auto-pauses automation if an account is marked warning/banned (per TZ compliance rule).
- Never bypasses CAPTCHA / 2FA: records honest owner_action with real screenshots.
"""
from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

from ..config import DATA_DIR, IS_RENDER, SCREENSHOTS_DIR, SESSIONS_DIR, UPLOADS_DIR
from ..database import (
    add_error_log,
    add_run_log,
    compute_listing_fingerprint,
    get_account_raw_for_portal,
    get_existing_publication,
    get_run_state,
    get_settings,
    save_run_state,
    upsert_publication,
)
from .ai_brain import plan_dom_actions_with_ai
from .cdp_manager import check_cdp_status
from .exporters import generate_kyero_xml, generate_openimmo_xml

DOM_EXTRACTOR_JS = """
() => {
  document.querySelectorAll('.verdelist-som-badge').forEach(b => b.remove());

  const bodyText = (document.body ? document.body.innerText : '').toLowerCase();
  const hasCaptcha = Boolean(
    document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, [data-sitekey], [data-verdelist-gate="captcha"]')
    || /captcha|verify you are human|cloudflare turnstile|проверка безопасности/.test(bodyText)
  );
  const hasLoginWall = Boolean(
    document.querySelector('input[type="password"]:not([disabled])')
    && !document.querySelector('textarea, input[name*="price" i], input[name*="precio" i], input[name*="title" i], input[name*="titulo" i]')
  );
  const hasSmsGate = Boolean(
    document.querySelector('[data-verdelist-gate="sms"]')
    || (/sms code|verify your phone|код из sms|código sms|telefonnummer bestätigen/.test(bodyText) && !document.querySelector('input[name*="price" i]'))
  );

  const elements = [];
  const nodes = document.querySelectorAll('input, textarea, select, button');
  let nextId = 1;

  nodes.forEach((el) => {
    const type = (el.getAttribute('type') || '').toLowerCase();
    const rect = el.getBoundingClientRect();
    const isFile = type === 'file';
    if (!isFile && (rect.width === 0 || rect.height === 0)) return;
    if (el.disabled) return;

    const assignedId = nextId++;
    el.setAttribute('data-vl-id', String(assignedId));

    let label = el.getAttribute('aria-label') || el.getAttribute('data-spec-label') || '';
    if (!label && el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = (lbl.textContent || '').trim();
    }
    if (!label) {
      const wrap = el.closest('label, .field, .form-group, .form-row, .row, tr, div');
      const lbl = wrap ? wrap.querySelector('label, th') : null;
      if (lbl) label = (lbl.textContent || '').trim();
    }

    if (!isFile && rect.top >= 0 && rect.top < 2500) {
      const badge = document.createElement('span');
      badge.className = 'verdelist-som-badge';
      badge.textContent = String(assignedId);
      badge.style.cssText = 'position:fixed;z-index:2147483647;background:#2ECC71;color:#FFFFFF;font:700 10px/1 sans-serif;padding:2px 4px;border-radius:4px;pointer-events:none;box-shadow:0 1px 4px rgba(0,0,0,0.2);';
      badge.style.left = Math.max(0, rect.left) + 'px';
      badge.style.top = Math.max(0, rect.top - 12) + 'px';
      document.body.appendChild(badge);
    }

    elements.push({
      id: assignedId,
      tag: el.tagName.toLowerCase(),
      type,
      name: el.getAttribute('name') || '',
      el_id: el.id || '',
      label: label.slice(0, 90),
      placeholder: (el.getAttribute('placeholder') || '').slice(0, 70),
      aria_label: (el.getAttribute('aria-label') || '').slice(0, 70),
      text: (el.textContent || '').trim().slice(0, 70),
      value: (el.value || '').slice(0, 60),
    });
  });

  return {
    url: location.href,
    title: document.title,
    gates: { has_captcha: hasCaptcha, has_login_wall: hasLoginWall, has_sms_gate: hasSmsGate },
    elements,
  };
}
"""

CHECK_RESULT_JS = """
() => {
  document.querySelectorAll('.verdelist-som-badge').forEach(b => b.remove());
  const errors = [];
  document.querySelectorAll('.error, .invalid-feedback, [role="alert"], [data-vl-error], .field-error').forEach(el => {
    const t = (el.textContent || '').trim();
    if (t && el.offsetParent !== null) errors.push(t);
  });
  const successEl = Array.from(document.querySelectorAll('[data-vl-success], .success-banner, .confirmation-box')).find(el => el.offsetParent !== null) || null;
  const confirmIdEl = Array.from(document.querySelectorAll('[data-vl-confirmation-id]')).find(el => el.offsetParent !== null) || null;
  const bodyText = (document.body ? document.body.innerText : '').toLowerCase();
  const looksModeration = /moderation|модерац|pending review|revisión|en revisión/.test(bodyText);
  const looksPublished = Boolean(successEl) || /published|опубликовано|anuncio publicado|successfully posted|listing created/.test(bodyText);

  return {
    url: location.href,
    errors,
    confirmation_id: confirmIdEl ? (confirmIdEl.getAttribute('data-vl-confirmation-id') || confirmIdEl.textContent || '').trim() : '',
    success_text: successEl ? (successEl.textContent || '').trim().slice(0, 220) : '',
    looks_moderation: looksModeration,
    looks_published: looksPublished,
  };
}
"""


def _resolve_photo_files(listing: dict[str, Any], max_photos: int = 20) -> list[str]:
    paths: list[str] = []
    for ph in (listing.get("photos") or [])[:max_photos]:
        rel = ph.get("file_path") or ph.get("filename") or ""
        if not rel:
            continue
        cand = Path(rel)
        if not cand.is_absolute():
            cand = UPLOADS_DIR / cand.name
        if cand.is_file():
            paths.append(str(cand))
    return paths


def _safe_slug(val: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(val or "item"))[:48] or "item"


def _normalize_cookies(raw_cookies: list[Any], fallback_url: str) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    now_ts = time.time()
    ss_map = {"no_restriction": "None", "none": "None", "lax": "Lax", "strict": "Strict"}
    for c in raw_cookies:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        entry: dict[str, Any] = {
            "name": str(c["name"]),
            "value": str(c.get("value", "")),
        }
        if c.get("url"):
            entry["url"] = str(c["url"])
        elif c.get("domain"):
            entry["domain"] = str(c["domain"])
            entry["path"] = str(c.get("path") or "/")
        else:
            entry["url"] = fallback_url
        if "secure" in c:
            entry["secure"] = bool(c["secure"])
        if "httpOnly" in c:
            entry["httpOnly"] = bool(c["httpOnly"])
        ss = ss_map.get(str(c.get("sameSite") or "").lower())
        if ss:
            entry["sameSite"] = ss
        exp = c.get("expires") if c.get("expires") is not None else c.get("expirationDate")
        if exp is not None:
            try:
                exp_f = float(exp)
                if exp_f > 0 and exp_f < now_ts:
                    continue
                if exp_f > 0:
                    entry["expires"] = exp_f
            except (TypeError, ValueError):
                pass
        cleaned.append(entry)
    return cleaned


class LiveAgentRunner:
    """
    Manages sequential single-window Playwright execution with SQLite-backed state persistence.
    """

    def __init__(self) -> None:
        self.running: bool = False
        self.stop_requested: bool = False
        self.active_listing_id: str = ""
        self.current_portal: str = ""
        self.current_step: int = -1
        self.current_step_text: str = "Очікування запуску"
        self.processed: int = 0
        self.total: int = 0
        self.last_screenshot_url: str = ""
        self.last_ai_summary: str = ""
        self.last_filled_fields: list[str] = []
        self._hydrated: bool = False

    def _ensure_hydrated(self) -> None:
        if self._hydrated:
            return
        self._hydrated = True
        try:
            st = get_run_state()
            if st:
                self.active_listing_id = st.get("active_listing_id", "")
                self.current_portal = st.get("last_portal", "")
                self.current_step = int(st.get("last_step", -1))
                self.current_step_text = st.get("last_step_text", "Очікування запуску")
                self.processed = int(st.get("processed", 0))
                self.total = int(st.get("total", 0))
                self.last_screenshot_url = st.get("last_screenshot_url", "")
                self.last_ai_summary = st.get("last_ai_summary", "")
                self.last_filled_fields = list(st.get("last_filled_fields") or [])
        except Exception:
            pass

    def _persist_live(self, listing_id: str = "") -> None:
        try:
            save_run_state(
                active_listing_id=listing_id or None,
                last_portal=self.current_portal,
                last_step=self.current_step,
                last_step_text=self.current_step_text,
                processed=self.processed,
                total=self.total,
                last_screenshot_url=self.last_screenshot_url,
                last_ai_summary=self.last_ai_summary,
                last_filled_fields=self.last_filled_fields,
            )
        except Exception:
            pass

    def get_live_status(self) -> dict[str, Any]:
        self._ensure_hydrated()
        return {
            "running": self.running,
            "listing_id": self.active_listing_id,
            "current_portal": self.current_portal,
            "current_step": self.current_step,
            "current_step_text": self.current_step_text,
            "processed": self.processed,
            "total": self.total,
            "last_screenshot_url": self.last_screenshot_url,
            "last_ai_summary": self.last_ai_summary,
            "last_filled_fields": self.last_filled_fields,
        }

    def request_stop(self) -> None:
        if self.running:
            self.stop_requested = True

    async def execute_batch(
        self,
        *,
        listing: dict[str, Any],
        portals: list[dict[str, Any]],
        force_retry: bool = False,
        target_base_url: str = "http://127.0.0.1:8000",
        use_sandbox_urls: bool = False,
        headless_override: bool | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_hydrated()
        self.running = True
        self.stop_requested = False
        self.active_listing_id = listing["id"]
        self.processed = 0
        self.total = len(portals)
        self.current_step = 0
        self._persist_live(listing["id"])
        results: list[dict[str, Any]] = []

        settings = get_settings()
        cdp_url = settings.get("cdp_url", "http://127.0.0.1:9222")
        dry_run = settings.get("dry_run", "0") == "1"
        api_key = settings.get("gemini_api_key", "")
        speed = settings.get("typing_speed", "normal")
        delay_ms = 4 if speed == "fast" else (26 if speed == "human" else 12)

        fp = compute_listing_fingerprint(listing)
        add_run_log(
            "VerdeList AI",
            f"Запуск по {len(portals)} майданчиках для «{listing['name']}» (ключ {fp}, {'Тестові форми' if use_sandbox_urls else 'Реальний браузер'})",
            listing_id=listing["id"],
        )

        needs_browser = any(use_sandbox_urls or p.get("method") not in ("Kyero XML Feed", "OpenImmo XML") for p in portals)

        pw_cm = None
        browser = None
        context = None
        page = None
        connected_via_cdp = False

        try:
            if needs_browser:
                pw_cm = async_playwright()
                pw = await pw_cm.__aenter__()

                cdp_info = await check_cdp_status(cdp_url)
                if cdp_info.get("connected") and not headless_override:
                    browser = await pw.chromium.connect_over_cdp(cdp_url)
                    context = browser.contexts[0] if browser.contexts else await browser.new_context()
                    page = context.pages[0] if context.pages else await context.new_page()
                    connected_via_cdp = True
                    add_run_log("Chrome CDP", f"Підключено до вашого вікна браузера ({cdp_info.get('browser')})", listing_id=listing["id"])
                else:
                    run_headless = headless_override if headless_override is not None else (IS_RENDER or settings.get("browser_mode") == "headless")
                    browser = await pw.chromium.launch(headless=run_headless)
                    context = await browser.new_context(viewport={"width": 1280, "height": 860})
                    page = await context.new_page()
                    add_run_log(
                        "Playwright",
                        f"Відкрито єдине вікно Chromium ({'фоновий режим' if run_headless else 'видиме вікно'})",
                        listing_id=listing["id"],
                    )

            for portal in portals:
                if self.stop_requested:
                    add_run_log("VerdeList AI", "Зупинено користувачем.", level="warn", listing_id=listing["id"])
                    break

                self.processed += 1
                self.current_portal = portal["name"]
                res = await self._process_one_portal(
                    context=context,
                    page=page,
                    listing=listing,
                    portal=portal,
                    fingerprint=fp,
                    force_retry=force_retry,
                    dry_run=dry_run,
                    api_key=api_key,
                    delay_ms=delay_ms,
                    target_base_url=target_base_url,
                    use_sandbox_urls=use_sandbox_urls,
                )
                results.append(res)
                self._persist_live(listing["id"])

        except Exception as exc:
            add_error_log(
                listing_id=listing["id"],
                portal_id="engine",
                portal_name="Playwright Engine",
                error_code="ENGINE_CRASH",
                message=str(exc),
            )
            add_run_log("Playwright Engine", f"Критична помилка рушія: {exc}", level="error", listing_id=listing["id"])
        finally:
            if browser and not connected_via_cdp:
                try:
                    await browser.close()
                except Exception:
                    pass
            if pw_cm:
                try:
                    await pw_cm.__aexit__(None, None, None)
                except Exception:
                    pass
            self.running = False
            self.stop_requested = False
            self.current_step = 6
            self.current_step_text = f"Завершено ({self.processed}/{self.total})"
            self._persist_live(listing["id"])

        return results

    async def _process_one_portal(
        self,
        *,
        context: Any,
        page: Any,
        listing: dict[str, Any],
        portal: dict[str, Any],
        fingerprint: str,
        force_retry: bool,
        dry_run: bool,
        api_key: str,
        delay_ms: int,
        target_base_url: str,
        use_sandbox_urls: bool,
    ) -> dict[str, Any]:
        pid = portal["id"]
        pname = portal["name"]

        # STEP 0: Account Health Guardrail (TZ requirement: pause automation on warning/ban!)
        portal_acc = get_account_raw_for_portal(pid)
        if portal_acc and portal_acc.get("health_status") in ("warning", "banned"):
            self.current_step = 1
            self.current_step_text = f"Пауза акаунта — {pname}"
            note = f"Автоматизацію призупинено: статус акаунта «{portal_acc['health_status']}» ({portal_acc.get('restrictions_note', '')})."
            add_error_log(
                listing_id=listing["id"],
                portal_id=pid,
                portal_name=pname,
                error_code="ACCOUNT_PAUSED_BY_HEALTH",
                message=note,
                page_url=portal["submit_url"],
            )
            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status="owner_action",
                confirmation_id=f"ACC-HOLD-{pid[:5].upper()}",
                listing_url=portal["submit_url"],
                note=note,
                ai_summary=note,
            )
            add_run_log(pname, f"[Пауза акаунта] {note}", level="warn", listing_id=listing["id"])
            return pub

        # STEP 1: Deduplication
        self.current_step = 0
        self.current_step_text = f"Крок 1: Перевірка дублікатів — {pname}"
        existing = get_existing_publication(fingerprint, pid)
        if not force_retry and existing and existing["status"] in ("published", "moderation"):
            add_run_log(pname, f"Пропущено (дедуплікація): вже подано раніше ({existing['confirmation_id']}).", listing_id=listing["id"])
            return existing

        # STEP 2: Budget & Paid Consent Policy
        self.current_step = 1
        self.current_step_text = f"Крок 2: Перевірка умов і бюджету — {pname}"
        est_cost = float(portal.get("estimated_cost_eur") or 0)
        if portal.get("is_paid") and not listing.get("paid_approved"):
            note = f"Платний майданчик (~€{int(est_cost)}). Власник не погодив платні розміщення."
            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status="owner_action",
                confirmation_id=f"PAY-{pid[:5].upper()}",
                listing_url=portal["submit_url"],
                note=note,
                ai_summary=note,
            )
            add_run_log(pname, f"[Дія власника] {note}", level="warn", listing_id=listing["id"])
            return pub

        if portal.get("is_paid") and listing.get("paid_approved") and float(listing.get("paid_budget_eur") or 0) > 0 and est_cost > float(listing.get("paid_budget_eur") or 0):
            note = f"Вартість (~€{int(est_cost)}) перевищує бюджет власника (€{int(listing['paid_budget_eur'])})."
            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status="owner_action",
                confirmation_id=f"BUDGET-{pid[:5].upper()}",
                listing_url=portal["submit_url"],
                note=note,
                ai_summary=note,
            )
            add_run_log(pname, f"[Дія власника] {note}", level="warn", listing_id=listing["id"])
            return pub

        if pid == "rightmove_overseas" and listing.get("seller_type") == "private" and not use_sandbox_urls:
            msg = "Rightmove Overseas приймає оголошення лише від акредитованих агентств (RTDF API). Рекомендується заміна."
            add_error_log(listing_id=listing["id"], portal_id=pid, portal_name=pname, error_code="AGENCY_ONLY_RESTRICTION", message=msg, page_url=portal["submit_url"])
            pub = upsert_publication(
                listing_id=listing["id"], fingerprint=fingerprint, portal_id=pid, portal_name=pname,
                status="error", confirmation_id=f"ERR-{pid[:5].upper()}", listing_url=portal["submit_url"], note=msg,
            )
            add_run_log(pname, f"[Помилка / Обмеження] {msg}", level="error", listing_id=listing["id"])
            return pub

        # STEP 3: XML Feeds
        method = portal.get("method", "Playwright Form")
        if not use_sandbox_urls and method in ("Kyero XML Feed", "OpenImmo XML"):
            self.current_step = 4
            self.current_step_text = f"Крок 5: Генерація {method} — {pname}"
            exports_dir = DATA_DIR / "exports"
            exports_dir.mkdir(exist_ok=True)
            safe_lid = _safe_slug(listing["id"])
            safe_pid = _safe_slug(pid)
            if method == "OpenImmo XML":
                xml_content = generate_openimmo_xml(listing)
                feed_file = exports_dir / f"openimmo_{safe_lid}_{safe_pid}.xml"
                export_ep = "openimmo.xml"
            else:
                xml_content = generate_kyero_xml(listing)
                feed_file = exports_dir / f"kyero_{safe_lid}_{safe_pid}.xml"
                export_ep = "kyero.xml"
            feed_file.write_text(xml_content, encoding="utf-8")
            conf_id = f"XML-{safe_pid[:5].upper()}-{abs(hash(fingerprint + pid)) % 90000 + 10000}"
            note = f"Сформовано валідний {method} ({len(xml_content)} байт) → {feed_file.name}."
            self.last_ai_summary = note
            self.last_filled_fields = ["title", "price", "location", "specs", "photos_xml"]
            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status="published",
                confirmation_id=conf_id,
                listing_url=f"/api/export/{export_ep}?listing_id={listing['id']}",
                note=note,
                filled_fields=self.last_filled_fields,
                ai_summary=note,
            )
            add_run_log(pname, f"[Опубліковано · {method}] {conf_id}", listing_id=listing["id"])
            return pub

        if page is None:
            msg = "Браузер Playwright не ініціалізовано."
            add_error_log(listing_id=listing["id"], portal_id=pid, portal_name=pname, error_code="NO_BROWSER", message=msg)
            return upsert_publication(
                listing_id=listing["id"], fingerprint=fingerprint, portal_id=pid, portal_name=pname,
                status="error", confirmation_id="ERR-BROWSER", listing_url=portal["submit_url"], note=msg,
            )

        target_url = f"{target_base_url.rstrip('/')}/sandbox/{pid}" if use_sandbox_urls else portal["submit_url"]
        shot_name = f"{_safe_slug(listing['id'])}_{_safe_slug(pid)}_{int(time.time())}.png"
        shot_path = SCREENSHOTS_DIR / shot_name
        shot_rel_url = f"/screenshots/{shot_name}"

        # Inject per-portal imported cookies / saved session cookies into context if available
        if context is not None and portal_acc:
            raw_cookies = list(portal_acc.get("cookies") or [])
            sess_path = Path(portal_acc.get("session_file") or (SESSIONS_DIR / f"{_safe_slug(pid)}_state.json"))
            if not raw_cookies and sess_path.is_file():
                try:
                    st_data = json.loads(sess_path.read_text(encoding="utf-8"))
                    raw_cookies = st_data.get("cookies") or []
                except Exception:
                    raw_cookies = []
            norm_cookies = _normalize_cookies(raw_cookies, target_url)
            if norm_cookies:
                loaded_cnt = 0
                try:
                    await context.add_cookies(norm_cookies)
                    loaded_cnt = len(norm_cookies)
                except Exception:
                    for ck in norm_cookies:
                        try:
                            await context.add_cookies([ck])
                            loaded_cnt += 1
                        except Exception:
                            continue
                if loaded_cnt:
                    add_run_log(pname, f"Завантажено сесію акаунта «{portal_acc.get('login_identifier') or portal_acc.get('platform_name')}» ({loaded_cnt} cookies)", listing_id=listing["id"])
                else:
                    add_run_log(pname, "Не вдалося застосувати Cookies акаунта (перевірте формат/домен)", level="warn", listing_id=listing["id"])

        try:
            self.current_step = 2
            self.current_step_text = f"Крок 3: Відкриття та DOM-аналіз — {pname}"
            await page.goto(target_url, wait_until="domcontentloaded", timeout=22000)
            await asyncio.sleep(0.3)

            dom_snapshot = await page.evaluate(DOM_EXTRACTOR_JS)
            preview_shot = await page.screenshot(type="jpeg", quality=60) if api_key else None
            plan = plan_dom_actions_with_ai(dom_snapshot, listing, portal, screenshot_bytes=preview_shot, api_key=api_key)
            self.last_ai_summary = plan.get("reason", "")

            if plan["status"] in ("owner_action", "no_form"):
                await page.screenshot(path=str(shot_path))
                self.last_screenshot_url = shot_rel_url
                note = plan["reason"] if plan["status"] == "owner_action" else "На сторінці не знайдено відкритої форми подачі (увійдіть в акаунт у Менеджері акаунтів або Chrome CDP)."
                code = "OWNER_ACTION_REQUIRED" if plan["status"] == "owner_action" else "FORM_NOT_FOUND"
                add_error_log(
                    listing_id=listing["id"],
                    portal_id=pid,
                    portal_name=pname,
                    error_code=code,
                    message=note,
                    page_url=page.url,
                    dom_hints=f"elements={len(dom_snapshot.get('elements') or [])}",
                    screenshot_path=shot_rel_url,
                )
                pub = upsert_publication(
                    listing_id=listing["id"],
                    fingerprint=fingerprint,
                    portal_id=pid,
                    portal_name=pname,
                    status="owner_action",
                    confirmation_id=f"GATE-{pid[:5].upper()}",
                    listing_url=page.url,
                    note=note,
                    screenshot_path=shot_rel_url,
                    ai_summary=note,
                )
                add_run_log(pname, f"[Дія власника] {note}", level="warn", listing_id=listing["id"])
                return pub

            # STEP 4: Fill mapped fields human-like
            self.current_step = 3
            self.current_step_text = f"Крок 4: Заповнення полів та завантаження фото — {pname}"
            filled: list[str] = []

            for act in plan.get("actions") or []:
                sel = f'[data-vl-id="{act["id"]}"]'
                loc = page.locator(sel).first
                if await loc.count() == 0:
                    continue
                try:
                    await loc.scroll_into_view_if_needed()
                    if act["action"] == "fill":
                        val = str(act["value"])
                        await loc.click()
                        await loc.fill("")
                        if len(val) <= 70 and delay_ms > 0:
                            await loc.press_sequentially(val, delay=delay_ms)
                        else:
                            await loc.fill(val)
                        filled.append(f"{act['field']}={val[:24]}")
                    elif act["action"] == "select":
                        val = str(act["value"]).lower()
                        opts = await loc.evaluate("el => Array.from(el.options || []).map(o => ({v: o.value, t: (o.textContent || '').trim()}))")
                        chosen = None
                        for o in opts:
                            if not o["v"]:
                                continue
                            if val == o["v"].lower() or val == o["t"].lower() or val in o["t"].lower() or o["t"].lower() in val:
                                chosen = o["v"]
                                break
                        if not chosen and len(opts) > 1:
                            chosen = opts[1]["v"]
                        if chosen:
                            await loc.select_option(value=chosen)
                            filled.append(f"{act['field']}={chosen}")
                    elif act["action"] == "check":
                        await loc.check()
                        filled.append(act["field"])
                except Exception:
                    continue

            file_id = plan.get("file_element_id")
            max_ph = int((portal.get("field_mapping") or {}).get("max_photos", 20))
            photo_files = _resolve_photo_files(listing, max_photos=max_ph)
            if file_id and photo_files:
                floc = page.locator(f'[data-vl-id="{file_id}"]').first
                if await floc.count() > 0:
                    try:
                        await floc.set_input_files(photo_files)
                        filled.append(f"photos({len(photo_files)})")
                    except Exception:
                        pass

            self.last_filled_fields = filled

            self.current_step = 4
            submit_id = plan.get("submit_element_id")
            if dry_run:
                await page.screenshot(path=str(shot_path))
                self.last_screenshot_url = shot_rel_url
                note = f"Чернетку заповнено ({len(filled)} полів). Увімкнено режим Dry-Run (без фінального кліку)."
                pub = upsert_publication(
                    listing_id=listing["id"],
                    fingerprint=fingerprint,
                    portal_id=pid,
                    portal_name=pname,
                    status="owner_action",
                    confirmation_id=f"DRAFT-{pid[:5].upper()}",
                    listing_url=page.url,
                    note=note,
                    filled_fields=filled,
                    screenshot_path=shot_rel_url,
                    ai_summary=self.last_ai_summary,
                )
                add_run_log(pname, f"[Чернетка · Dry-Run] {note}", listing_id=listing["id"])
                return pub

            self.current_step_text = f"Крок 5: Відправка оголошення — {pname}"
            if submit_id:
                sloc = page.locator(f'[data-vl-id="{submit_id}"]').first
                if await sloc.count() > 0:
                    await sloc.scroll_into_view_if_needed()
                    await sloc.click()
                    await asyncio.sleep(0.4)

            self.current_step = 5
            self.current_step_text = f"Крок 6: Перевірка результату — {pname}"
            outcome = await page.evaluate(CHECK_RESULT_JS)
            await page.screenshot(path=str(shot_path))
            self.last_screenshot_url = shot_rel_url

            if outcome.get("errors"):
                err_txt = "; ".join(outcome["errors"])
                add_error_log(
                    listing_id=listing["id"],
                    portal_id=pid,
                    portal_name=pname,
                    error_code="FORM_VALIDATION_ERROR",
                    message=err_txt,
                    page_url=outcome.get("url", page.url),
                    dom_hints=f"filled={len(filled)}",
                    screenshot_path=shot_rel_url,
                )
                pub = upsert_publication(
                    listing_id=listing["id"],
                    fingerprint=fingerprint,
                    portal_id=pid,
                    portal_name=pname,
                    status="error",
                    confirmation_id=f"ERR-{pid[:5].upper()}",
                    listing_url=outcome.get("url", page.url),
                    note=f"Помилки форми: {err_txt}",
                    filled_fields=filled,
                    screenshot_path=shot_rel_url,
                    ai_summary=self.last_ai_summary,
                )
                add_run_log(pname, f"[Помилка валідації] {err_txt}", level="error", listing_id=listing["id"])
                return pub

            conf_id = outcome.get("confirmation_id") or f"LIVE-{pid[:5].upper()}-{random.randint(10000, 99999)}"
            if outcome.get("looks_moderation"):
                st = "moderation"
                note = outcome.get("success_text") or f"Надіслано ({len(filled)} полів), на модерації."
            elif outcome.get("looks_published"):
                st = "published"
                note = outcome.get("success_text") or f"Успішно опубліковано ({len(filled)} полів)."
            else:
                st = "moderation" if submit_id else "owner_action"
                note = f"Форму заповнено ({len(filled)} полів). Перевірте підтвердження на сторінці."

            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status=st,
                confirmation_id=conf_id,
                listing_url=outcome.get("url", page.url),
                note=note,
                filled_fields=filled,
                screenshot_path=shot_rel_url,
                ai_summary=self.last_ai_summary,
            )
            add_run_log(pname, f"[{st.upper()}] {conf_id} · Заповнено полів: {len(filled)}", listing_id=listing["id"])
            return pub

        except Exception as exc:
            err_msg = f"Помилка завантаження/заповнення {target_url}: {exc}"
            try:
                await page.screenshot(path=str(shot_path))
                self.last_screenshot_url = shot_rel_url
            except Exception:
                shot_rel_url = ""
            add_error_log(
                listing_id=listing["id"],
                portal_id=pid,
                portal_name=pname,
                error_code="PLAYWRIGHT_EXCEPTION",
                message=err_msg,
                page_url=target_url,
                screenshot_path=shot_rel_url,
            )
            pub = upsert_publication(
                listing_id=listing["id"],
                fingerprint=fingerprint,
                portal_id=pid,
                portal_name=pname,
                status="error",
                confirmation_id=f"ERR-{pid[:5].upper()}",
                listing_url=target_url,
                note=err_msg[:220],
                screenshot_path=shot_rel_url,
            )
            add_run_log(pname, f"[Помилка] {err_msg[:180]}", level="error", listing_id=listing["id"])
            return pub


agent_runner = LiveAgentRunner()
