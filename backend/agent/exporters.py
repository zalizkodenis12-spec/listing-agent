"""
VerdeList AI — Real Feed & Report Exporters (Kyero v3 XML, OpenImmo XML, CSV, Playwright Script).
"""
from __future__ import annotations

import csv
import io
import json
import time
import xml.sax.saxutils as saxutils
from typing import Any

from ..database import compute_listing_fingerprint


def generate_kyero_xml(listing: dict[str, Any]) -> str:
    esc = saxutils.escape
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    texts = listing.get("texts") or {}
    specs = listing.get("specs") or {}
    area = next((str(v) for k, v in specs.items() if "площад" in k.lower() or "area" in k.lower()), "90")
    beds = next((str(v) for k, v in specs.items() if "спальн" in k.lower() or "bed" in k.lower()), "2")
    baths = next((str(v) for k, v in specs.items() if "ванн" in k.lower() or "bath" in k.lower()), "1")
    energy = next((str(v) for k, v in specs.items() if "энерго" in k.lower() or "cee" in k.lower()), "B")

    features_xml = "\n".join(
        f"      <feature>{esc(f'{k}: {v}')}</feature>" for k, v in specs.items() if str(v).strip()
    )
    photos = listing.get("photos") or []
    images_xml = "\n".join(
        f'      <image id="{i + 1}"><url>https://cdn.verdelist.example/uploads/{esc(str(ph.get("filename", f"photo_{i+1}.jpg")))}</url></image>'
        for i, ph in enumerate(photos)
    )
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
      <ru>{esc(str((texts.get('ru') or {}).get('title', listing.get('name', ''))))}</ru>
    </title>
    <desc>
      <es>{esc(str((texts.get('es') or {}).get('description', '')))}</es>
      <en>{esc(str((texts.get('en') or {}).get('description', '')))}</en>
      <de>{esc(str((texts.get('de') or {}).get('description', '')))}</de>
      <fr>{esc(str((texts.get('fr') or {}).get('description', '')))}</fr>
      <ru>{esc(str((texts.get('ru') or {}).get('description', '')))}</ru>
    </desc>
    <features>
{features_xml}
    </features>
    <images>
{images_xml}
    </images>
  </property>
</root>"""


def generate_openimmo_xml(listing: dict[str, Any]) -> str:
    esc = saxutils.escape
    texts = listing.get("texts") or {}
    de_block = texts.get("de") or texts.get("en") or {}
    specs = listing.get("specs") or {}
    area = next((str(v) for k, v in specs.items() if "площад" in k.lower() or "area" in k.lower()), "90")
    rooms = next((str(v) for k, v in specs.items() if "спальн" in k.lower() or "bed" in k.lower()), "3")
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
        <land iso_land="ESP"/>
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
            "Площадка",
            "Страна",
            "Тип",
            "URL подачи",
            "Условия",
            "Стоимость",
            "Способ автоматизации",
            "Ограничения",
            "Замена",
            "Фактический статус",
            "ID подтверждения",
            "Ссылка / Результат",
            "Заполненные поля",
        ]
    )
    status_labels = {
        "published": "Опубликовано",
        "moderation": "На модерации",
        "owner_action": "Требуется действие владельца",
        "error": "Ошибка",
    }
    for idx, p in enumerate(portals, start=1):
        pub = pubs_by_portal.get(p["id"]) or {}
        st = status_labels.get(pub.get("status", ""), "Ожидает")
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
                p.get("replacement_name") or "Не требуется",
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
    return f'''"""
VerdeList AI — Standalone Single-Window Chrome CDP Playwright Script
Portal: {safe_name} ({safe_url})
"""
import asyncio
from playwright.async_api import async_playwright

CDP_URL = "http://127.0.0.1:9222"
TARGET_URL = {json.dumps(portal["submit_url"])}
FIELD_MAPPING = {json.dumps(fm, ensure_ascii=False, indent=2)}
LISTING = {json.dumps({k: v for k, v in listing.items() if k != "photos"}, ensure_ascii=False, indent=2)}

async def run():
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(CDP_URL)
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()
            own_browser = False
        except Exception:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()
            own_browser = True

        await page.goto(TARGET_URL, wait_until="domcontentloaded")
        print("Opened:", page.url, "| Category:", FIELD_MAPPING.get("category_path"))
        # Fill mapped fields when selectors exist on page
        title_val = (LISTING.get("texts") or {{}}).get({json.dumps(portal.get("lang", "es"))}, {{}}).get("title", LISTING["name"])
        for sel_key, val in [("title_field", title_val), ("price_field", str(LISTING["price"]))]:
            sel = FIELD_MAPPING.get(sel_key, "")
            if sel and not sel.startswith("<") and await page.locator(sel).count() > 0:
                await page.locator(sel).first.fill(val)
        if own_browser:
            await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
'''
