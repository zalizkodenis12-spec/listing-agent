"""
VerdeList AI — Real Feed & Report Exporters (Kyero v3 XML, OpenImmo XML, CSV, Playwright Script).
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import xml.sax.saxutils as saxutils
from typing import Any

from ..database import compute_listing_fingerprint

_COUNTRY_ISO = {
    "spain": "ESP", "іспанія": "ESP", "españa": "ESP",
    "germany": "DEU", "німеччина": "DEU",
    "france": "FRA", "франція": "FRA",
    "italy": "ITA", "італія": "ITA",
    "portugal": "PRT", "португалія": "PRT",
    "poland": "POL", "польща": "POL",
    "ukraine": "UKR", "україна": "UKR",
    "united kingdom": "GBR", "uk": "GBR",
    "netherlands": "NLD", "нідерланди": "NLD",
    "switzerland": "CHE", "швейцарія": "CHE",
    "austria": "AUT", "австрія": "AUT",
}


def _find_spec(specs: dict[str, Any], *keywords: str, default: str = "") -> str:
    for k, v in specs.items():
        kl = str(k).lower()
        if any(w in kl for w in keywords) and str(v).strip():
            return str(v).strip()
    return default


def generate_kyero_xml(listing: dict[str, Any], base_url: str = "") -> str:
    esc = saxutils.escape
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    texts = listing.get("texts") or {}
    specs = listing.get("specs") or {}
    area = re.sub(r"[^\d.]", "", _find_spec(specs, "площ", "area", "m2", "м²", default="90")) or "90"
    beds = re.sub(r"[^\d]", "", _find_spec(specs, "спальн", "bed", "кімнат", default="2")) or "2"
    baths = re.sub(r"[^\d]", "", _find_spec(specs, "ванн", "bath", default="1")) or "1"
    energy = _find_spec(specs, "енерго", "энерго", "cee", "energy", default="B")

    features_xml = "\n".join(
        f"      <feature>{esc(f'{k}: {v}')}</feature>"
        for k, v in specs.items()
        if str(v).strip() and "url" not in str(k).lower()
    )
    prefix = base_url.rstrip("/") if base_url else "https://verdelist.local"
    photos = listing.get("photos") or []
    images_xml = "\n".join(
        f'      <image id="{i + 1}"><url>{esc(prefix)}/uploads/{esc(str(ph.get("filename", f"photo_{i+1}.jpg")))}</url></image>'
        for i, ph in enumerate(photos)
    )
    uk_or_ru = texts.get("uk") or texts.get("ru") or {}
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<root>
  <kyero><feed_version>3</feed_version></kyero>
  <property>
    <id>{esc(str(listing.get('id', 'item-1')))}</id>
    <date>{now}</date>
    <ref>{compute_listing_fingerprint(listing)}</ref>
    <price>{int(float(listing.get('price') or 0))}</price>
    <currency>{esc(str(listing.get('currency') or 'EUR'))}</currency>
    <price_freq>sale</price_freq>
    <type>{esc('Apartment' if listing.get('item_type') == 'real_estate' else 'Product')}</type>
    <town>{esc(str(listing.get('city') or ''))}</town>
    <province>{esc(str(listing.get('province') or ''))}</province>
    <postal_code>{esc(str(listing.get('postal_code') or ''))}</postal_code>
    <country>{esc(str(listing.get('country') or 'Spain'))}</country>
    <beds>{esc(beds)}</beds>
    <baths>{esc(baths)}</baths>
    <surface_area><built>{esc(area)}</built></surface_area>
    <energy_rating><consumption>{esc(energy)}</consumption></energy_rating>
    <title>
      <es>{esc(str((texts.get('es') or {}).get('title', listing.get('name', ''))))}</es>
      <en>{esc(str((texts.get('en') or {}).get('title', listing.get('name', ''))))}</en>
      <de>{esc(str((texts.get('de') or {}).get('title', listing.get('name', ''))))}</de>
      <fr>{esc(str((texts.get('fr') or {}).get('title', listing.get('name', ''))))}</fr>
      <uk>{esc(str(uk_or_ru.get('title', listing.get('name', ''))))}</uk>
    </title>
    <desc>
      <es>{esc(str((texts.get('es') or {}).get('description', '')))}</es>
      <en>{esc(str((texts.get('en') or {}).get('description', '')))}</en>
      <de>{esc(str((texts.get('de') or {}).get('description', '')))}</de>
      <fr>{esc(str((texts.get('fr') or {}).get('description', '')))}</fr>
      <uk>{esc(str(uk_or_ru.get('description', '')))}</uk>
    </desc>
    <features>
{features_xml}
    </features>
    <images>
{images_xml}
    </images>
  </property>
</root>"""


def generate_openimmo_xml(listing: dict[str, Any], base_url: str = "") -> str:
    esc = saxutils.escape
    texts = listing.get("texts") or {}
    de_block = texts.get("de") or texts.get("en") or texts.get("uk") or {}
    specs = listing.get("specs") or {}
    area = re.sub(r"[^\d.]", "", _find_spec(specs, "площ", "area", "m2", "м²", default="90")) or "90"
    rooms = re.sub(r"[^\d]", "", _find_spec(specs, "спальн", "bed", "кімнат", default="3")) or "3"
    country_raw = str(listing.get("country") or "Spain").strip().lower()
    iso_land = _COUNTRY_ISO.get(country_raw, "ESP")
    prefix = base_url.rstrip("/") if base_url else "https://verdelist.local"
    photos = listing.get("photos") or []
    anhaenge = "\n".join(
        f'        <anhang location="REMOTE" gruppe="BILD"><anhangtitel>{esc(str(ph.get("name", f"photo_{i+1}")))}</anhangtitel>'
        f'<daten><pfad>{esc(prefix)}/uploads/{esc(str(ph.get("filename", "")))}</pfad></daten></anhang>'
        for i, ph in enumerate(photos)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<openimmo>
  <anbieter>
    <anbieternr>VERDELIST-AI</anbieternr>
    <immobilie>
      <objektkategorie>
        <nutzungsart WOHNEN="true"/>
        <vermarktungsart KAUF="true"/>
        <objektart><wohnung wohnungtyp="ETAGE"/></objektart>
      </objektkategorie>
      <geo>
        <plz>{esc(str(listing.get('postal_code') or ''))}</plz>
        <ort>{esc(str(listing.get('city') or ''))}</ort>
        <land iso_land={saxutils.quoteattr(iso_land)}/>
      </geo>
      <preise>
        <kaufpreis>{int(float(listing.get('price') or 0))}</kaufpreis>
        <waehrung iso_waehrung={saxutils.quoteattr(str(listing.get('currency') or 'EUR'))}/>
      </preise>
      <flaechen>
        <wohnflaeche>{esc(area)}</wohnflaeche>
        <anzahl_zimmer>{esc(rooms)}</anzahl_zimmer>
      </flaechen>
      <freitexte>
        <objekttitel>{esc(str(de_block.get('title') or listing.get('name') or ''))}</objekttitel>
        <objektbeschreibung>{esc(str(de_block.get('description') or ''))}</objektbeschreibung>
      </freitexte>
      <anhaenge>
{anhaenge}
      </anhaenge>
    </immobilie>
  </anbieter>
</openimmo>"""


def generate_csv_report(
    listing: dict[str, Any],
    portals: list[dict[str, Any]],
    pubs_by_portal: dict[str, dict[str, Any]],
) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "#",
            "Майданчик",
            "Країна",
            "Тип",
            "URL подачі",
            "Умови",
            "Вартість",
            "Спосіб автоматизації",
            "Обмеження",
            "Заміна",
            "Фактичний статус",
            "ID підтвердження",
            "Посилання / Результат",
            "Заповнені поля",
        ]
    )
    status_labels = {
        "published": "Опубліковано",
        "moderation": "На модерації",
        "owner_action": "Потрібна дія власника",
        "error": "Помилка",
    }
    for idx, p in enumerate(portals, start=1):
        pub = pubs_by_portal.get(p["id"]) or {}
        st = status_labels.get(pub.get("status", ""), "Очікує")
        writer.writerow(
            [
                idx,
                p["name"],
                p["country"],
                p["category"],
                p["submit_url"],
                p.get("terms", ""),
                p.get("cost", ""),
                p.get("method", ""),
                p.get("limitation", ""),
                p.get("replacement_name") or "Не потрібна",
                st,
                pub.get("confirmation_id") or "—",
                f"{pub.get('listing_url', '')} | {pub.get('note', '')}".strip(" |"),
                ", ".join(pub.get("filled_fields") or []),
            ]
        )
    return "\ufeff" + buf.getvalue()


def generate_playwright_script(listing: dict[str, Any], portal: dict[str, Any]) -> str:
    fm = portal.get("field_mapping") or {}
    safe_name = str(portal["name"]).replace('"""', "'''")
    safe_url = str(portal["submit_url"]).replace('"""', "'''")
    specs = listing.get("specs") or {}
    area_val = re.sub(r"[^\d.]", "", _find_spec(specs, "площ", "area", "m2", "м²", default=""))
    return f'''"""
VerdeList AI — Standalone Single-Window Chrome CDP Playwright Script
Portal: {safe_name} ({safe_url})
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

CDP_URL = "http://127.0.0.1:9222"
TARGET_URL = {json.dumps(portal["submit_url"])}
FIELD_MAPPING = {json.dumps(fm, ensure_ascii=False, indent=2)}
LISTING = {json.dumps({k: v for k, v in listing.items() if k != "photos"}, ensure_ascii=False, indent=2)}
PHOTO_FILES = {json.dumps([ph.get("filename", "") for ph in (listing.get("photos") or [])], ensure_ascii=False)}

async def run():
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(CDP_URL)
            context = browser.contexts[0]
            page = await context.new_page()
            own_browser = False
        except Exception:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context(viewport={{"width": 1280, "height": 860}})
            page = await context.new_page()
            own_browser = True

        await page.goto(TARGET_URL, wait_until="domcontentloaded")
        print("Opened:", page.url, "| Category:", FIELD_MAPPING.get("category_path"))
        lang_blk = (LISTING.get("texts") or {{}}).get({json.dumps(portal.get("lang", "es"))}) or (LISTING.get("texts") or {{}}).get("en") or {{}}
        pairs = [
            ("title_field", lang_blk.get("title", LISTING.get("name", ""))),
            ("price_field", str(int(float(LISTING.get("price") or 0)))),
            ("description_field", lang_blk.get("description", "")),
            ("location_field", str(LISTING.get("city", ""))),
            ("area_field", {json.dumps(area_val)}),
        ]
        for sel_key, val in pairs:
            sel = str(FIELD_MAPPING.get(sel_key, "")).strip()
            if not val or not sel or sel.startswith("<") or sel.startswith("api.") or sel.startswith("rtdf."):
                continue
            if await page.locator(sel).count() > 0:
                await page.locator(sel).first.fill(val)

        upload_files = [str(Path("data/uploads") / f) for f in PHOTO_FILES if (Path("data/uploads") / f).is_file()]
        if upload_files and await page.locator('input[type="file"]').count() > 0:
            await page.locator('input[type="file"]').first.set_input_files(upload_files)

        if own_browser:
            await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
'''
