"""
VerdeList AI v5.0 — 18 Real Live E2E Tests (FastAPI + SQLite + Real Playwright Chromium + HTTP/DOM Fallback + Real Scraped Spanish Photos).
Verifies: 30 portals, Idealista/Fotocasa hard-block, universal product, real uploads + XSS guard,
real Playwright form fill & screenshots, deduplication, CAPTCHA/SMS/validation error center,
paid consent, controlled discovery, Dry-Run, REAL Spanish apartment finder (live HD JPEGs + 0 emojis),
Universal URL Importer + SSRF guard, Accounts Vault + Live Connection Tester, Layer-3 HTTP/DOM Fallback Engine,
6-sheet Master Excel .xlsx, Kyero/OpenImmo real Ukrainian area XML, Backup/Restore, and Presentation.
"""
from __future__ import annotations

import base64
import io
import os
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.agent.photo_fetcher import is_real_non_blank_photo

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_server():
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 20
    ready = False
    while time.time() < deadline:
        try:
            if httpx.get(f"{base_url}/health", timeout=1.5).status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.3)
    if not ready:
        proc.terminate()
        raise RuntimeError("Live FastAPI test server failed to start")

    httpx.post(f"{base_url}/api/settings", json={"typing_speed": "fast", "dry_run": "0"}, timeout=5)
    yield base_url

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def test_01_registry_30_portals_and_strict_exclusions(live_server: str):
    r = httpx.get(f"{live_server}/api/state", timeout=10)
    assert r.status_code == 200
    portals = r.json()["portals"]
    assert len(portals) >= 30
    for p in portals:
        hay = (p["name"] + " " + p["submit_url"]).lower()
        assert "idealista" not in hay
        assert "fotocasa" not in hay

    assert httpx.post(f"{live_server}/api/portals", json={"name": "Idealista", "country": "Spain", "submit_url": "https://idealista.com"}, timeout=5).status_code == 400
    assert httpx.post(f"{live_server}/api/portals", json={"name": "Fotocasa", "country": "Spain", "submit_url": "https://fotocasa.es"}, timeout=5).status_code == 400


def test_02_universal_listing_crud_real_photo_upload_and_rich_translation(live_server: str):
    item_id = "test-prod-sony-01"
    payload = {
        "id": item_id,
        "item_type": "product",
        "name": "Навушники Sony WH-1000XM5 (EU)",
        "price": 279,
        "currency": "EUR",
        "country": "Poland",
        "city": "Warsaw",
        "province": "Mazowieckie",
        "postal_code": "00-001",
        "category_hint": "Electronics > Headphones",
        "condition": "Новий",
        "specs": {"Бренд": "Sony", "Матеріал": "Екошкіра", "Колір": "Чорний"},
        "contact_name": "Denis Test",
        "seller_type": "private",
        "phone": "+48 500 123 456",
        "email": "test@verdelist.example",
        "paid_approved": False,
        "paid_budget_eur": 0,
        "photos": [],
        "texts": {},
    }
    assert httpx.post(f"{live_server}/api/listings", json=payload, timeout=10).status_code == 200

    r_up = httpx.post(
        f"{live_server}/api/listings/{item_id}/photos",
        files=[("files", ("sony_headset.png", TINY_PNG, "image/png"))],
        timeout=10,
    )
    assert r_up.status_code == 200
    photo_url = r_up.json()["listing"]["photos"][0]["url"]
    assert httpx.get(f"{live_server}{photo_url}", timeout=5).status_code == 200

    r_tr = httpx.post(f"{live_server}/api/listings/{item_id}/translate", timeout=15)
    assert r_tr.status_code == 200
    texts = r_tr.json()["listing"]["texts"]
    for lang in ("uk", "es", "en", "de", "fr"):
        assert len(texts[lang]["description"]) > 60

    # Marketing kit for non-real-estate product must NOT talk about Spanish apartments
    kit = httpx.get(f"{live_server}/api/listings/{item_id}/marketing-kit", timeout=10).json()["kit"]
    assert "Sony" in kit["facebook_post"]
    assert "квартира в Іспанії" not in kit["facebook_post"]


def test_03_real_playwright_fills_spanish_apartment_and_persists_live_state(live_server: str):
    httpx.post(
        f"{live_server}/api/listings/item-alicante-01/photos",
        files=[("files", ("alicante_terrace.png", TINY_PNG, "image/png"))],
        timeout=10,
    )
    httpx.post(f"{live_server}/api/runs/reset?listing_id=item-alicante-01", timeout=5)

    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-alicante-01", "portal_ids": ["pisos", "habitaclia"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=60,
    )
    assert r.status_code == 200
    results = {x["portal_id"]: x for x in r.json()["results"]}
    assert results["pisos"]["status"] == "published"
    assert results["habitaclia"]["status"] == "moderation"
    assert len(results["pisos"]["filled_fields"]) >= 8
    # Verify Ukrainian 'Площа (м²)' was ACTUALLY filled into the form!
    assert any(f.startswith("area=") for f in results["pisos"]["filled_fields"])
    assert any("photos(" in f for f in results["pisos"]["filled_fields"])

    shot_url = results["pisos"]["screenshot_path"]
    assert len(httpx.get(f"{live_server}{shot_url}", timeout=5).content) > 5000

    st = httpx.get(f"{live_server}/api/state?listing_id=item-alicante-01", timeout=10).json()
    assert st["live"]["processed"] == 2
    assert st["live"]["last_screenshot_url"].startswith("/screenshots/")


def test_04_real_deduplication_skips_already_submitted(live_server: str):
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-alicante-01", "portal_ids": ["pisos", "habitaclia"], "force_retry": False, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=30,
    )
    assert r.status_code == 200
    for item in r.json()["results"]:
        assert item["attempts"] == 1
    logs = httpx.get(f"{live_server}/api/state?listing_id=item-alicante-01", timeout=10).json()["logs"]
    assert any("дедуплікац" in l["message"].lower() for l in logs)


def test_05_real_playwright_detects_captcha_sms_and_validation_errors(live_server: str):
    httpx.delete(f"{live_server}/api/errors", timeout=5)
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-alicante-01", "portal_ids": ["wallapop", "milanuncios", "rightmove_overseas"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=60,
    )
    assert r.status_code == 200
    results = {x["portal_id"]: x for x in r.json()["results"]}
    assert results["wallapop"]["status"] == "owner_action"
    assert results["milanuncios"]["status"] == "owner_action"
    assert results["rightmove_overseas"]["status"] == "error"

    errs = httpx.get(f"{live_server}/api/errors", timeout=5).json()["errors"]
    assert {"wallapop", "milanuncios", "rightmove_overseas"}.issubset({e["portal_id"] for e in errs})


def test_06_paid_consent_enforcement_and_owner_resolution(live_server: str):
    httpx.post(f"{live_server}/api/runs/reset?listing_id=item-valencia-02", timeout=5)
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-valencia-02", "portal_ids": ["kyero"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=30,
    )
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "owner_action"
    r_conf = httpx.post(f"{live_server}/api/runs/resolve-owner?listing_id=item-valencia-02", timeout=5)
    assert r_conf.json()["confirmed"] >= 1


def test_07_controlled_discovery_and_non_spain_product_playwright(live_server: str):
    r_disc = httpx.post(
        f"{live_server}/api/discovery",
        json={"query": "NFC візитки та електроніка", "countries": "Україна, Польща, Німеччина", "exclusions": "idealista,fotocasa", "probe_live": False},
        timeout=15,
    )
    assert r_disc.status_code == 200
    cands = r_disc.json()["candidates"]
    assert len(cands) >= 5
    pick = next((c for c in cands if c["id"] == "disc-olx-pl"), cands[0])
    added_id = httpx.post(f"{live_server}/api/portals", json=pick, timeout=5).json()["portal"]["id"]

    r_run = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "test-prod-sony-01", "portal_ids": [added_id], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=45,
    )
    assert r_run.status_code == 200
    res = r_run.json()["results"][0]
    assert res["status"] == "published"
    assert any("Sony" in f for f in res["filled_fields"])

    httpx.delete(f"{live_server}/api/portals/{added_id}", timeout=5)
    httpx.delete(f"{live_server}/api/listings/test-prod-sony-01", timeout=5)


def test_08_dry_run_mode_fills_without_submitting(live_server: str):
    httpx.delete(f"{live_server}/api/accounts/acc-test-tucasa", timeout=5)
    httpx.post(f"{live_server}/api/settings", json={"dry_run": "1"}, timeout=5)
    try:
        r = httpx.post(
            f"{live_server}/api/runs/start",
            json={"listing_id": "item-alicante-01", "portal_ids": ["tucasa"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
            timeout=45,
        )
        assert r.status_code == 200
        res = r.json()["results"][0]
        assert res["status"] == "owner_action"
        assert res["confirmation_id"].startswith("DRAFT-")
        assert len(res["filled_fields"]) >= 5
    finally:
        httpx.post(f"{live_server}/api/settings", json={"dry_run": "0"}, timeout=5)


def test_09_real_xml_csv_json_and_playwright_exports(live_server: str):
    r_kyero = httpx.get(f"{live_server}/api/export/kyero.xml?listing_id=item-alicante-01", timeout=10)
    root = ET.fromstring(r_kyero.text)
    assert root.findtext("./kyero/feed_version") == "3"
    # Verify real Ukrainian 'Площа (м²)' = 92 exported instead of hardcoded 90!
    assert root.findtext("./property/surface_area/built") == "92"

    r_openimmo = httpx.get(f"{live_server}/api/export/openimmo.xml?listing_id=item-alicante-01", timeout=10)
    assert "<openimmo>" in r_openimmo.text
    assert "<wohnflaeche>92</wohnflaeche>" in r_openimmo.text

    assert "Pisos.com" in httpx.get(f"{live_server}/api/export/report.csv?listing_id=item-alicante-01", timeout=10).text
    assert len(httpx.get(f"{live_server}/api/export/report.json?listing_id=item-alicante-01", timeout=10).json()["portals"]) >= 30
    assert "connect_over_cdp" in httpx.get(f"{live_server}/api/export/playwright/pisos.py?listing_id=item-alicante-01", timeout=10).text


def test_10_real_spanish_apartment_finder_downloads_genuine_hd_photos(live_server: str):
    r = httpx.post(f"{live_server}/api/listings/random-spain", timeout=35)
    assert r.status_code == 200
    item = r.json()["listing"]
    assert 3 <= len(item["photos"]) <= 6
    assert "Портал-джерело" in item["specs"]
    assert "Джерело (URL)" in item["specs"]

    # Confirm downloaded photos are GENUINE high-res photographic JPEGs/WebPs/PNGs (NEVER blank boxes!)
    for ph in item["photos"][:3]:
        r_img = httpx.get(f"{live_server}{ph['url']}", timeout=10)
        assert r_img.status_code == 200
        meta = is_real_non_blank_photo(r_img.content)
        assert meta is not None, f"Photo {ph['name']} failed real photographic validation!"
        ext, w, h = meta
        assert w >= 400 and h >= 260 and len(r_img.content) >= 12000

    r_kit = httpx.get(f"{live_server}/api/listings/{item['id']}/marketing-kit", timeout=10)
    assert r_kit.status_code == 200
    kit = r_kit.json()["kit"]
    assert "Hola" in kit["whatsapp_es"]
    assert len(kit["video_scripts"]) == 3
    all_copy = kit["whatsapp_es"] + kit["facebook_post"] + " ".join(
        s["title"] + s["hook"] + s["body"] + s["cta"] for s in kit["video_scripts"]
    )
    for ch in all_copy:
        assert ord(ch) < 0x1F300 and ch not in "☀️✨✅🔥🏠💶📐🛏⚡", f"Emoji found: {ch}"

    httpx.delete(f"{live_server}/api/listings/{item['id']}", timeout=5)


def test_11_accounts_vault_cookies_preserved_and_warning_autopause(live_server: str):
    r_acc = httpx.post(
        f"{live_server}/api/accounts",
        json={
            "id": "acc-test-tucasa",
            "platform_name": "Tucasa Custom Account",
            "portal_id": "tucasa",
            "category": "portal",
            "auth_type": "cookies_json",
            "login_identifier": "owner@tucasa.es",
            "health_status": "active",
            "cookies": '[{"name":"vl_session","value":"abc123","url":"http://127.0.0.1"}]',
        },
        timeout=5,
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["account"]["cookies_count"] == 1

    # Updating status with empty cookies MUST preserve existing cookies!
    r_upd = httpx.post(
        f"{live_server}/api/accounts",
        json={
            "id": "acc-test-tucasa",
            "platform_name": "Tucasa Custom Account",
            "portal_id": "tucasa",
            "category": "portal",
            "auth_type": "cookies_json",
            "login_identifier": "owner@tucasa.es",
            "health_status": "warning",
            "cookies": "",
            "restrictions_note": "Виявлено обмеження показів",
        },
        timeout=5,
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["account"]["cookies_count"] == 1

    r_run = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-alicante-01", "portal_ids": ["tucasa"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=30,
    )
    assert r_run.status_code == 200
    res = r_run.json()["results"][0]
    assert res["status"] == "owner_action"
    assert res["confirmation_id"].startswith("ACC-HOLD-")

    # resolve-owner MUST NOT override ACC-HOLD while account is still warning!
    r_res = httpx.post(f"{live_server}/api/runs/resolve-owner?listing_id=item-alicante-01", timeout=5)
    assert r_res.json()["skipped_paused"] >= 1

    httpx.delete(f"{live_server}/api/accounts/acc-test-tucasa", timeout=5)


def test_12_master_xlsx_6_tabs_and_interim_reports(live_server: str):
    r_rep = httpx.post(
        f"{live_server}/api/reports",
        json={"report_label": "Звіт +2год", "done_summary": "Прогін 30 майданчиків", "result_summary": "Успішно", "in_progress": "Соцмережі"},
        timeout=5,
    )
    assert r_rep.status_code == 200
    rep_id = r_rep.json()["report"]["id"]

    r_xlsx = httpx.get(f"{live_server}/api/export/master_report.xlsx?listing_id=item-alicante-01", timeout=10)
    assert r_xlsx.status_code == 200
    assert len(r_xlsx.content) > 2000

    with zipfile.ZipFile(io.BytesIO(r_xlsx.content)) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        for sheet_name in ("WhatsApp", "Facebook", "Сайти нерухомості", "Соціальні мережі", "Проміжні звіти", "Стан акаунтів"):
            assert sheet_name in wb_xml
        sheet3 = zf.read("xl/worksheets/sheet3.xml").decode("utf-8")
        assert "Pisos.com" in sheet3
        sheet5 = zf.read("xl/worksheets/sheet5.xml").decode("utf-8")
        assert "Звіт +2год" in sheet5

    httpx.delete(f"{live_server}/api/reports/{rep_id}", timeout=5)


def test_13_full_backup_and_restore(live_server: str):
    r_exp = httpx.get(f"{live_server}/api/backup/export", timeout=10)
    assert r_exp.status_code == 200
    snap = r_exp.json()
    assert snap["schema_version"] == 3
    assert len(snap["portals"]) >= 30
    r_imp = httpx.post(f"{live_server}/api/backup/import", json=snap, timeout=10)
    assert r_imp.status_code == 200
    assert r_imp.json()["restored"]["portals"] >= 30


def test_14_presentation_deck_served(live_server: str):
    r = httpx.get(f"{live_server}/presentation", timeout=5)
    assert r.status_code == 200
    assert "VerdeList AI" in r.text
    assert r.text.count('<section class="slide') == 9
    r_pdf = httpx.get(f"{live_server}/presentation.pdf", timeout=5)
    assert r_pdf.status_code == 200
    assert r_pdf.content[:4] == b"%PDF"


def test_15_universal_url_importer_and_ssrf_protection(live_server: str):
    # SSRF block on loopback / internal URLs
    assert httpx.post(f"{live_server}/api/listings/import-url", json={"url": "http://127.0.0.1:8000/"}, timeout=5).status_code == 400
    assert httpx.post(f"{live_server}/api/listings/import-url", json={"url": "http://localhost/admin"}, timeout=5).status_code == 400

    # Live import from green-acres.es public search/listing page
    r_imp = httpx.post(
        f"{live_server}/api/listings/import-url",
        json={"url": "https://www.green-acres.es/property-for-sale/alicante", "max_photos": 4},
        timeout=30,
    )
    assert r_imp.status_code == 200
    data = r_imp.json()
    assert data["ok"] is True
    assert data["listing"]["name"]
    assert data["photos_downloaded"] >= 1
    httpx.delete(f"{live_server}/api/listings/{data['listing']['id']}", timeout=5)


def test_16_live_url_inspector_and_account_tester(live_server: str):
    r_insp = httpx.post(
        f"{live_server}/api/portals/inspect-url",
        json={"url": "https://www.green-acres.es/property-for-sale/alicante"},
        timeout=20,
    )
    assert r_insp.status_code == 200
    assert r_insp.json()["http_status"] == 200

    # Account live connection tester
    r_acc = httpx.post(
        f"{live_server}/api/accounts",
        json={
            "id": "acc-live-test-01",
            "platform_name": "Green-Acres Account",
            "portal_id": "green_acres",
            "category": "portal",
            "auth_type": "cookies_json",
            "login_identifier": "test@green-acres.es",
            "health_status": "needs_login",
        },
        timeout=5,
    )
    assert r_acc.status_code == 200
    r_test = httpx.post(f"{live_server}/api/accounts/acc-live-test-01/test", timeout=20)
    assert r_test.status_code == 200
    assert r_test.json()["ok"] is True
    httpx.delete(f"{live_server}/api/accounts/acc-live-test-01", timeout=5)


def test_17_http_dom_fallback_engine_when_chromium_absent():
    """Simulates Render native Python without Chromium binary — verifies ZERO crash and full real form submission!"""
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["VERDELIST_FORCE_HTTP_FALLBACK"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                if httpx.get(f"{base_url}/health", timeout=1.5).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)

        r = httpx.post(
            f"{base_url}/api/runs/start",
            json={
                "listing_id": "item-alicante-01",
                "portal_ids": ["pisos", "habitaclia", "wallapop", "rightmove_overseas"],
                "force_retry": True,
                "use_sandbox_urls": True,
                "sync": True,
            },
            timeout=30,
        )
        assert r.status_code == 200
        results = {x["portal_id"]: x for x in r.json()["results"]}
        assert results["pisos"]["status"] == "published"
        assert results["habitaclia"]["status"] == "moderation"
        assert results["wallapop"]["status"] == "owner_action"
        assert results["rightmove_overseas"]["status"] == "error"
        # Verify visual PNG snapshot was generated even in HTTP fallback mode!
        shot_url = results["pisos"]["screenshot_path"]
        r_shot = httpx.get(f"{base_url}{shot_url}", timeout=5)
        assert r_shot.status_code == 200
        assert r_shot.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(r_shot.content) > 4000
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def test_18_upload_xss_security_and_invalid_input_validation(live_server: str):
    # Reject SVG/HTML masquerading as photo upload (stored XSS protection)
    r_xss = httpx.post(
        f"{live_server}/api/listings/item-alicante-01/photos",
        files=[("files", ("evil.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml"))],
        timeout=5,
    )
    assert r_xss.status_code == 400

    # Reject non-numeric price cleanly with HTTP 400 (never 500)
    r_bad = httpx.post(
        f"{live_server}/api/listings",
        json={"id": "bad-price", "name": "Test", "price": "not-a-number"},
        timeout=5,
    )
    assert r_bad.status_code == 400

    # Chrome extension zip download endpoint
    r_ext = httpx.get(f"{live_server}/api/extension/download.zip", timeout=5)
    assert r_ext.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_ext.content)) as zf:
        names = zf.namelist()
        for req_f in ("manifest.json", "bridge.js", "background.js", "page_agent.js", "popup.js"):
            assert f"verdelist-chrome-extension/{req_f}" in names


def test_19_extension_publication_report_and_live_progress(live_server: str):
    # Reject XSS/SVG data URL in screenshot_data_url
    r_bad = httpx.post(
        f"{live_server}/api/publications/report",
        json={
            "listing_id": "item-alicante-01",
            "portal_id": "pisos",
            "status": "published",
            "screenshot_data_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        },
        timeout=5,
    )
    assert r_bad.status_code == 400

    # Report real progress from Chrome Live Agent
    r_prog = httpx.post(
        f"{live_server}/api/runs/live-progress",
        json={
            "listing_id": "item-alicante-01",
            "running": True,
            "portal_id": "pisos",
            "portal_name": "Pisos.com",
            "step": 3,
            "step_text": "Заповнюю форму у Chrome...",
            "processed": 1,
            "total": 2,
            "log_message": "Chrome Live Agent відкрив Pisos.com",
        },
        timeout=5,
    )
    assert r_prog.status_code == 200
    assert r_prog.json()["live"]["engine_mode"] == "chrome_extension"

    # Report real publication with valid PNG data URL screenshot
    b64_png = base64.b64encode(TINY_PNG).decode("ascii")
    r_rep = httpx.post(
        f"{live_server}/api/publications/report",
        json={
            "listing_id": "item-alicante-01",
            "portal_id": "pisos",
            "portal_name": "Pisos.com",
            "status": "published",
            "confirmation_id": "EXT-PISOS-77777",
            "listing_url": "https://www.pisos.com/publicar-anuncio/",
            "note": "Опубліковано через Chrome Live Agent",
            "filled_fields": ["title", "price", "photos(3)"],
            "screenshot_data_url": f"data:image/png;base64,{b64_png}",
            "processed": 1,
            "total": 1,
        },
        timeout=10,
    )
    assert r_rep.status_code == 200
    shot_url = r_rep.json()["screenshot_url"]
    assert shot_url.startswith("/screenshots/ext_")
    assert httpx.get(f"{live_server}{shot_url}", timeout=5).content[:8] == b"\x89PNG\r\n\x1a\n"

    # Mark batch finished so other tests aren't blocked
    httpx.post(
        f"{live_server}/api/runs/live-progress",
        json={"listing_id": "item-alicante-01", "running": False, "step": 6, "step_text": "Завершено", "processed": 1, "total": 1},
        timeout=5,
    )


def test_20_xml_portal_endpoint_and_paid_policy(live_server: str):
    # Non-XML portal rejected cleanly with 400
    assert httpx.post(
        f"{live_server}/api/runs/xml-portal",
        json={"listing_id": "item-alicante-01", "portal_id": "pisos"},
        timeout=5,
    ).status_code == 400

    # Free XML portal yaencontre succeeds with downloadable URL
    r_ok = httpx.post(
        f"{live_server}/api/runs/xml-portal",
        json={"listing_id": "item-alicante-01", "portal_id": "yaencontre", "force_retry": True},
        timeout=10,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["publication"]["status"] == "published"
    assert "/api/export/kyero.xml" in r_ok.json()["download_url"]

    # Paid XML portal kyero blocked for listing without paid_approved
    r_paid = httpx.post(
        f"{live_server}/api/runs/xml-portal",
        json={"listing_id": "item-valencia-02", "portal_id": "kyero", "force_retry": True},
        timeout=10,
    )
    assert r_paid.status_code == 200
    assert r_paid.json()["publication"]["status"] == "owner_action"


def test_21_real_chromium_unpacked_extension_v2_end_to_end(live_server: str, tmp_path: Path):
    """Loads the ACTUAL unpacked chrome-extension/ v2.0.0 into Chromium, verifies live bridge handshake & real tab execution + captureVisibleTab!"""
    import asyncio
    from playwright.async_api import async_playwright

    ext_path = str((ROOT_DIR / "chrome-extension").resolve())
    user_data = str((tmp_path / "chrome_ext_profile").resolve())

    async def _run_ext_e2e():
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(
                user_data,
                headless=False,
                args=[
                    "--headless=new",
                    f"--disable-extensions-except={ext_path}",
                    f"--load-extension={ext_path}",
                    "--no-sandbox",
                ],
                viewport={"width": 1280, "height": 860},
            )
            try:
                page = await ctx.new_page()
                await page.goto(live_server, wait_until="domcontentloaded", timeout=20000)
                # Wait for bridge.js to inject and complete VL_PING -> VL_EXT_READY
                await page.wait_for_function(
                    "() => (document.documentElement.dataset.verdelistExtVersion || '').startsWith('2.') && typeof extConnected !== 'undefined' && extConnected === true",
                    timeout=12000,
                )

                # Verify sidebar badge immediately reflects v2.x connected
                badge_txt = (await page.locator("#cdpBadge").inner_text()).strip()
                assert "2." in badge_txt, f"Expected v2.x badge, got {badge_txt!r}"

                # Trigger REAL VL_RUN_BATCH through the website -> bridge.js -> background.js -> real Chrome tab (/sandbox/pisos) -> page_agent.js -> captureVisibleTab -> /api/publications/report!
                state = httpx.get(f"{live_server}/api/state?listing_id=item-alicante-01", timeout=5).json()
                listing = next(x for x in state["listings"] if x["id"] == "item-alicante-01")
                sandbox_portal = {
                    "id": "pisos",
                    "name": "Pisos.com",
                    "lang": "es",
                    "method": "Playwright Form",
                    "submit_url": f"{live_server}/sandbox/pisos",
                }
                await page.evaluate(
                    """([srv, listing, portal]) => {
                        window.__vlTestDone = null;
                        window.addEventListener('message', (e) => {
                            if (e.data && e.data.source === 'verdelist-ext' && e.data.type === 'VL_BATCH_DONE') {
                                window.__vlTestDone = e.data;
                            }
                        });
                        window.postMessage({
                            source: 'verdelist-web',
                            type: 'VL_RUN_BATCH',
                            batchId: 'e2e-ext-test',
                            serverUrl: srv,
                            listing,
                            portals: [portal],
                            dryRun: false,
                            typingSpeed: 'fast',
                            autoSubmit: true,
                        }, window.location.origin);
                    }""",
                    [live_server, listing, sandbox_portal],
                )
                await page.wait_for_function("() => window.__vlTestDone !== null", timeout=30000)
                done_payload = await page.evaluate("() => window.__vlTestDone")
                assert done_payload["processed"] == 1
                assert done_payload["summary"]["published"] == 1, f"Unexpected summary: {done_payload}"

                # Verify real publication & real Chrome screenshot persisted in backend SQLite!
                after = httpx.get(f"{live_server}/api/state?listing_id=item-alicante-01", timeout=5).json()
                pub = after["publications"]["pisos"]
                assert pub["status"] == "published"
                assert len(pub["filled_fields"]) >= 8
                assert pub["screenshot_path"].startswith("/screenshots/ext_")
                shot_bytes = httpx.get(f"{live_server}{pub['screenshot_path']}", timeout=5).content
                assert len(shot_bytes) > 5000
            finally:
                await ctx.close()

    asyncio.run(_run_ext_e2e())
