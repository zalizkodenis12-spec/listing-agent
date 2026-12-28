"""
VerdeList AI — Universal URL Listing Importer.
Takes ANY public listing URL (Spanish real estate portals like pisos.com / green-acres.es,
or any European marketplace/e-commerce listing), extracts title, price, location, specs,
and downloads up to 6 real high-resolution photographs directly to the server.
"""
from __future__ import annotations

import asyncio
import html as html_mod
import json
import re
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from ..config import GEMINI_API_KEY, GEMINI_MODEL
from .photo_fetcher import download_real_photos, validate_public_http_url
from .real_property_fetcher import BROWSER_HEADERS, parse_pisos_detail_html

_BAD_IMG_WORDS = (
    "logo", "icon", "avatar", "sprite", "favicon", "badge", "flag",
    "pixel", "spacer", "placeholder", "no-photo", "nophoto", "banner",
    "tracking", "analytics", "1x1", "blank", "loader", "spinner",
)


def _strip_html(raw: str) -> str:
    txt = re.sub(r"<(script|style|noscript|svg)[^>]*>[\s\S]*?</\1>", " ", raw or "", flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", html_mod.unescape(txt)).strip()


def _extract_meta(page_html: str, prop_or_name: str) -> list[str]:
    found: list[str] = []
    pat = rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop_or_name)}["\'][^>]+content=["\']([^"\']+)["\']'
    for m in re.finditer(pat, page_html, re.I):
        found.append(html_mod.unescape(m.group(1)).strip())
    pat_rev = rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(prop_or_name)}["\']'
    for m in re.finditer(pat_rev, page_html, re.I):
        val = html_mod.unescape(m.group(1)).strip()
        if val not in found:
            found.append(val)
    return found


def _extract_json_ld_objects(page_html: str) -> list[dict[str, Any]]:
    objs: list[dict[str, Any]] = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>([\s\S]*?)</script>', page_html, re.I):
        raw = m.group(1).strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue
        stack = parsed if isinstance(parsed, list) else [parsed]
        while stack:
            cur = stack.pop(0)
            if isinstance(cur, dict):
                if "@graph" in cur and isinstance(cur["@graph"], list):
                    stack.extend(cur["@graph"])
                objs.append(cur)
            elif isinstance(cur, list):
                stack.extend(cur)
    return objs


def _extract_price_and_currency(text: str) -> tuple[float, str]:
    patterns = [
        (r"([\d\s.,]{3,12})\s*(€|EUR)", "EUR"),
        (r"(€|EUR)\s*([\d\s.,]{3,12})", "EUR"),
        (r"([\d\s.,]{3,12})\s*(\$|USD)", "USD"),
        (r"(\$|USD)\s*([\d\s.,]{3,12})", "USD"),
        (r"([\d\s.,]{3,12})\s*(£|GBP)", "GBP"),
        (r"(£|GBP)\s*([\d\s.,]{3,12})", "GBP"),
        (r"([\d\s.,]{3,12})\s*(zł|PLN)", "PLN"),
        (r"([\d\s.,]{3,12})\s*(₴|грн|UAH)", "UAH"),
    ]
    for pat, curr in patterns:
        m = re.search(pat, text, re.I)
        if m:
            num_str = m.group(1) if any(ch.isdigit() for ch in m.group(1)) else m.group(2)
            # Handle EU thousands dots (e.g., 475.000 -> 475000) vs decimals (199.99)
            cleaned = num_str.replace(" ", "").strip(".,")
            if re.match(r"^\d{1,3}(\.\d{3})+$", cleaned):
                cleaned = cleaned.replace(".", "")
            elif re.match(r"^\d{1,3}(,\d{3})+$", cleaned):
                cleaned = cleaned.replace(",", "")
            else:
                cleaned = cleaned.replace(",", ".")
            try:
                val = float(cleaned)
                if val > 0:
                    return val, curr
            except ValueError:
                continue
    return 0.0, "EUR"


def _collect_image_candidates(page_html: str, final_url: str, ld_objs: list[dict[str, Any]]) -> list[str]:
    urls: list[str] = []

    def _add(u: Any) -> None:
        if isinstance(u, list):
            for x in u:
                _add(x)
            return
        if isinstance(u, dict):
            _add(u.get("url") or u.get("contentUrl"))
            return
        s = str(u or "").strip()
        if not s or s.startswith("data:"):
            return
        full = urljoin(final_url, html_mod.unescape(s))
        low = full.lower()
        if not low.startswith("http"):
            return
        if low.endswith((".svg", ".gif", ".ico")):
            return
        if any(w in low for w in _BAD_IMG_WORDS):
            return
        if full not in urls:
            urls.append(full)

    # 1. JSON-LD images (highest signal)
    for obj in ld_objs:
        _add(obj.get("image"))
        _add(obj.get("photo"))

    # 2. OpenGraph / Twitter images
    for u in _extract_meta(page_html, "og:image") + _extract_meta(page_html, "twitter:image"):
        _add(u)

    # 3. Gallery <img> src / data-src / srcset
    for m in re.finditer(r'<img\b[^>]+>', page_html, re.I):
        tag = m.group(0)
        for attr in ("data-original", "data-lazy-src", "data-src", "src"):
            ma = re.search(rf'\b{attr}=["\']([^"\']+)["\']', tag, re.I)
            if ma:
                _add(ma.group(1))
        ms = re.search(r'\bsrcset=["\']([^"\']+)["\']', tag, re.I)
        if ms:
            parts = [p.strip().split()[0] for p in ms.group(1).split(",") if p.strip()]
            if parts:
                _add(parts[-1])

    return urls[:20]


def _enrich_with_gemini_sync(
    *,
    url: str,
    extracted: dict[str, Any],
    visible_text: str,
    api_key: str,
) -> dict[str, Any] | None:
    key = (api_key or GEMINI_API_KEY).strip()
    if not key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=15000))
        prompt = (
            "Витягни структуровані дані оголошення зі сторінки для картки товару/нерухомості.\n"
            "Поверни СУВОРО JSON без смайликів:\n"
            '{"item_type":"real_estate|product|service|auto","name":"...","price":0,"currency":"EUR|USD|PLN|UAH|GBP",'
            '"country":"...","city":"...","province":"...","district":"...","postal_code":"...",'
            '"condition":"...","category_hint":"...","specs":{"Ключ українською":"Значення"}}\n'
            f"URL: {url}\nПопередньо знайдено: {json.dumps(extracted, ensure_ascii=False)}\n"
            f"Текст сторінки: {visible_text[:4500]}"
        )
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json"),
        )
        parsed = json.loads((resp.text or "").strip())
        if isinstance(parsed, dict) and parsed.get("name"):
            return parsed
    except Exception:
        pass
    return None


async def import_listing_from_url(
    url: str,
    *,
    max_photos: int = 6,
    api_key: str = "",
) -> dict[str, Any]:
    """
    Fetches ANY public listing URL, parses metadata + real photos, and returns a ready listing dict.
    """
    safe_url = validate_public_http_url(url)
    max_photos = max(1, min(int(max_photos or 6), 10))

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=BROWSER_HEADERS, max_redirects=5) as client:
        resp = await client.get(safe_url)
        if resp.status_code in (401, 403, 429):
            raise ValueError(
                f"Сайт заблокував автоматичне завантаження (HTTP {resp.status_code} — Cloudflare/антибот). "
                "Спробуйте посилання з pisos.com, green-acres.es або інший відкритий сайт."
            )
        if resp.status_code >= 400:
            raise ValueError(f"Сторінка недоступна (HTTP {resp.status_code}). Перевірте посилання.")
        page_html = resp.text[:3_000_000]
        final_url = str(resp.url)

    domain = (urlparse(final_url).hostname or "").lower()
    ts = int(time.time() * 1000)
    slug = re.sub(r"[^a-z0-9]+", "-", domain.replace("www.", "")).strip("-")[:18] or "url"
    item_id = f"item-imp-{slug}-{ts % 1000000}"
    method = "json_ld+og"

    # Fast-path 1: pisos.com
    if "pisos.com" in domain:
        method = "pisos"
        p = parse_pisos_detail_html(page_html, final_url, fallback_city="Spain", fallback_province="Spain", fallback_postal="")
        photo_pairs = [(u, f"pisos_{i:02d}") for i, u in enumerate(p["photo_urls"][:10], start=1)]
        photos = await download_real_photos(photo_pairs, item_id=item_id, referer="https://www.pisos.com/", max_photos=max_photos)
        listing = {
            "id": item_id,
            "item_type": "real_estate",
            "name": p["title"][:120],
            "price": p["price"],
            "currency": "EUR",
            "country": "Spain",
            "city": p["city"] if p["city"] != "Spain" else (p["district"].split("(")[0].strip() or "Spain"),
            "province": p["province"],
            "district": p["district"],
            "postal_code": p["postal_code"],
            "category_hint": "Viviendas > Pisos en venta / Apartments for Sale",
            "condition": "Готова до заселення",
            "specs": {
                "Площа (м²)": str(p["area"]),
                "Спальні": str(p["beds"]),
                "Ванні": str(p["baths"]),
                "Поверх": p["floor"],
                "Портал-джерело": "Pisos.com",
                "Джерело (URL)": final_url,
            },
            "contact_name": "Власник / Імпорт",
            "seller_type": "private",
            "phone": "+34 600 000 000",
            "email": "owner@example.com",
            "paid_approved": False,
            "paid_budget_eur": 0,
            "photos": photos,
            "texts": {},
            "_raw_desc": p["raw_desc"],
            "_extraction_method": method,
            "_imported_from": final_url,
        }
        return listing

    # Generic Multi-Stage Extractor (JSON-LD + OpenGraph + DOM + Optional Gemini)
    ld_objs = _extract_json_ld_objects(page_html)
    og_title = (_extract_meta(page_html, "og:title") or [""])[0]
    og_desc = (_extract_meta(page_html, "og:description") or _extract_meta(page_html, "description") or [""])[0]
    m_h1 = re.search(r"<h1[^>]*>([\s\S]{3,220}?)</h1>", page_html, re.I)
    h1_txt = _strip_html(m_h1.group(1)) if m_h1 else ""
    m_title = re.search(r"<title[^>]*>([\s\S]{2,200}?)</title>", page_html, re.I)
    page_title = _strip_html(m_title.group(1)) if m_title else ""

    title = h1_txt or og_title or page_title or f"Імпорт з {domain}"
    price = 0.0
    currency = "EUR"
    city = ""
    province = ""
    district = ""
    postal_code = ""
    country = "Spain" if domain.endswith(".es") else "Europe"
    specs: dict[str, str] = {}
    item_type = "product"

    for obj in ld_objs:
        otype = str(obj.get("@type") or "").lower()
        if any(k in otype for k in ("residence", "apartment", "house", "realestate")):
            item_type = "real_estate"
        if obj.get("name") and len(str(obj["name"])) > 4:
            title = str(obj["name"]).strip()
        if obj.get("description") and not og_desc:
            og_desc = _strip_html(str(obj["description"]))
        offers = obj.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict):
            try:
                p_val = float(str(offers.get("price") or offers.get("lowPrice") or 0).replace(",", "."))
                if p_val > 0:
                    price = p_val
            except ValueError:
                pass
            if offers.get("priceCurrency"):
                currency = str(offers["priceCurrency"]).upper()[:4]
        addr = obj.get("address")
        if isinstance(addr, dict):
            city = str(addr.get("addressLocality") or city).strip()
            province = str(addr.get("addressRegion") or province).strip()
            district = str(addr.get("streetAddress") or district).strip()
            postal_code = str(addr.get("postalCode") or postal_code).strip()
            if addr.get("addressCountry"):
                country = str(addr["addressCountry"]).strip()
        if isinstance(obj.get("floorSize"), dict) and obj["floorSize"].get("value"):
            specs["Площа (м²)"] = str(obj["floorSize"]["value"])
        if obj.get("numberOfBedrooms") or obj.get("numberOfRooms"):
            specs["Спальні"] = str(obj.get("numberOfBedrooms") or obj.get("numberOfRooms"))
        if obj.get("numberOfBathroomsTotal"):
            specs["Ванні"] = str(obj["numberOfBathroomsTotal"])
        if isinstance(obj.get("brand"), dict) and obj["brand"].get("name"):
            specs["Бренд"] = str(obj["brand"]["name"])

    if not price:
        p_meta = (_extract_meta(page_html, "product:price:amount") or [""])[0]
        c_meta = (_extract_meta(page_html, "product:price:currency") or [""])[0]
        if p_meta:
            try:
                price = float(p_meta.replace(",", "."))
            except ValueError:
                pass
        if c_meta:
            currency = c_meta.upper()[:4]

    visible_text = _strip_html(page_html)
    if not price:
        price, currency = _extract_price_and_currency(f"{title} {og_title} {og_desc} {visible_text[:2000]}")

    hay_type = f"{final_url} {title} {og_desc}".lower()
    if any(w in hay_type for w in ("piso", "apartamento", "vivienda", "chalet", "ático", "apartment", "flat", "villa", "квартира", "м²", "m²", "dormitorios", "habitaciones", "bedrooms", "baños")):
        item_type = "real_estate"
        m_a = re.search(r"(\d{2,4})\s*(?:m²|m2|м²|sqm)", hay_type + " " + visible_text[:1500], re.I)
        if m_a and "Площа (м²)" not in specs:
            specs["Площа (м²)"] = m_a.group(1)
        m_b = re.search(r"(\d)\s*(?:dorm|hab|bed|спальн)", hay_type + " " + visible_text[:1500], re.I)
        if m_b and "Спальні" not in specs:
            specs["Спальні"] = m_b.group(1)
        m_ba = re.search(r"(\d)\s*(?:bañ|bath|ванн)", hay_type + " " + visible_text[:1500], re.I)
        if m_ba and "Ванні" not in specs:
            specs["Ванні"] = m_ba.group(1)

    extracted_base = {
        "item_type": item_type,
        "name": title[:120],
        "price": price,
        "currency": currency,
        "country": country,
        "city": city,
        "province": province,
        "district": district,
        "postal_code": postal_code,
        "specs": specs,
    }
    ai_enriched = await asyncio.to_thread(
        _enrich_with_gemini_sync,
        url=final_url,
        extracted=extracted_base,
        visible_text=visible_text,
        api_key=api_key,
    )
    if ai_enriched:
        method = "gemini+og"
        item_type = str(ai_enriched.get("item_type") or item_type)
        title = str(ai_enriched.get("name") or title)[:120]
        try:
            ai_p = float(ai_enriched.get("price") or 0)
            if ai_p > 0:
                price = ai_p
        except (TypeError, ValueError):
            pass
        currency = str(ai_enriched.get("currency") or currency)[:4]
        country = str(ai_enriched.get("country") or country)
        city = str(ai_enriched.get("city") or city)
        province = str(ai_enriched.get("province") or province)
        district = str(ai_enriched.get("district") or district)
        postal_code = str(ai_enriched.get("postal_code") or postal_code)
        if isinstance(ai_enriched.get("specs"), dict):
            for sk, sv in ai_enriched["specs"].items():
                if str(sk).strip() and str(sv).strip():
                    specs[str(sk).strip()] = str(sv).strip()

    specs["Портал-джерело"] = domain
    specs["Джерело (URL)"] = final_url

    img_urls = _collect_image_candidates(page_html, final_url, ld_objs)
    # Upgrade green-acres miniPhotos automatically if user pastes a green-acres URL
    upgraded_pairs: list[tuple[str, str]] = []
    for i, u in enumerate(img_urls, start=1):
        if "green-acres.com" in u and "/miniPhotos/" in u:
            upgraded_pairs.append((u.replace("/miniPhotos/", "/photos/"), f"photo_{i:02d}"))
        upgraded_pairs.append((u, f"photo_{i:02d}"))

    photos = await download_real_photos(
        upgraded_pairs,
        item_id=item_id,
        referer=f"{urlparse(final_url).scheme}://{domain}/",
        max_photos=max_photos,
    )

    return {
        "id": item_id,
        "item_type": item_type if item_type in ("real_estate", "product", "service", "auto") else "product",
        "name": title[:120],
        "price": price,
        "currency": currency if currency in ("EUR", "USD", "PLN", "UAH", "GBP") else "EUR",
        "country": country or "Europe",
        "city": city or "Alicante",
        "province": province,
        "district": district,
        "postal_code": postal_code,
        "category_hint": (
            "Viviendas > Pisos en venta / Apartments for Sale"
            if item_type == "real_estate"
            else "Marketplace > Products / General"
        ),
        "condition": "Готова до заселення" if item_type == "real_estate" else "Новий",
        "specs": specs,
        "contact_name": "Власник / Імпорт",
        "seller_type": "private",
        "phone": "+34 600 000 000",
        "email": "owner@example.com",
        "paid_approved": False,
        "paid_budget_eur": 0,
        "photos": photos,
        "texts": {},
        "_raw_desc": og_desc,
        "_extraction_method": method,
        "_imported_from": final_url,
    }
