"""
VerdeList AI — Full-Stack FastAPI Server (Render.com + Local Chrome CDP + Playwright).
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .agent.ai_brain import generate_multilingual_texts
from .agent.browser_engine import agent_runner
from .agent.cdp_manager import check_cdp_status, launch_chrome_cdp
from .agent.discovery import discover_marketplaces
from .agent.exporters import (
    generate_csv_report,
    generate_kyero_xml,
    generate_openimmo_xml,
    generate_playwright_script,
)
from .config import BASE_DIR, EXCLUDED_DEFAULT, SCREENSHOTS_DIR, UPLOADS_DIR
from .database import (
    add_run_log,
    clear_error_logs,
    clear_run_logs,
    delete_listing,
    delete_portal,
    get_listing,
    get_portal,
    get_publications_for_listing,
    get_settings,
    init_db,
    list_error_logs,
    list_listings,
    list_portals,
    list_run_logs,
    replace_portal_in_db,
    reset_publications_for_listing,
    resolve_error_log,
    save_listing,
    update_settings,
    upsert_portal,
    upsert_publication,
)
from .portals_seed import REPLACEMENT_PORTALS
from .sandbox_portals import render_sandbox_portal_html

init_db()

app = FastAPI(title="VerdeList AI — Universal Listing Agent", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.mount("/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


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


# ==================== STATIC FRONTEND ====================
@app.get("/")
def serve_index():
    return FileResponse(BASE_DIR / "index.html", media_type="text/html")


@app.get("/styles.css")
def serve_css():
    return FileResponse(BASE_DIR / "styles.css", media_type="text/css")


@app.get("/app.js")
def serve_js():
    return FileResponse(BASE_DIR / "app.js", media_type="application/javascript")


@app.get("/health")
def health():
    return {"ok": True, "service": "verdelist-ai", "version": "2.0.0"}


# ==================== LIVE SANDBOX PORTALS (FOR REAL PLAYWRIGHT) ====================
@app.get("/sandbox/{portal_id}", response_class=HTMLResponse)
def sandbox_portal(portal_id: str):
    portal = get_portal(portal_id) or REPLACEMENT_PORTALS.get(portal_id)
    if not portal:
        portal = {
            "id": portal_id,
            "name": f"Sandbox Portal ({portal_id})",
            "lang": "en",
            "niche": "universal",
            "category": "Маркетплейс",
        }
    return HTMLResponse(render_sandbox_portal_html(portal))


# ==================== FULL STATE ====================
@app.get("/api/state")
async def api_state(listing_id: str = Query(default="")):
    listings = list_listings()
    active_id = listing_id if any(x["id"] == listing_id for x in listings) else (listings[0]["id"] if listings else "")
    portals = list_portals()
    pubs = get_publications_for_listing(active_id) if active_id else {}
    settings = get_settings()
    cdp = await check_cdp_status(settings.get("cdp_url", "http://127.0.0.1:9222"))

    # Mask API key when sending to UI
    safe_settings = dict(settings)
    has_key = bool(safe_settings.get("gemini_api_key", "").strip())
    safe_settings["gemini_api_key_set"] = "1" if has_key else "0"
    safe_settings["gemini_api_key"] = ""

    return {
        "ok": True,
        "active_listing_id": active_id,
        "listings": listings,
        "portals": portals,
        "publications": pubs,
        "errors": list_error_logs(100),
        "logs": list_run_logs(120),
        "live": agent_runner.get_live_status(),
        "cdp": cdp,
        "settings": safe_settings,
    }


# ==================== LISTINGS & REAL PHOTO UPLOADS ====================
@app.post("/api/listings")
def api_save_listing(payload: dict[str, Any]):
    if not payload.get("id"):
        payload["id"] = f"item-{int(time.time())}"
    saved = save_listing(payload)
    add_run_log("Карточка", f"Сохранена карточка «{saved['name']}» ({saved['price']} {saved['currency']})", listing_id=saved["id"])
    return {"ok": True, "listing": saved}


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
        stored_name = f"{listing_id}_{int(time.time() * 1000)}_{added}_{safe_name}"
        dest = UPLOADS_DIR / stored_name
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
    listing["texts"] = generate_multilingual_texts(listing, api_key=api_key)
    saved = save_listing(listing)
    add_run_log("AI Текст", f"Сгенерированы тексты на 5 языках (ES/EN/DE/FR/RU) для «{saved['name']}»", listing_id=listing_id)
    return {"ok": True, "listing": saved}


# ==================== PORTALS REGISTRY & CONTROLLED DISCOVERY ====================
@app.post("/api/portals")
def api_add_portal(payload: dict[str, Any]):
    name = str(payload.get("name") or "").strip()
    url = str(payload.get("submit_url") or "").strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="Укажите название площадки и URL подачи")
    _check_exclusions(name, url)
    pid = str(payload.get("id") or "").strip() or ("custom-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] + "-" + str(int(time.time()) % 10000))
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


# ==================== AGENT EXECUTION (REAL PLAYWRIGHT) ====================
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
    if body.portal_ids:
        id_set = set(body.portal_ids)
        target_portals = [p for p in all_portals if p["id"] in id_set]
    else:
        target_portals = [p for p in all_portals if p.get("enabled", True)]

    if not target_portals:
        raise HTTPException(status_code=400, detail="Не выбрано ни одной площадки")

    base_url = str(request.base_url).rstrip("/")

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


@app.post("/api/runs/resolve-owner")
def api_resolve_owner(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    pubs = get_publications_for_listing(listing_id)
    count = 0
    for pid, pub in pubs.items():
        if pub.get("status") == "owner_action":
            upsert_publication(
                listing_id=listing_id,
                fingerprint=listing["fingerprint"],
                portal_id=pid,
                portal_name=pub["portal_name"],
                status="moderation",
                confirmation_id=str(pub.get("confirmation_id") or "").replace("PAY-", "CONF-").replace("GATE-", "CONF-").replace("DRAFT-", "CONF-"),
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
    reset_publications_for_listing(listing_id)
    add_run_log("VerdeList AI", "Статусы публикаций по объекту сброшены", listing_id=listing_id)
    return {"ok": True}


# ==================== CHROME CDP & SETTINGS ====================
@app.get("/api/cdp/status")
async def api_cdp_status():
    cdp_url = get_settings().get("cdp_url", "http://127.0.0.1:9222")
    return await check_cdp_status(cdp_url)


@app.post("/api/cdp/launch")
def api_cdp_launch(start_url: str = Query(default="https://www.pisos.com/publicar-anuncio/")):
    res = launch_chrome_cdp(port=9222, start_url=start_url)
    add_run_log("Chrome CDP", res.get("message") or res.get("error") or "Запуск Chrome")
    return res


@app.post("/api/settings")
def api_save_settings(patch: dict[str, Any]):
    clean = dict(patch)
    # Don't wipe stored Gemini key if UI sends empty placeholder
    if "gemini_api_key" in clean and not str(clean["gemini_api_key"]).strip():
        clean.pop("gemini_api_key")
    update_settings(clean)
    return {"ok": True}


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


# ==================== REAL EXPORTS ====================
@app.get("/api/export/kyero.xml")
def api_export_kyero(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    return Response(
        content=generate_kyero_xml(listing),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="kyero_feed_{listing_id}.xml"'},
    )


@app.get("/api/export/openimmo.xml")
def api_export_openimmo(listing_id: str = Query(...)):
    listing = get_listing(listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Карточка не найдена")
    return Response(
        content=generate_openimmo_xml(listing),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="openimmo_{listing_id}.xml"'},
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
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{listing_id}.csv"'},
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
        "errors": list_error_logs(100),
    }
    return Response(
        content=json.dumps(report, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="verdelist_report_{listing_id}.json"'},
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
        headers={"Content-Disposition": f'attachment; filename="adapter_{portal_id}.py"'},
    )
