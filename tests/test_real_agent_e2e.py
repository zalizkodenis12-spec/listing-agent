"""
VerdeList AI — Real Live E2E Test Suite (FastAPI + SQLite + Real Playwright Chromium).
Tests 30-portal registry, Idealista/Fotocasa exclusion, universal non-Spain products,
real photo uploads, real Playwright form filling, screenshots, deduplication,
CAPTCHA/SMS/validation error isolation, Dry-Run mode, discovery, replacements & exports.
"""
from __future__ import annotations

import base64
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

# Minimal valid 1x1 light-green PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_server():
    # Use a clean test DB by backing up if needed? Better: clean state via temp DB or wipe test items
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 20
    ready = False
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.5)
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.3)
    if not ready:
        proc.terminate()
        raise RuntimeError("Live FastAPI test server failed to start")

    # Speed up typing for test suite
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
    data = r.json()
    portals = data["portals"]
    assert len(portals) >= 30
    for p in portals:
        hay = (p["name"] + " " + p["submit_url"]).lower()
        assert "idealista" not in hay
        assert "fotocasa" not in hay

    # Verify hard-block on Idealista and Fotocasa
    r_bad1 = httpx.post(
        f"{live_server}/api/portals",
        json={"name": "Idealista Spain", "country": "Испания", "submit_url": "https://www.idealista.com/publicar"},
        timeout=5,
    )
    assert r_bad1.status_code == 400
    r_bad2 = httpx.post(
        f"{live_server}/api/portals",
        json={"name": "Fotocasa Pro", "country": "Испания", "submit_url": "https://www.fotocasa.es/publicar"},
        timeout=5,
    )
    assert r_bad2.status_code == 400


def test_02_universal_listing_crud_real_photo_upload_and_translation(live_server: str):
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
    r = httpx.post(f"{live_server}/api/listings", json=payload, timeout=10)
    assert r.status_code == 200
    assert r.json()["listing"]["id"] == item_id

    # Upload real PNG file
    r_up = httpx.post(
        f"{live_server}/api/listings/{item_id}/photos",
        files=[("files", ("apartment_test.png", TINY_PNG, "image/png"))],
        timeout=10,
    )
    assert r_up.status_code == 200
    photos = r_up.json()["listing"]["photos"]
    assert len(photos) == 1
    photo_url = photos[0]["url"]

    # Confirm static file is served
    r_img = httpx.get(f"{live_server}{photo_url}", timeout=5)
    assert r_img.status_code == 200
    assert len(r_img.content) == len(TINY_PNG)

    # Generate 5-language texts
    r_tr = httpx.post(f"{live_server}/api/listings/{item_id}/translate", timeout=15)
    assert r_tr.status_code == 200
    texts = r_tr.json()["listing"]["texts"]
    for lang in ("es", "en", "de", "fr", "ru"):
        assert texts[lang]["title"]
        assert texts[lang]["description"]


def test_03_real_playwright_fills_spanish_apartment_and_captures_screenshots(live_server: str):
    # Attach real PNG photo to Alicante apartment
    httpx.post(
        f"{live_server}/api/listings/item-alicante-01/photos",
        files=[("files", ("alicante_terrace.png", TINY_PNG, "image/png"))],
        timeout=10,
    )
    httpx.post(f"{live_server}/api/runs/reset?listing_id=item-alicante-01", timeout=5)

    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={
            "listing_id": "item-alicante-01",
            "portal_ids": ["pisos", "habitaclia"],
            "force_retry": True,
            "use_sandbox_urls": True,
            "sync": True,
            "headless": True,
        },
        timeout=60,
    )
    assert r.status_code == 200
    results = {x["portal_id"]: x for x in r.json()["results"]}
    assert results["pisos"]["status"] == "published"
    assert results["habitaclia"]["status"] == "moderation"
    assert len(results["pisos"]["filled_fields"]) >= 8
    assert any("photos(" in f for f in results["pisos"]["filled_fields"])

    # Verify real screenshot served over HTTP
    shot_url = results["pisos"]["screenshot_path"]
    assert shot_url.startswith("/screenshots/")
    r_shot = httpx.get(f"{live_server}{shot_url}", timeout=5)
    assert r_shot.status_code == 200
    assert len(r_shot.content) > 5000


def test_04_real_deduplication_skips_already_submitted(live_server: str):
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={
            "listing_id": "item-alicante-01",
            "portal_ids": ["pisos", "habitaclia"],
            "force_retry": False,
            "use_sandbox_urls": True,
            "sync": True,
            "headless": True,
        },
        timeout=30,
    )
    assert r.status_code == 200
    for item in r.json()["results"]:
        assert item["attempts"] == 1  # Not re-submitted!

    logs = httpx.get(f"{live_server}/api/state?listing_id=item-alicante-01", timeout=10).json()["logs"]
    assert any("дедупликация" in l["message"].lower() for l in logs)


def test_05_real_playwright_detects_captcha_sms_and_validation_errors(live_server: str):
    httpx.delete(f"{live_server}/api/errors", timeout=5)
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={
            "listing_id": "item-alicante-01",
            "portal_ids": ["wallapop", "milanuncios", "rightmove_overseas"],
            "force_retry": True,
            "use_sandbox_urls": True,
            "sync": True,
            "headless": True,
        },
        timeout=60,
    )
    assert r.status_code == 200
    results = {x["portal_id"]: x for x in r.json()["results"]}
    assert results["wallapop"]["status"] == "owner_action"
    assert results["milanuncios"]["status"] == "owner_action"
    assert results["rightmove_overseas"]["status"] == "error"

    errs = httpx.get(f"{live_server}/api/errors", timeout=5).json()["errors"]
    err_portals = {e["portal_id"] for e in errs}
    assert {"wallapop", "milanuncios", "rightmove_overseas"}.issubset(err_portals)


def test_06_paid_consent_enforcement_and_owner_resolution(live_server: str):
    httpx.post(f"{live_server}/api/runs/reset?listing_id=item-valencia-02", timeout=5)
    # item-valencia-02 has paid_approved=False, kyero is paid
    r = httpx.post(
        f"{live_server}/api/runs/start",
        json={
            "listing_id": "item-valencia-02",
            "portal_ids": ["kyero"],
            "force_retry": True,
            "use_sandbox_urls": True,
            "sync": True,
            "headless": True,
        },
        timeout=30,
    )
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "owner_action"

    # Owner confirms action
    r_conf = httpx.post(f"{live_server}/api/runs/resolve-owner?listing_id=item-valencia-02", timeout=5)
    assert r_conf.status_code == 200
    assert r_conf.json()["confirmed"] >= 1


def test_07_controlled_discovery_and_non_spain_product_playwright(live_server: str):
    r_disc = httpx.post(
        f"{live_server}/api/discovery",
        json={
            "query": "NFC визитки и электроника",
            "countries": "Украина, Польша, Германия",
            "exclusions": "idealista,fotocasa",
            "probe_live": False,
        },
        timeout=15,
    )
    assert r_disc.status_code == 200
    cands = r_disc.json()["candidates"]
    assert len(cands) >= 5
    for c in cands:
        assert "idealista" not in c["name"].lower()
        assert "fotocasa" not in c["name"].lower()

    # Approve a discovered Polish/European marketplace
    pick = next((c for c in cands if c["id"] == "disc-olx-pl"), cands[0])
    r_add = httpx.post(f"{live_server}/api/portals", json=pick, timeout=5)
    assert r_add.status_code == 200
    added_id = r_add.json()["portal"]["id"]

    # Run real Playwright with universal product card on the newly added marketplace
    r_run = httpx.post(
        f"{live_server}/api/runs/start",
        json={
            "listing_id": "test-prod-sony-01",
            "portal_ids": [added_id],
            "force_retry": True,
            "use_sandbox_urls": True,
            "sync": True,
            "headless": True,
        },
        timeout=45,
    )
    assert r_run.status_code == 200
    res = r_run.json()["results"][0]
    assert res["status"] == "published"
    assert any("Sony" in f for f in res["filled_fields"])

    # Clean up test portal & test listing
    httpx.delete(f"{live_server}/api/portals/{added_id}", timeout=5)
    httpx.delete(f"{live_server}/api/listings/test-prod-sony-01", timeout=5)


def test_08_dry_run_mode_fills_without_submitting(live_server: str):
    httpx.post(f"{live_server}/api/settings", json={"dry_run": "1"}, timeout=5)
    try:
        r = httpx.post(
            f"{live_server}/api/runs/start",
            json={
                "listing_id": "item-alicante-01",
                "portal_ids": ["tucasa"],
                "force_retry": True,
                "use_sandbox_urls": True,
                "sync": True,
                "headless": True,
            },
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
    assert r_kyero.status_code == 200
    root = ET.fromstring(r_kyero.text)
    assert root.findtext("./kyero/feed_version") == "3"
    assert root.findtext("./property/town") == "Alicante"

    r_openimmo = httpx.get(f"{live_server}/api/export/openimmo.xml?listing_id=item-alicante-01", timeout=10)
    assert r_openimmo.status_code == 200
    assert "<openimmo>" in r_openimmo.text

    r_csv = httpx.get(f"{live_server}/api/export/report.csv?listing_id=item-alicante-01", timeout=10)
    assert r_csv.status_code == 200
    assert "Pisos.com" in r_csv.text

    r_json = httpx.get(f"{live_server}/api/export/report.json?listing_id=item-alicante-01", timeout=10)
    assert r_json.status_code == 200
    assert len(r_json.json()["portals"]) >= 30

    r_py = httpx.get(f"{live_server}/api/export/playwright/pisos.py?listing_id=item-alicante-01", timeout=10)
    assert r_py.status_code == 200
    assert "connect_over_cdp" in r_py.text
