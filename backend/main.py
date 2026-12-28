"""
VerdeList AI — Full-Stack FastAPI Server v3.0 (Render.com + Local Chrome CDP + Playwright + Accounts Vault + 6-Tab Excel + Presentation).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .agent.browser_engine import agent_runner
from .agent.cdp_manager import check_cdp_status, launch_chrome_cdp
from .agent.content_studio import (
    create_random_spanish_apartment,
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
from .agent.xlsx_exporter import build_master_xlsx
from .config import BASE_DIR, EXCLUDED_DEFAULT, IS_RENDER, SCREENSHOTS_DIR, UPLOADS_DIR
from .database import (
    add_channel_item,
    add_error_log,
    add_interim_report,
    add_run_log,
    clear_error_logs,
    clear_run_logs,
    delete_account,
    delete_channel_item,
    delete_interim_report,
    delete_listing,
    delete_portal,
    export_full_snapshot,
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
from .sandbox_portals import render_sandbox_portal_html

init_db()

app = FastAPI(title="VerdeList AI — Universal Listing Agent v3.0", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.mount("/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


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
                detail=f"Площадка «{b}» заблокирована списком исключений (Idealista и Fotocasa запрещены по ТЗ).",
            )


# ==================== STATIC FRONTEND & PRESENTATION ====================
@app.get("/")
def serve_index():
    return FileResponse(BASE_DIR / "index.html", media_type="text/html")


@app.get("/presentation")
def serve_presentation():
    return FileResponse(BASE_DIR / "presentation.html", media_type="text/html")


@app.get("/styles.css")
def serve_css():
    return FileResponse(BASE_DIR / "styles.css", media_type="text/css")


@app.get("/app.js")
def serve_js():
    return FileResponse(BASE_DIR / "app.js", media_type="application/javascript")


@app.get("/health")
def health():
    return {"ok": True, "service": "verdelist-ai", "version": "3.0.0"}


# ==================== LIVE SANDBOX PORTALS ====================
@app.get("/sandbox/{portal_id}", response_class=HTMLResponse)
def sandbox_portal(portal_id: str):
    portal = get_portal(portal_id) or REPLACEMENT_PORTALS.get(portal_id)
    if not portal:
        portal = {"id": portal_id, "name": f"Sandbox Portal ({portal_id})", "lang": "en", "niche": "universal", "category": "Маркетплейс"}
    return HTMLResponse(render_sandbox_portal_html(portal))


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


# ==================== LISTINGS, RANDOM SPAIN DEMO & CONTENT STUDIO ====================
@app.post("/api/listings")
def api_save_listing(payload: dict[str, Any]):
    payload["id"] = _safe_id(str(payload.get("id") or ""), prefix="item")
    saved = save_listing(payload)
    save_run_state(active_listing_id=saved["id"])
    add_run_log("Карточка", f"Сохранена карточка «{saved['name']}» ({saved['price']} {saved['currency']})", listing_id=saved["id"])
    return {"ok": True, "listing": saved}


@app.post("/api/listings/random-spain")
def api_random_spain_listing():
    item = create_random_spanish_apartment()
    saved = save_listing(item)
    save_run_state(active_listing_id=saved["id"])
    add_run_log("Content Studio", f"Сгенерирована демо-квартира в Испании «{saved['name']}» с 3 фото и 5 языками", listing_id=saved["id"])
    return {"ok": True, "listing": saved}


@app.get("/api/listings/{listing_id}/marketing-kit")
def api_marketing_kit(listing_id: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    return {"ok": True, "kit": generate_marketing_kit(listing)}


@app.delete("/api/listings/{listing_id}")
def api_delete_listing(listing_id: str):
    if len(list_listings()) <= 1:
        raise HTTPException(status_code=400, detail="Нельзя удалить последнюю карточку.")
    delete_listing(listing_id)
    return {"ok": True}


@app.post("/api/listings/{listing_id}/photos")
async def api_upload_photos(listing_id: str, files: list[UploadFile] = File(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    photos = list(listing.get("photos") or [])
    added = 0
    for f in files:
        content = await f.read()
        if not content:
            continue
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", f.filename or "photo.jpg")
        stored_name = f"{_safe_id(listing_id)}_{int(time.time() * 1000)}_{added}_{safe_name}"
        dest = (UPLOADS_DIR / stored_name).resolve()
        if not dest.is_relative_to(UPLOADS_DIR.resolve()):
            raise HTTPException(status_code=400, detail="Некорректное имя файла")
        dest.write_bytes(content)
        photos.append(
            {
                "id": f"ph-{int(time.time() * 1000)}-{added}",
                "name": f.filename or safe_name,
                "filename": stored_name,
                "url": f"/uploads/{stored_name}",
                "size_bytes": len(content),
            }
        )
        added += 1
    listing["photos"] = photos
    saved = save_listing(listing)
    add_run_log("Фото", f"Загружено {added} фото на диск для «{saved['name']}»", listing_id=listing_id)
    return {"ok": True, "added": added, "listing": saved}


@app.delete("/api/listings/{listing_id}/photos/{filename}")
def api_delete_photo(listing_id: str, filename: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    listing["photos"] = [p for p in (listing.get("photos") or []) if p.get("filename") != filename]
    fp = UPLOADS_DIR / Path(filename).name
    if fp.is_file():
        try:
            fp.unlink()
        except Exception:
            pass
    saved = save_listing(listing)
    return {"ok": True, "listing": saved}


@app.post("/api/listings/{listing_id}/translate")
def api_translate_listing(listing_id: str):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    api_key = get_settings().get("gemini_api_key", "")
    listing["texts"] = generate_rich_multilingual_texts(listing, api_key=api_key)
    saved = save_listing(listing)
    add_run_log("AI Content Studio", f"Созданы продающие тексты на 5 языках (ES/EN/DE/FR/RU) для «{saved['name']}»", listing_id=listing_id)
    return {"ok": True, "listing": saved}


# ==================== ACCOUNTS & SESSIONS VAULT ====================
@app.get("/api/accounts")
def api_list_accounts():
    return {"ok": True, "accounts": list_accounts()}


@app.post("/api/accounts")
def api_save_account(payload: dict[str, Any]):
    cookies_in = payload.get("cookies")
    if isinstance(cookies_in, str) and cookies_in.strip():
        try:
            parsed = json.loads(cookies_in)
            if not isinstance(parsed, list):
                raise ValueError("Cookies JSON должен быть массивом [...]")
            payload["cookies"] = parsed
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Некорректный Cookies JSON: {exc}")
    acc = upsert_account(payload)
    add_run_log("Аккаунты", f"Сохранено подключение «{acc['platform_name']}» ({acc['auth_type']}, статус: {acc['health_status']})")
    return {"ok": True, "account": acc}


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
    add_run_log("Отчёты", f"Сохранён промежуточный отчёт: {body.report_label}")
    return {"ok": True, "report": rep}


@app.delete("/api/reports/{report_id}")
def api_delete_report(report_id: int):
    delete_interim_report(report_id)
    return {"ok": True}


class ChannelItemIn(BaseModel):
    channel: str
    title: str
    contact_or_url: str = ""
    status: str = "В работе"
    action_dt: str = ""
    response_or_metrics: str = ""
    reason_or_note: str = ""


@app.post("/api/channels")
def api_add_channel_item(body: ChannelItemIn):
    if body.channel not in ("whatsapp", "facebook", "socials"):
        raise HTTPException(status_code=400, detail="Канал должен быть whatsapp, facebook или socials")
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


# ==================== PORTALS REGISTRY & CONTROLLED DISCOVERY ====================
@app.post("/api/portals")
def api_add_portal(payload: dict[str, Any]):
    name = str(payload.get("name") or "").strip()
    url = str(payload.get("submit_url") or "").strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="Укажите название площадки и URL подачи")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="URL подачи должен начинаться с http:// или https://")
    _check_exclusions(name, url)
    raw_pid = str(payload.get("id") or "").strip()
    pid = _safe_id(raw_pid, prefix="custom") if raw_pid else ("custom-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] + "-" + str(int(time.time()) % 10000))
    payload["id"] = pid
    saved = upsert_portal(payload)
    add_run_log("Реестр", f"Подключена площадка «{saved['name']}» ({saved['country']} · {saved['method']})")
    return {"ok": True, "portal": saved}


@app.delete("/api/portals/{portal_id}")
def api_delete_portal(portal_id: str):
    delete_portal(portal_id)
    return {"ok": True}


@app.post("/api/portals/{portal_id}/replace")
def api_replace_portal(portal_id: str):
    portal = get_portal(portal_id)
    if not portal:
        raise HTTPException(status_code=404, detail="Площадка не найдена")
    rep_id = portal.get("replacement_id")
    if not rep_id or rep_id not in REPLACEMENT_PORTALS:
        raise HTTPException(status_code=400, detail="Для этой площадки замена не задана")
    new_p = replace_portal_in_db(portal_id, REPLACEMENT_PORTALS[rep_id])
    add_run_log("Замена", f"{portal['name']} → заменена на {new_p['name']}")
    return {"ok": True, "portal": new_p}


@app.post("/api/portals/replace-all")
def api_replace_all():
    portals = list_portals()
    replaced = 0
    for p in portals:
        rep_id = p.get("replacement_id")
        if rep_id and rep_id in REPLACEMENT_PORTALS and not get_portal(rep_id):
            replace_portal_in_db(p["id"], REPLACEMENT_PORTALS[rep_id])
            add_run_log("Автозамена", f"{p['name']} → {REPLACEMENT_PORTALS[rep_id]['name']}")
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
    add_run_log("Discovery", f"Поиск площадок «{body.query}» ({body.countries}): найдено {len(candidates)} кандидатов")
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
    if agent_runner.running:
        raise HTTPException(status_code=409, detail="Агент уже выполняет задачу. Дождитесь завершения или нажмите «Остановить».")

    listing = get_listing(body.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка объявления не найдена")

    all_portals = list_portals()
    target_portals = [p for p in all_portals if p["id"] in set(body.portal_ids)] if body.portal_ids else [p for p in all_portals if p.get("enabled", True)]
    if not target_portals:
        raise HTTPException(status_code=400, detail="Не выбрано ни одной площадки")

    base_url = str(request.base_url).rstrip("/")

    if body.sync:
        agent_runner.running = True
        results = await agent_runner.execute_batch(
            listing=listing,
            portals=target_portals,
            force_retry=body.force_retry,
            target_base_url=base_url,
            use_sandbox_urls=body.use_sandbox_urls,
            headless_override=body.headless,
        )
        return {"ok": True, "count": len(results), "results": results}

    # Set running synchronously before queuing to prevent double-click race conditions
    agent_runner.running = True
    agent_runner.stop_requested = False
    agent_runner.active_listing_id = listing["id"]
    agent_runner.processed = 0
    agent_runner.total = len(target_portals)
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


@app.post("/api/runs/resolve-owner")
def api_resolve_owner(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    pubs = get_publications_for_listing(listing_id)
    count = 0
    for pid, pub in pubs.items():
        if pub.get("status") == "owner_action":
            fp_target = pub.get("listing_fingerprint") or listing["fingerprint"]
            cid_clean = re.sub(r"^(PAY|BUDGET|GATE|DRAFT|ACC-HOLD)-", "CONF-", str(pub.get("confirmation_id") or ""))
            upsert_publication(
                listing_id=listing_id,
                fingerprint=fp_target,
                portal_id=pid,
                portal_name=pub["portal_name"],
                status="moderation",
                confirmation_id=cid_clean,
                listing_url=pub.get("listing_url", ""),
                note="Подтверждено владельцем (оплата / вход / SMS) → отправлено на модерацию.",
                filled_fields=pub.get("filled_fields") or [],
                screenshot_path=pub.get("screenshot_path", ""),
                ai_summary=pub.get("ai_summary", ""),
            )
            add_run_log(pub["portal_name"], "Действие владельца подтверждено → статус «На модерации»", listing_id=listing_id)
            count += 1
    return {"ok": True, "confirmed": count}


@app.post("/api/runs/reset")
def api_reset_runs(listing_id: str = Query(...)):
    if agent_runner.running:
        raise HTTPException(status_code=409, detail="Нельзя сбрасывать статусы во время выполнения агента. Сначала нажмите «Остановить».")
    reset_publications_for_listing(listing_id)
    save_run_state(processed=0, total=0, last_step=-1, last_step_text="Статусы сброшены", last_portal="", last_screenshot_url="", last_ai_summary="", last_filled_fields=[])
    agent_runner.processed = 0
    agent_runner.total = 0
    agent_runner.current_step = -1
    agent_runner.current_portal = ""
    agent_runner.last_screenshot_url = ""
    agent_runner.last_ai_summary = ""
    agent_runner.last_filled_fields = []
    add_run_log("VerdeList AI", "Статусы публикаций по объекту сброшены", listing_id=listing_id)
    return {"ok": True}


# ==================== CHROME CDP, SETTINGS & BACKUP ====================
@app.get("/api/cdp/status")
async def api_cdp_status():
    cdp_url = get_settings().get("cdp_url", "http://127.0.0.1:9222")
    return await check_cdp_status(cdp_url)


@app.post("/api/cdp/launch")
def api_cdp_launch(start_url: str = Query(default="https://www.pisos.com/publicar-anuncio/")):
    if IS_RENDER:
        msg = "Сервер запущен в облаке (Render): Playwright Chromium работает автономно на сервере без локального окна Chrome."
        add_run_log("Браузер", msg, level="info")
        return {"ok": True, "cloud": True, "message": msg}
    cdp_url = get_settings().get("cdp_url", "http://127.0.0.1:9222")
    port = urlparse(cdp_url).port or 9222
    res = launch_chrome_cdp(port=port, start_url=start_url)
    if not res.get("ok"):
        err_txt = res.get("error") or "Не удалось запустить Chrome CDP"
        add_error_log(listing_id="", portal_id="chrome_cdp", portal_name="Chrome CDP", error_code="CDP_LAUNCH_FAILED", message=err_txt)
        add_run_log("Chrome CDP", err_txt, level="error")
    else:
        add_run_log("Chrome CDP", res.get("message") or "Chrome запущен")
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
        raise HTTPException(status_code=400, detail=f"Ошибка формата бэкапа: {exc}")
    add_run_log("Бэкап", f"Восстановлено из снимка: {counts}")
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
    listings = list_listings()
    listing = get_listing(listing_id) if listing_id else (listings[0] if listings else None)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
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
def api_export_kyero(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    return Response(
        content=generate_kyero_xml(listing),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="kyero_feed_{_safe_id(listing_id)}.xml"'},
    )


@app.get("/api/export/openimmo.xml")
def api_export_openimmo(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    return Response(
        content=generate_openimmo_xml(listing),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="openimmo_{_safe_id(listing_id)}.xml"'},
    )


@app.get("/api/export/report.csv")
def api_export_csv(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    csv_text = generate_csv_report(listing, list_portals(), get_publications_for_listing(listing_id))
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{_safe_id(listing_id)}.csv"'},
    )


@app.get("/api/export/report.json")
def api_export_json(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "excluded_portals": list(EXCLUDED_DEFAULT),
        "listing": listing,
        "portals": list_portals(),
        "publications": get_publications_for_listing(listing_id),
        "accounts": list_accounts(),
        "interim_reports": list_interim_reports(),
        "errors": list_error_logs(100),
    }
    return Response(
        content=json.dumps(report, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{_safe_id(listing_id)}.json"'},
    )


@app.get("/api/export/playwright/{portal_id}.py")
def api_export_playwright(portal_id: str, listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    portal = get_portal(portal_id)
    if not listing or not portal:
        raise HTTPException(status_code=404, detail="Объект или площадка не найдены")
    return Response(
        content=generate_playwright_script(listing, portal),
        media_type="text/x-python; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="adapter_{_safe_id(portal_id)}.py"'},
    )
