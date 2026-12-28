"""
VerdeList AI v3.0 — 14 Real Live E2E Tests (FastAPI + SQLite + Real Playwright Chromium).
Verifies: 30 portals, Idealista/Fotocasa hard-block, universal product, real PNG uploads,
real Playwright form fill & screenshots, deduplication, CAPTCHA/SMS/validation error center,
paid consent, controlled discovery, Dry-Run, random Spain apartment + 10x Content Studio,
Accounts Vault (Cookies + auto-pause on warning), 6-sheet Master Excel .xlsx, Backup/Restore, and Presentation.
"""
from __future__ import annotations

import base64
import io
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
        "name": "Наушники Sony WH-1000XM5 (EU)",
        "price": 279,
        "currency": "EUR",
        "country": "Poland",
        "city": "Warsaw",
        "province": "Mazowieckie",
        "postal_code": "00-001",
        "category_hint": "Electronics > Headphones",
        "condition": "Новый",
        "specs": {"Бренд": "Sony", "Материал": "Экокожа", "Цвет": "Чёрный"},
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
    for lang in ("es", "en", "de", "fr", "ru"):
        assert len(texts[lang]["description"]) > 60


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
    assert any("photos(" in f for f in results["pisos"]["filled_fields"])

    shot_url = results["pisos"]["screenshot_path"]
    assert len(httpx.get(f"{live_server}{shot_url}", timeout=5).content) > 5000

    # Verify persistent live state stored in SQLite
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
    assert any("дедупликация" in l["message"].lower() for l in logs)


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
        json={"query": "NFC визитки и электроника", "countries": "Украина, Польша, Германия", "exclusions": "idealista,fotocasa", "probe_live": False},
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
    assert ET.fromstring(r_kyero.text).findtext("./kyero/feed_version") == "3"
    assert "<openimmo>" in httpx.get(f"{live_server}/api/export/openimmo.xml?listing_id=item-alicante-01", timeout=10).text
    assert "Pisos.com" in httpx.get(f"{live_server}/api/export/report.csv?listing_id=item-alicante-01", timeout=10).text
    assert len(httpx.get(f"{live_server}/api/export/report.json?listing_id=item-alicante-01", timeout=10).json()["portals"]) >= 30
    assert "connect_over_cdp" in httpx.get(f"{live_server}/api/export/playwright/pisos.py?listing_id=item-alicante-01", timeout=10).text


def test_10_random_spain_apartment_and_marketing_kit(live_server: str):
    r = httpx.post(f"{live_server}/api/listings/random-spain", timeout=10)
    assert r.status_code == 200
    item = r.json()["listing"]
    assert len(item["photos"]) == 3
    assert "EUR/m²" in item["texts"]["es"]["description"] or "EUR/м²" in item["texts"]["ru"]["description"]
    # Confirm real PNG photo on disk served via HTTP
    r_img = httpx.get(f"{live_server}{item['photos'][0]['url']}", timeout=5)
    assert r_img.status_code == 200
    assert r_img.content[:8] == b"\x89PNG\r\n\x1a\n"

    r_kit = httpx.get(f"{live_server}/api/listings/{item['id']}/marketing-kit", timeout=10)
    assert r_kit.status_code == 200
    kit = r_kit.json()["kit"]
    assert "Hola" in kit["whatsapp_es"]
    assert len(kit["video_scripts"]) == 3
    # Verify strictly ZERO emojis in generated marketing copy
    all_copy = kit["whatsapp_es"] + kit["facebook_post"] + " ".join(
        s["title"] + s["hook"] + s["body"] + s["cta"] for s in kit["video_scripts"]
    )
    for ch in all_copy:
        assert ord(ch) < 0x1F300 and ch not in "☀️✨✅🔥🏠💶📐🛏⚡", f"Emoji found: {ch}"

    httpx.delete(f"{live_server}/api/listings/{item['id']}", timeout=5)


def test_11_accounts_vault_cookies_and_warning_autopause(live_server: str):
    # Connect custom account with Cookies JSON for tucasa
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

    # Now mark account as 'warning' -> automation MUST auto-pause (TZ guardrail!)
    httpx.post(
        f"{live_server}/api/accounts",
        json={
            "id": "acc-test-tucasa",
            "platform_name": "Tucasa Custom Account",
            "portal_id": "tucasa",
            "category": "portal",
            "auth_type": "cookies_json",
            "login_identifier": "owner@tucasa.es",
            "health_status": "warning",
            "restrictions_note": "Обнаружено ограничение показов",
        },
        timeout=5,
    )
    r_run = httpx.post(
        f"{live_server}/api/runs/start",
        json={"listing_id": "item-alicante-01", "portal_ids": ["tucasa"], "force_retry": True, "use_sandbox_urls": True, "sync": True, "headless": True},
        timeout=30,
    )
    assert r_run.status_code == 200
    res = r_run.json()["results"][0]
    assert res["status"] == "owner_action"
    assert res["confirmation_id"].startswith("ACC-HOLD-")

    httpx.delete(f"{live_server}/api/accounts/acc-test-tucasa", timeout=5)


def test_12_master_xlsx_6_tabs_and_interim_reports(live_server: str):
    r_rep = httpx.post(
        f"{live_server}/api/reports",
        json={"report_label": "Отчёт +2ч", "done_summary": "Прогон 30 площадок", "result_summary": "Успешно", "in_progress": "Соцсети"},
        timeout=5,
    )
    assert r_rep.status_code == 200
    rep_id = r_rep.json()["report"]["id"]

    r_xlsx = httpx.get(f"{live_server}/api/export/master_report.xlsx?listing_id=item-alicante-01", timeout=10)
    assert r_xlsx.status_code == 200
    assert len(r_xlsx.content) > 2000

    with zipfile.ZipFile(io.BytesIO(r_xlsx.content)) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        for sheet_name in ("WhatsApp", "Facebook", "Сайты недвижимости", "Социальные сети", "Промежуточные отчёты", "Состояние аккаунтов"):
            assert sheet_name in wb_xml
        sheet3 = zf.read("xl/worksheets/sheet3.xml").decode("utf-8")
        assert "Pisos.com" in sheet3
        sheet5 = zf.read("xl/worksheets/sheet5.xml").decode("utf-8")
        assert "Отчёт +2ч" in sheet5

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
    assert r.text.count('<section class="slide') == 8
