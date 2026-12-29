"""
VerdeList AI — Full-Stack FastAPI Server v5.0
- 3-Layer Failproof Playwright + Chrome CDP + HTTP/DOM Engine
- Live Real Spanish Apartment Finder (Green-Acres / Pisos.com + Verified HD Photos)
- Universal URL Listing Importer + Live URL Form Inspector + 1-Click Account Connection Tester
- SQLite Persistence, Accounts Vault, 6-Tab Master Excel (.xlsx), XML/CSV/JSON Exports
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import random
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent.browser_engine import agent_runner
from .agent.cdp_manager import check_cdp_status, launch_chrome_cdp
from .agent.content_studio import (
    fetch_real_spanish_apartment,
    generate_marketing_kit,
    generate_rich_multilingual_texts,
)
from .agent.discovery import discover_marketplaces
from .agent.exporters import (
    generate_csv_report,
    generate_kyero_xml,
    generate_openimmo_xml,
    generate_playwright_script,
)
from .agent.http_fallback_engine import inspect_url_live
from .agent.photo_fetcher import inspect_image_bytes, validate_public_http_url
from .agent.url_importer import import_listing_from_url
from .agent.xlsx_exporter import build_master_xlsx
from .config import BASE_DIR, DATA_DIR, EXCLUDED_DEFAULT, IS_RENDER, SCREENSHOTS_DIR, UPLOADS_DIR
from .database import (
    add_channel_item,
    add_error_log,
    add_interim_report,
    add_run_log,
    clear_error_logs,
    clear_run_logs,
    compute_listing_fingerprint,
    delete_account,
    delete_channel_item,
    delete_interim_report,
    delete_listing,
    delete_portal,
    export_full_snapshot,
    get_account_raw,
    get_account_raw_for_portal,
    get_existing_publication,
    get_listing,
    get_portal,
    get_publications_for_listing,
    get_run_state,
    get_settings,
    import_full_snapshot,
    init_db,
    list_accounts,
    list_channel_items,
    list_error_logs,
    list_interim_reports,
    list_listings,
    list_portals,
    list_run_logs,
    replace_portal_in_db,
    reset_publications_for_listing,
    resolve_error_log,
    save_listing,
    save_run_state,
    update_settings,
    upsert_account,
    upsert_portal,
    upsert_publication,
)
from .portals_seed import REPLACEMENT_PORTALS
from .sandbox_portals import evaluate_sandbox_post, render_sandbox_portal_html

init_db()

app = FastAPI(title="VerdeList AI — Universal Listing Agent v6.0", version="6.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.mount("/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

_ALLOWED_UPLOAD_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB per photo


def _safe_id(raw: str, prefix: str = "item") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(raw or "")).strip(".-")[:60]
    return cleaned or f"{prefix}-{int(time.time())}"


def _check_exclusions(name: str, url: str) -> None:
    settings = get_settings()
    extra = [x.strip().lower() for x in settings.get("excluded_keywords", "").split(",") if x.strip()]
    banned = set(EXCLUDED_DEFAULT) | set(extra)
    hay = f"{name} {url}".lower()
    for b in banned:
        if b and b in hay:
            raise HTTPException(
                status_code=400,
                detail=f"Майданчик «{b}» заблоковано списком винятків (Idealista та Fotocasa заборонені).",
            )


def _resolve_listing_or_default(listing_id: str) -> dict[str, Any]:
    if listing_id:
        found = get_listing(listing_id)
        if not found:
            raise HTTPException(status_code=404, detail="Картку не знайдено")
        return found
    listings = list_listings()
    if not listings:
        raise HTTPException(status_code=404, detail="Немає жодної картки")
    return listings[0]


# ==================== STATIC FRONTEND & PRESENTATION ====================
@app.get("/")
def serve_index():
    return FileResponse(BASE_DIR / "index.html", media_type="text/html")


@app.get("/presentation")
def serve_presentation():
    return FileResponse(BASE_DIR / "presentation.html", media_type="text/html")


@app.get("/presentation.pdf")
def serve_presentation_pdf():
    pdf_path = BASE_DIR / "VerdeList_AI_Presentation.pdf"
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="PDF-файл презентації ще не згенеровано")
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="VerdeList_AI_Presentation.pdf"'},
    )


@app.get("/styles.css")
def serve_css():
    return FileResponse(BASE_DIR / "styles.css", media_type="text/css")


@app.get("/app.js")
def serve_js():
    return FileResponse(BASE_DIR / "app.js", media_type="application/javascript")


@app.get("/avatar.jpg")
def serve_avatar():
    return FileResponse(BASE_DIR / "avatar.jpg", media_type="image/jpeg")


@app.get("/favicon.ico")
def serve_favicon():
    return FileResponse(BASE_DIR / "chrome-extension" / "icons" / "icon48.png", media_type="image/png")


@app.get("/health")
def health():
    return {"ok": True, "service": "verdelist-ai", "version": "6.0.0"}


# ==================== LIVE SANDBOX PORTALS (GET + REAL POST) ====================
@app.get("/sandbox/{portal_id}", response_class=HTMLResponse)
def sandbox_portal_get(portal_id: str):
    portal = get_portal(portal_id) or REPLACEMENT_PORTALS.get(portal_id)
    if not portal:
        portal = {"id": portal_id, "name": f"Sandbox Portal ({portal_id})", "lang": "en", "niche": "universal", "category": "Маркетплейс"}
    return HTMLResponse(render_sandbox_portal_html(portal))


@app.post("/sandbox/{portal_id}", response_class=HTMLResponse)
async def sandbox_portal_post(portal_id: str, request: Request):
    portal = get_portal(portal_id) or REPLACEMENT_PORTALS.get(portal_id)
    if not portal:
        portal = {"id": portal_id, "name": f"Sandbox Portal ({portal_id})", "lang": "en", "niche": "universal", "category": "Маркетплейс"}
    form = await request.form()
    title = str(form.get("titulo") or form.get("title") or "").strip()
    price = str(form.get("precio") or form.get("price") or "").strip()
    photos_list = form.getlist("photos") if hasattr(form, "getlist") else []
    photos_count = sum(1 for item in photos_list if getattr(item, "filename", None))
    post_res = evaluate_sandbox_post(portal, title=title, price=price, photos_count=photos_count)
    return HTMLResponse(render_sandbox_portal_html(portal, post_result=post_res))


# ==================== FULL PERSISTENT STATE ====================
@app.get("/api/state")
async def api_state(listing_id: str = Query(default="")):
    listings = list_listings()
    saved_run = get_run_state()
    preferred_id = listing_id or saved_run.get("active_listing_id", "")
    active_id = preferred_id if any(x["id"] == preferred_id for x in listings) else (listings[0]["id"] if listings else "")
    if listing_id and active_id == listing_id and saved_run.get("active_listing_id") != listing_id:
        save_run_state(active_listing_id=listing_id)

    portals = list_portals()
    pubs = get_publications_for_listing(active_id) if active_id else {}
    settings = get_settings()
    cdp = await check_cdp_status(settings.get("cdp_url", "http://127.0.0.1:9222"))

    safe_settings = dict(settings)
    has_key = bool(safe_settings.get("gemini_api_key", "").strip())
    safe_settings["gemini_api_key_set"] = "1" if has_key else "0"
    safe_settings["gemini_api_key"] = ""

    return {
        "ok": True,
        "is_cloud": IS_RENDER,
        "active_listing_id": active_id,
        "listings": listings,
        "portals": portals,
        "publications": pubs,
        "accounts": list_accounts(),
        "interim_reports": list_interim_reports(),
        "channel_items": list_channel_items(),
        "errors": list_error_logs(100),
        "logs": list_run_logs(120),
        "live": agent_runner.get_live_status(),
        "cdp": cdp,
        "settings": safe_settings,
    }


# ==================== LISTINGS, REAL SPAIN FINDER, URL IMPORTER & CONTENT STUDIO ====================
@app.post("/api/listings")
def api_save_listing(payload: dict[str, Any]):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Некоректний формат картки")
    try:
        payload["price"] = max(0.0, float(payload.get("price") or 0))
        payload["paid_budget_eur"] = max(0.0, float(payload.get("paid_budget_eur") or 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Ціна та бюджет мають бути числами")
    payload["id"] = _safe_id(str(payload.get("id") or ""), prefix="item")
    saved = save_listing(payload)
    save_run_state(active_listing_id=saved["id"])
    add_run_log("Картка", f"Збережено картку «{saved['name']}» ({saved['price']} {saved['currency']})", listing_id=saved["id"])
    return {"ok": True, "listing": saved}


@app.post("/api/listings/random-spain")
async def api_random_spain_listing():
    api_key = get_settings().get("gemini_api_key", "")
    item = await fetch_real_spanish_apartment(api_key=api_key)
    saved = save_listing(item)
    save_run_state(active_listing_id=saved["id"])
    src = (saved.get("specs") or {}).get("Портал-джерело", "Іспанія")
    add_run_log(
        "Real Finder",
        f"Знайдено реальну квартиру ({src}): «{saved['name']}» — {len(saved.get('photos') or [])} реальних фото та 5 мов",
        listing_id=saved["id"],
    )
    return {"ok": True, "listing": saved}


class ImportUrlIn(BaseModel):
    url: str
    max_photos: int = 6


@app.post("/api/listings/import-url")
async def api_import_listing_url(body: ImportUrlIn):
    api_key = get_settings().get("gemini_api_key", "")
    try:
        item = await import_listing_from_url(body.url, max_photos=body.max_photos, api_key=api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Не вдалося імпортувати URL: {str(exc)[:180]}")

    extraction_method = item.pop("_extraction_method", "json_ld+og")
    imported_from = item.pop("_imported_from", body.url)
    raw_desc = item.pop("_raw_desc", "")
    item["texts"] = await asyncio.to_thread(generate_rich_multilingual_texts, item, api_key)
    if raw_desc and len(raw_desc) > 40:
        lang_key = "es" if ".es" in imported_from.lower() else "en"
        if lang_key in item["texts"]:
            item["texts"][lang_key]["description"] = raw_desc[:1000]

    saved = save_listing(item)
    save_run_state(active_listing_id=saved["id"])
    add_run_log(
        "URL Імпорт",
        f"Імпортовано «{saved['name']}» ({len(saved.get('photos') or [])} фото) з {imported_from}",
        listing_id=saved["id"],
    )
    return {
        "ok": True,
        "listing": saved,
        "imported_from": imported_from,
        "photos_downloaded": len(saved.get("photos") or []),
        "extraction_method": extraction_method,
    }


@app.get("/api/listings/{listing_id}/marketing-kit")
def api_marketing_kit(listing_id: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    return {"ok": True, "kit": generate_marketing_kit(listing)}


@app.delete("/api/listings/{listing_id}")
def api_delete_listing(listing_id: str):
    if agent_runner.running and agent_runner.active_listing_id == listing_id:
        raise HTTPException(status_code=409, detail="Не можна видалити картку під час роботи агента.")
    if len(list_listings()) <= 1:
        raise HTTPException(status_code=400, detail="Неможливо видалити останню картку.")
    listing = get_listing(listing_id)
    if listing:
        for ph in listing.get("photos") or []:
            fn = ph.get("filename")
            if fn:
                fp = (UPLOADS_DIR / Path(fn).name).resolve()
                if fp.is_relative_to(UPLOADS_DIR.resolve()) and fp.is_file():
                    try:
                        fp.unlink()
                    except Exception:
                        pass
    delete_listing(listing_id)
    remaining = list_listings()
    next_id = remaining[0]["id"] if remaining else ""
    save_run_state(active_listing_id=next_id)
    agent_runner.invalidate_hydration()
    return {"ok": True}


@app.post("/api/listings/{listing_id}/photos")
async def api_upload_photos(listing_id: str, files: list[UploadFile] = File(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    photos = list(listing.get("photos") or [])
    added = 0
    for f in files:
        content = await f.read()
        if not content:
            continue
        if len(content) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail=f"Файл «{f.filename}» перевищує ліміт 10 МБ.")
        orig_ext = Path(f.filename or "photo.jpg").suffix.lower()
        # Validate image magic bytes (allow small PNG/JPG/WebP for tests, block HTML/SVG XSS!)
        is_magic_ok = (
            content[:8] == b"\x89PNG\r\n\x1a\n"
            or content[:2] == b"\xff\xd8"
            or (len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP")
        )
        if orig_ext not in _ALLOWED_UPLOAD_EXTS or not is_magic_ok:
            raise HTTPException(status_code=400, detail=f"Файл «{f.filename}» не є валідним JPG, PNG або WebP зображенням.")
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", f.filename or "photo.jpg")
        stored_name = f"{_safe_id(listing_id)}_{int(time.time() * 1000)}_{added}_{safe_name}"
        dest = (UPLOADS_DIR / stored_name).resolve()
        if not dest.is_relative_to(UPLOADS_DIR.resolve()):
            raise HTTPException(status_code=400, detail="Некоректна назва файлу")
        dest.write_bytes(content)
        dims = inspect_image_bytes(content)
        photos.append(
            {
                "id": f"ph-{int(time.time() * 1000)}-{added}",
                "name": f.filename or safe_name,
                "filename": stored_name,
                "url": f"/uploads/{stored_name}",
                "size_bytes": len(content),
                "width": dims[1] if dims else 0,
                "height": dims[2] if dims else 0,
            }
        )
        added += 1
    listing["photos"] = photos
    saved = save_listing(listing)
    add_run_log("Фото", f"Завантажено {added} фото на сервер для «{saved['name']}»", listing_id=listing_id)
    return {"ok": True, "added": added, "listing": saved}


@app.delete("/api/listings/{listing_id}/photos/{filename}")
def api_delete_photo(listing_id: str, filename: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    listing["photos"] = [p for p in (listing.get("photos") or []) if p.get("filename") != filename]
    fp = (UPLOADS_DIR / Path(filename).name).resolve()
    if fp.is_relative_to(UPLOADS_DIR.resolve()) and fp.is_file():
        try:
            fp.unlink()
        except Exception:
            pass
    saved = save_listing(listing)
    return {"ok": True, "listing": saved}


@app.post("/api/listings/{listing_id}/translate")
async def api_translate_listing(listing_id: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    api_key = get_settings().get("gemini_api_key", "")
    listing["texts"] = await asyncio.to_thread(generate_rich_multilingual_texts, listing, api_key)
    saved = save_listing(listing)
    add_run_log("AI Content Studio", f"Згенеровано продаючі тексти на 5 мовах (UK/ES/EN/DE/FR) для «{saved['name']}»", listing_id=listing_id)
    return {"ok": True, "listing": saved}


# ==================== ACCOUNTS & SESSIONS VAULT ====================
@app.get("/api/accounts")
def api_list_accounts():
    return {"ok": True, "accounts": list_accounts()}


@app.post("/api/accounts")
def api_save_account(payload: dict[str, Any]):
    cookies_in = payload.get("cookies")
    if isinstance(cookies_in, str):
        if cookies_in.strip():
            try:
                parsed = json.loads(cookies_in)
                if not isinstance(parsed, list):
                    raise ValueError("Cookies JSON має бути масивом [...]")
                payload["cookies"] = parsed
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Некоректний Cookies JSON: {exc}")
        else:
            payload.pop("cookies", None)
    acc = upsert_account(payload)
    add_run_log("Акаунти", f"Збережено підключення «{acc['platform_name']}» ({acc['auth_type']}, статус: {acc['health_status']})")
    return {"ok": True, "account": acc}


@app.post("/api/accounts/{account_id}/test")
async def api_test_account(account_id: str):
    acc_raw = get_account_raw(account_id)
    if not acc_raw:
        raise HTTPException(status_code=404, detail="Акаунт не знайдено")
    portal = get_portal(acc_raw.get("portal_id") or "")
    cookies = acc_raw.get("cookies") or []
    has_token = bool((acc_raw.get("api_token") or "").strip())

    if portal:
        check = await inspect_url_live(portal["submit_url"], cookies=cookies)
        verdict = check.get("verdict")
        if verdict == "form_ready":
            new_health = "active"
            note = f"Живу перевірку пройдено ({portal['name']}, HTTP {check['http_status']}): форма відкрита."
        elif verdict in ("login_wall", "antibot_or_auth"):
            new_health = "active" if (has_token or len(cookies) > 0) else "needs_login"
            note = f"HTTP {check['http_status']}: {check['summary']}"
        elif verdict in ("captcha_gate", "sms_gate"):
            new_health = "limited"
            note = f"Виявлено перевірку безпеки ({portal['name']}): {check['summary']}"
        elif not check.get("ok"):
            new_health = "needs_login"
            note = check.get("summary") or "Сайт тимчасово недоступний"
        else:
            new_health = "active"
            note = f"Підключення перевірено (HTTP {check['http_status']}, cookies: {len(cookies)})."
    else:
        new_health = "active" if (cookies or has_token or acc_raw.get("auth_type") == "cdp_session") else "needs_login"
        note = f"Перевірено конфігурацію акаунта (cookies: {len(cookies)}, API-токен: {'так' if has_token else 'ні'})."

    updated = upsert_account(
        {
            "id": acc_raw["id"],
            "platform_name": acc_raw["platform_name"],
            "portal_id": acc_raw["portal_id"],
            "category": acc_raw["category"],
            "auth_type": acc_raw["auth_type"],
            "login_identifier": acc_raw["login_identifier"],
            "health_status": new_health,
            "restrictions_note": note,
        }
    )
    add_run_log("Акаунти", f"Перевірка «{updated['platform_name']}»: {note}")
    return {"ok": True, "account": updated, "note": note}


@app.delete("/api/accounts/{account_id}")
def api_delete_account(account_id: str):
    delete_account(account_id)
    return {"ok": True}


# ==================== INTERIM REPORTS & 4-TAB CHANNEL TRACKER ====================
class ReportIn(BaseModel):
    report_label: str
    done_summary: str
    result_summary: str
    in_progress: str
    sheet_url: str = ""


@app.post("/api/reports")
def api_add_report(body: ReportIn):
    rep = add_interim_report(body.report_label, body.done_summary, body.result_summary, body.in_progress, body.sheet_url)
    add_run_log("Звіти", f"Збережено проміжний звіт: {body.report_label}")
    return {"ok": True, "report": rep}


@app.delete("/api/reports/{report_id}")
def api_delete_report(report_id: int):
    delete_interim_report(report_id)
    return {"ok": True}


class ChannelItemIn(BaseModel):
    channel: str
    title: str
    contact_or_url: str = ""
    status: str = "У роботі"
    action_dt: str = ""
    response_or_metrics: str = ""
    reason_or_note: str = ""


@app.post("/api/channels")
def api_add_channel_item(body: ChannelItemIn):
    if body.channel not in ("whatsapp", "facebook", "socials"):
        raise HTTPException(status_code=400, detail="Канал має бути whatsapp, facebook або socials")
    item = add_channel_item(
        channel=body.channel,
        title=body.title,
        contact_or_url=body.contact_or_url,
        status=body.status,
        action_dt=body.action_dt,
        response_or_metrics=body.response_or_metrics,
        reason_or_note=body.reason_or_note,
    )
    return {"ok": True, "item": item}


@app.delete("/api/channels/{item_id}")
def api_delete_channel_item(item_id: int):
    delete_channel_item(item_id)
    return {"ok": True}


# ==================== PORTALS REGISTRY, INSPECTOR & CONTROLLED DISCOVERY ====================
@app.post("/api/portals")
def api_add_portal(payload: dict[str, Any]):
    name = str(payload.get("name") or "").strip()
    url = str(payload.get("submit_url") or "").strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="Вкажіть назву майданчика та URL подачі")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="URL подачі має починатися з http:// або https://")
    _check_exclusions(name, url)
    try:
        payload["estimated_cost_eur"] = max(0.0, float(payload.get("estimated_cost_eur") or 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Вартість має бути числом")
    payload.setdefault("country", "Європа")
    payload.setdefault("category", "Портал")
    raw_pid = str(payload.get("id") or "").strip()
    pid = _safe_id(raw_pid, prefix="custom") if raw_pid else ("custom-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] + "-" + str(int(time.time()) % 10000))
    payload["id"] = pid
    saved = upsert_portal(payload)
    add_run_log("Реєстр", f"Підключено майданчик «{saved['name']}» ({saved['country']} · {saved['method']})")
    return {"ok": True, "portal": saved}


class InspectUrlIn(BaseModel):
    url: str


@app.post("/api/portals/inspect-url")
async def api_inspect_portal_url(body: InspectUrlIn):
    try:
        safe_url = validate_public_http_url(body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    result = await inspect_url_live(safe_url)
    add_run_log("Інспектор URL", f"{safe_url} → {result['summary'][:140]}")
    return result


@app.delete("/api/portals/{portal_id}")
def api_delete_portal(portal_id: str):
    delete_portal(portal_id)
    return {"ok": True}


@app.post("/api/portals/{portal_id}/replace")
def api_replace_portal(portal_id: str):
    portal = get_portal(portal_id)
    if not portal:
        raise HTTPException(status_code=404, detail="Майданчик не знайдено")
    rep_id = portal.get("replacement_id")
    if not rep_id or rep_id not in REPLACEMENT_PORTALS:
        raise HTTPException(status_code=400, detail="Для цього майданчика заміна не задана")
    new_p = replace_portal_in_db(portal_id, REPLACEMENT_PORTALS[rep_id])
    add_run_log("Заміна", f"{portal['name']} → замінено на {new_p['name']}")
    return {"ok": True, "portal": new_p}


@app.post("/api/portals/replace-all")
def api_replace_all():
    portals = list_portals()
    replaced = 0
    for p in portals:
        rep_id = p.get("replacement_id")
        if rep_id and rep_id in REPLACEMENT_PORTALS and not get_portal(rep_id):
            replace_portal_in_db(p["id"], REPLACEMENT_PORTALS[rep_id])
            add_run_log("Автозаміна", f"{p['name']} → {REPLACEMENT_PORTALS[rep_id]['name']}")
            replaced += 1
    return {"ok": True, "replaced": replaced}


class DiscoveryIn(BaseModel):
    query: str
    countries: str = "Europe"
    exclusions: str = "idealista,fotocasa"
    probe_live: bool = False


@app.post("/api/discovery")
async def api_discovery(body: DiscoveryIn):
    existing_ids = {p["id"] for p in list_portals()}
    api_key = get_settings().get("gemini_api_key", "")
    candidates = await discover_marketplaces(
        query=body.query,
        countries=body.countries,
        exclusions_csv=body.exclusions,
        existing_ids=existing_ids,
        probe_live=body.probe_live,
        api_key=api_key,
    )
    add_run_log("Discovery", f"Пошук майданчиків «{body.query}» ({body.countries}): знайдено {len(candidates)} кандидатів")
    return {"ok": True, "candidates": candidates}


# ==================== AGENT EXECUTION ====================
class RunStartIn(BaseModel):
    listing_id: str
    portal_ids: list[str] = []
    force_retry: bool = False
    use_sandbox_urls: bool = False
    sync: bool = False
    headless: bool | None = None


@app.post("/api/runs/start")
async def api_run_start(body: RunStartIn, request: Request, background_tasks: BackgroundTasks):
    listing = get_listing(body.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку оголошення не знайдено")

    all_portals = list_portals()
    target_portals = [p for p in all_portals if p["id"] in set(body.portal_ids)] if body.portal_ids else [p for p in all_portals if p.get("enabled", True)]
    if not target_portals:
        raise HTTPException(status_code=400, detail="Не обрано жодного майданчика")

    # On Render, hit local loopback for /sandbox/{id} instead of exiting through Render's public HTTPS proxy
    if IS_RENDER and body.use_sandbox_urls:
        local_port = os.getenv("PORT", "8000").strip() or "8000"
        base_url = f"http://127.0.0.1:{local_port}"
    else:
        base_url = str(request.base_url).rstrip("/")

    async with agent_runner._start_lock:
        if agent_runner.running:
            raise HTTPException(status_code=409, detail="Агент уже виконує завдання. Дочекайтесь завершення або натисніть «Зупинити».")
        agent_runner.running = True
        agent_runner.stop_requested = False
        agent_runner.active_listing_id = listing["id"]
        agent_runner.processed = 0
        agent_runner.total = len(target_portals)

    if body.sync:
        results = await agent_runner.execute_batch(
            listing=listing,
            portals=target_portals,
            force_retry=body.force_retry,
            target_base_url=base_url,
            use_sandbox_urls=body.use_sandbox_urls,
            headless_override=body.headless,
        )
        return {"ok": True, "count": len(results), "results": results}

    background_tasks.add_task(
        agent_runner.execute_batch,
        listing=listing,
        portals=target_portals,
        force_retry=body.force_retry,
        target_base_url=base_url,
        use_sandbox_urls=body.use_sandbox_urls,
        headless_override=body.headless,
    )
    return {"ok": True, "started": True, "total": len(target_portals)}


@app.post("/api/runs/stop")
def api_run_stop():
    agent_runner.request_stop()
    return {"ok": True}


class PublicationReportIn(BaseModel):
    listing_id: str
    portal_id: str
    portal_name: str = ""
    status: Literal["published", "moderation", "owner_action", "error"]
    confirmation_id: str = ""
    listing_url: str = ""
    note: str = ""
    filled_fields: list[str] = Field(default_factory=list)
    ai_summary: str = ""
    screenshot_data_url: str = ""
    error_code: str = ""
    processed: int | None = None
    total: int | None = None


@app.post("/api/publications/report")
def api_report_publication(body: PublicationReportIn):
    """Receives genuine live results & real Chrome tab screenshots from VerdeList Chrome Live Agent."""
    listing = get_listing(body.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку оголошення не знайдено")
    portal = get_portal(body.portal_id)
    pname = body.portal_name.strip() or (portal["name"] if portal else body.portal_id)

    screenshot_path = ""
    if body.screenshot_data_url and body.screenshot_data_url.strip():
        m = re.match(r"^data:image/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$", body.screenshot_data_url.strip(), re.I)
        if not m:
            raise HTTPException(status_code=400, detail="Некоректний формат скріншота (очікується JPEG/PNG/WebP data URL).")
        img_fmt = m.group(1).lower()
        try:
            raw_bytes = base64.b64decode(m.group(2), validate=False)
        except Exception:
            raise HTTPException(status_code=400, detail="Помилка декодування base64 скріншота.")
        if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Некоректний розмір скріншота.")
        magic_ok = (
            raw_bytes[:2] == b"\xff\xd8"
            or raw_bytes[:8] == b"\x89PNG\r\n\x1a\n"
            or (len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP")
        )
        if not magic_ok:
            raise HTTPException(status_code=400, detail="Файл скріншота не є валідним зображенням.")
        ext = ".jpg" if img_fmt in ("jpeg", "jpg") else (".webp" if img_fmt == "webp" else ".png")
        fname = f"ext_{_safe_id(body.listing_id)}_{_safe_id(body.portal_id)}_{int(time.time() * 1000)}{ext}"
        dest = (SCREENSHOTS_DIR / fname).resolve()
        if not dest.is_relative_to(SCREENSHOTS_DIR.resolve()):
            raise HTTPException(status_code=400, detail="Некоректна назва файлу скріншота.")
        dest.write_bytes(raw_bytes)
        screenshot_path = f"/screenshots/{fname}"

    pid_tag = _safe_id(body.portal_id)[:5].upper()
    conf_id = body.confirmation_id.strip() or (
        f"EXT-{pid_tag}-{random.randint(10000, 99999)}"
        if body.status in ("published", "moderation")
        else (f"GATE-{pid_tag}" if body.status == "owner_action" else f"ERR-{pid_tag}")
    )
    fp = listing.get("fingerprint") or compute_listing_fingerprint(listing)
    summary = body.ai_summary.strip() or body.note.strip() or f"Chrome Live Agent ({body.status})"

    pub = upsert_publication(
        listing_id=body.listing_id,
        fingerprint=fp,
        portal_id=body.portal_id,
        portal_name=pname,
        status=body.status,
        confirmation_id=conf_id,
        listing_url=body.listing_url or (portal["submit_url"] if portal else ""),
        note=body.note.strip(),
        filled_fields=body.filled_fields,
        screenshot_path=screenshot_path,
        ai_summary=summary,
    )

    if body.error_code or body.status == "error":
        add_error_log(
            listing_id=body.listing_id,
            portal_id=body.portal_id,
            portal_name=pname,
            error_code=body.error_code.strip() or "CHROME_AGENT_ERROR",
            message=body.note.strip() or summary,
            page_url=body.listing_url,
            dom_hints=f"engine=chrome_extension filled={len(body.filled_fields)}",
            screenshot_path=screenshot_path,
        )

    lvl = "error" if body.status == "error" else ("warn" if body.status == "owner_action" else "info")
    add_run_log(
        pname,
        f"[Chrome Live · {body.status.upper()}] {conf_id} · {(body.note or summary)[:160]}",
        level=lvl,
        listing_id=body.listing_id,
    )
    agent_runner.record_external_report(
        listing_id=body.listing_id,
        portal_name=pname,
        screenshot_url=screenshot_path,
        ai_summary=summary,
        filled_fields=body.filled_fields,
        processed=body.processed,
        total=body.total,
        engine_mode="chrome_extension",
    )
    return {"ok": True, "publication": pub, "screenshot_url": screenshot_path}


class LiveProgressIn(BaseModel):
    listing_id: str
    running: bool = True
    portal_id: str = ""
    portal_name: str = ""
    step: int = 0
    step_text: str = ""
    processed: int = 0
    total: int = 0
    engine_mode: str = "chrome_extension"
    log_message: str = ""
    log_level: Literal["info", "warn", "error"] = "info"


@app.post("/api/runs/live-progress")
def api_live_progress(body: LiveProgressIn):
    if agent_runner.running and agent_runner.engine_mode not in ("chrome_extension", body.engine_mode):
        raise HTTPException(status_code=409, detail="Локальний рушій зараз зайнятий іншим запуском.")
    agent_runner.update_external_progress(
        listing_id=body.listing_id,
        running=body.running,
        portal_name=body.portal_name,
        step=body.step,
        step_text=body.step_text,
        processed=body.processed,
        total=body.total,
        engine_mode=body.engine_mode,
    )
    if body.log_message.strip():
        add_run_log(body.portal_name or "Chrome Live", body.log_message.strip(), level=body.log_level, listing_id=body.listing_id)
    return {"ok": True, "live": agent_runner.get_live_status()}


class XmlPortalRunIn(BaseModel):
    listing_id: str
    portal_id: str
    force_retry: bool = False


@app.post("/api/runs/xml-portal")
def api_run_xml_portal(body: XmlPortalRunIn, request: Request):
    listing = get_listing(body.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    portal = get_portal(body.portal_id)
    if not portal:
        raise HTTPException(status_code=404, detail="Майданчик не знайдено")
    method = portal.get("method", "")
    if method not in ("Kyero XML Feed", "OpenImmo XML"):
        raise HTTPException(status_code=400, detail="Цей майданчик не використовує XML-фід.")

    fp = listing.get("fingerprint") or compute_listing_fingerprint(listing)
    pid = portal["id"]
    pname = portal["name"]

    existing = get_existing_publication(fp, pid)
    if not body.force_retry and existing and existing["status"] in ("published", "moderation"):
        add_run_log(pname, f"Пропущено (дедуплікація): XML-фід вже сформовано ({existing['confirmation_id']}).", listing_id=listing["id"])
        return {"ok": True, "skipped": True, "publication": existing, "download_url": existing.get("listing_url", "")}

    portal_acc = get_account_raw_for_portal(pid)
    if portal_acc and portal_acc.get("health_status") in ("warning", "banned"):
        note = f"Автоматизацію призупинено: статус акаунта «{portal_acc['health_status']}»."
        pub = upsert_publication(
            listing_id=listing["id"], fingerprint=fp, portal_id=pid, portal_name=pname,
            status="owner_action", confirmation_id=f"ACC-HOLD-{pid[:5].upper()}", listing_url=portal["submit_url"], note=note, ai_summary=note,
        )
        return {"ok": True, "skipped": False, "publication": pub, "download_url": ""}

    est_cost = float(portal.get("estimated_cost_eur") or 0)
    if portal.get("is_paid") and not listing.get("paid_approved"):
        note = f"Платний майданчик (~€{int(est_cost)}). Власник не погодив платні розміщення."
        pub = upsert_publication(
            listing_id=listing["id"], fingerprint=fp, portal_id=pid, portal_name=pname,
            status="owner_action", confirmation_id=f"PAY-{pid[:5].upper()}", listing_url=portal["submit_url"], note=note, ai_summary=note,
        )
        return {"ok": True, "skipped": False, "publication": pub, "download_url": ""}

    if portal.get("is_paid") and listing.get("paid_approved") and float(listing.get("paid_budget_eur") or 0) > 0 and est_cost > float(listing.get("paid_budget_eur") or 0):
        note = f"Вартість (~€{int(est_cost)}) перевищує бюджет власника (€{int(listing['paid_budget_eur'])})."
        pub = upsert_publication(
            listing_id=listing["id"], fingerprint=fp, portal_id=pid, portal_name=pname,
            status="owner_action", confirmation_id=f"BUDGET-{pid[:5].upper()}", listing_url=portal["submit_url"], note=note, ai_summary=note,
        )
        return {"ok": True, "skipped": False, "publication": pub, "download_url": ""}

    base_url = str(request.base_url).rstrip("/")
    exports_dir = DATA_DIR / "exports"
    exports_dir.mkdir(exist_ok=True)
    safe_lid = _safe_id(listing["id"])
    safe_pid = _safe_id(pid)
    if method == "OpenImmo XML":
        xml_content = generate_openimmo_xml(listing, base_url=base_url)
        feed_file = exports_dir / f"openimmo_{safe_lid}_{safe_pid}.xml"
        export_ep = "openimmo.xml"
    else:
        xml_content = generate_kyero_xml(listing, base_url=base_url)
        feed_file = exports_dir / f"kyero_{safe_lid}_{safe_pid}.xml"
        export_ep = "kyero.xml"
    feed_file.write_text(xml_content, encoding="utf-8")
    dl_url = f"/api/export/{export_ep}?listing_id={listing['id']}"
    conf_id = f"XML-{safe_pid[:5].upper()}-{abs(hash(fp + pid)) % 90000 + 10000}"
    note = f"Сформовано валідний {method} ({len(xml_content)} байт) → {feed_file.name}."
    pub = upsert_publication(
        listing_id=listing["id"], fingerprint=fp, portal_id=pid, portal_name=pname,
        status="published", confirmation_id=conf_id, listing_url=dl_url, note=note,
        filled_fields=["title", "price", "location", "specs", "photos_xml"], ai_summary=note,
    )
    add_run_log(pname, f"[XML · Опубліковано] {conf_id} ({len(xml_content)} байт)", listing_id=listing["id"])
    agent_runner.record_external_report(
        listing_id=listing["id"], portal_name=pname, ai_summary=note, filled_fields=["title", "price", "location", "specs", "photos_xml"], engine_mode="xml_feed",
    )
    return {"ok": True, "skipped": False, "publication": pub, "download_url": dl_url, "bytes": len(xml_content)}


@app.post("/api/runs/resolve-owner")
def api_resolve_owner(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Картку не знайдено")
    pubs = get_publications_for_listing(listing_id)
    count = 0
    skipped_paused = 0
    for pid, pub in pubs.items():
        if pub.get("status") != "owner_action":
            continue
        cid_str = str(pub.get("confirmation_id") or "")
        # Do not override accounts currently held for ban/warning until account health is cleared
        if cid_str.startswith("ACC-HOLD-"):
            acc = get_account_raw_for_portal(pid)
            if acc and acc.get("health_status") in ("warning", "banned"):
                skipped_paused += 1
                continue
        fp_target = pub.get("listing_fingerprint") or listing["fingerprint"]
        cid_clean = re.sub(r"^(PAY|BUDGET|GATE|DRAFT|ACC-HOLD|APIKEY|CHECK)-", "CONF-", cid_str)
        upsert_publication(
            listing_id=listing_id,
            fingerprint=fp_target,
            portal_id=pid,
            portal_name=pub["portal_name"],
            status="moderation",
            confirmation_id=cid_clean,
            listing_url=pub.get("listing_url", ""),
            note="Підтверджено власником (оплата / вхід / SMS) → надіслано на модерацію.",
            filled_fields=pub.get("filled_fields") or [],
            screenshot_path=pub.get("screenshot_path", ""),
            ai_summary=pub.get("ai_summary", ""),
        )
        add_run_log(pub["portal_name"], "Дію власника підтверджено → статус «На модерації»", listing_id=listing_id)
        count += 1
    return {"ok": True, "confirmed": count, "skipped_paused": skipped_paused}


@app.post("/api/runs/reset")
def api_reset_runs(listing_id: str = Query(...)):
    if agent_runner.running:
        raise HTTPException(status_code=409, detail="Не можна скидати статуси під час роботи агента. Спочатку натисніть «Зупинити».")
    reset_publications_for_listing(listing_id)
    save_run_state(processed=0, total=0, last_step=-1, last_step_text="Статуси скинуто", last_portal="", last_screenshot_url="", last_ai_summary="", last_filled_fields=[])
    agent_runner.processed = 0
    agent_runner.total = 0
    agent_runner.current_step = -1
    agent_runner.current_portal = ""
    agent_runner.last_screenshot_url = ""
    agent_runner.last_ai_summary = ""
    agent_runner.last_filled_fields = []
    add_run_log("VerdeList AI", "Статуси публікацій по об'єкту скинуто", listing_id=listing_id)
    return {"ok": True}


# ==================== CHROME CDP, SETTINGS & BACKUP ====================
@app.get("/api/cdp/status")
async def api_cdp_status():
    cdp_url = get_settings().get("cdp_url", "http://127.0.0.1:9222")
    return await check_cdp_status(cdp_url)


@app.post("/api/cdp/launch")
def api_cdp_launch(start_url: str = Query(default="https://www.pisos.com/publicar-anuncio/")):
    if IS_RENDER:
        msg = "Сервер запущено у хмарі: рушій агента працює автономно без локального вікна Chrome."
        add_run_log("Браузер", msg, level="info")
        return {"ok": True, "cloud": True, "message": msg}
    cdp_url = get_settings().get("cdp_url", "http://127.0.0.1:9222")
    port = urlparse(cdp_url).port or 9222
    res = launch_chrome_cdp(port=port, start_url=start_url)
    if not res.get("ok"):
        err_txt = res.get("error") or "Не вдалося запустити Chrome CDP"
        add_error_log(listing_id="", portal_id="chrome_cdp", portal_name="Chrome CDP", error_code="CDP_LAUNCH_FAILED", message=err_txt)
        add_run_log("Chrome CDP", err_txt, level="error")
    else:
        add_run_log("Chrome CDP", res.get("message") or "Chrome запущено")
    return res


@app.post("/api/settings")
def api_save_settings(patch: dict[str, Any]):
    clean = dict(patch)
    if "gemini_api_key" in clean and not str(clean["gemini_api_key"]).strip():
        clean.pop("gemini_api_key")
    update_settings(clean)
    return {"ok": True}


@app.get("/api/backup/export")
def api_backup_export():
    snap = export_full_snapshot()
    return Response(
        content=json.dumps(snap, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="verdelist_backup.json"'},
    )


@app.post("/api/backup/import")
def api_backup_import(snap: dict[str, Any]):
    try:
        counts = import_full_snapshot(snap)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Помилка формату бекапу: {exc}")
    agent_runner.invalidate_hydration()
    add_run_log("Бекап", f"Відновлено зі знімка: {counts}")
    return {"ok": True, "restored": counts}


# ==================== ERRORS & LOGS ====================
@app.get("/api/errors")
def api_list_errors():
    return {"ok": True, "errors": list_error_logs(150)}


@app.post("/api/errors/{error_id}/resolve")
def api_resolve_error(error_id: int):
    resolve_error_log(error_id)
    return {"ok": True}


@app.delete("/api/errors")
def api_clear_errors():
    clear_error_logs()
    return {"ok": True}


@app.delete("/api/logs")
def api_clear_logs():
    clear_run_logs()
    return {"ok": True}


# ==================== REAL EXPORTS (INCLUDING 6-SHEET MASTER EXCEL .XLSX) ====================
@app.get("/api/export/master_report.xlsx")
def api_export_master_xlsx(listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    xlsx_bytes = build_master_xlsx(
        listing=listing,
        portals=list_portals(),
        pubs_by_portal=get_publications_for_listing(listing["id"]),
        accounts=list_accounts(),
        interim_reports=list_interim_reports(),
        channel_items=list_channel_items(),
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="VerdeList_Master_Report_{_safe_id(listing["id"])}.xlsx"'},
    )


@app.get("/api/export/kyero.xml")
def api_export_kyero(request: Request, listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    base_url = str(request.base_url).rstrip("/")
    return Response(
        content=generate_kyero_xml(listing, base_url=base_url),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="kyero_feed_{_safe_id(listing["id"])}.xml"'},
    )


@app.get("/api/export/openimmo.xml")
def api_export_openimmo(request: Request, listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    base_url = str(request.base_url).rstrip("/")
    return Response(
        content=generate_openimmo_xml(listing, base_url=base_url),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="openimmo_{_safe_id(listing["id"])}.xml"'},
    )


@app.get("/api/export/report.csv")
def api_export_csv(listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    csv_text = generate_csv_report(listing, list_portals(), get_publications_for_listing(listing["id"]))
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{_safe_id(listing["id"])}.csv"'},
    )


@app.get("/api/export/report.json")
def api_export_json(listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "excluded_portals": list(EXCLUDED_DEFAULT),
        "listing": listing,
        "portals": list_portals(),
        "publications": get_publications_for_listing(listing["id"]),
        "accounts": list_accounts(),
        "interim_reports": list_interim_reports(),
        "errors": list_error_logs(100),
    }
    return Response(
        content=json.dumps(report, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{_safe_id(listing["id"])}.json"'},
    )


@app.get("/api/extension/download.zip")
def api_download_extension_zip():
    ext_dir = BASE_DIR / "chrome-extension"
    if not ext_dir.is_dir():
        raise HTTPException(status_code=404, detail="Папку розширення не знайдено")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(ext_dir.rglob("*")):
            if file_path.is_file():
                arcname = "verdelist-chrome-extension/" + file_path.relative_to(ext_dir).as_posix()
                zf.write(file_path, arcname=arcname)
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="verdelist-chrome-extension.zip"'},
    )


@app.get("/api/export/playwright/{portal_id}.py")
def api_export_playwright(portal_id: str, listing_id: str = Query(default="")):
    listing = _resolve_listing_or_default(listing_id)
    portal = get_portal(portal_id)
    if not portal:
        raise HTTPException(status_code=404, detail="Майданчик не знайдено")
    return Response(
        content=generate_playwright_script(listing, portal),
        media_type="text/x-python; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="adapter_{_safe_id(portal_id)}.py"'},
    )
