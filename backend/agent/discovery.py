"""
VerdeList AI — Controlled Marketplace Discovery Engine.
Finds relevant marketplaces / portals for ANY product, service, or real estate across ANY countries,
respects strict exclusions (e.g. Idealista, Fotocasa), probes live reachability in parallel,
and returns candidates for explicit user approval before adding to the active registry.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from ..config import EXCLUDED_DEFAULT, GEMINI_API_KEY, GEMINI_MODEL
from ..portals_seed import DISCOVERY_CATALOG, INITIAL_PORTALS, REPLACEMENT_PORTALS


def _is_excluded(text: str, exclusions: list[str]) -> bool:
    low = text.lower()
    return any(ex.strip().lower() in low for ex in exclusions if ex.strip())


async def _probe_url(url: str) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(
            timeout=4.5,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"},
        ) as client:
            r = await client.get(url)
            return {"reachable": r.status_code < 500, "http_status": r.status_code}
    except Exception:
        return {"reachable": False, "http_status": 0}


def _run_gemini_discovery_sync(query: str, countries: str, exclusions: list[str], api_key: str) -> list[dict[str, Any]]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000))
    prompt = (
        f"Підбери 6 реальних легальних майданчиків/маркетплейсів/сайтів оголошень для запиту: «{query}», "
        f"країни: «{countries}». СУВОРО ВИКЛЮЧИ: {', '.join(exclusions)}.\n"
        "Поверни суворо JSON масив об'єктів українською: "
        '[{"name":"...","country":"...","category":"...","submit_url":"https://...","terms":"...","cost":"...","is_paid":false,"method":"Playwright Form","lang":"en","limitation":"..."}]'
    )
    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.2, response_mime_type="application/json"),
    )
    parsed = json.loads((resp.text or "[]").strip())
    return parsed if isinstance(parsed, list) else []


async def discover_marketplaces(
    *,
    query: str,
    countries: str = "Europe",
    exclusions_csv: str = "idealista,fotocasa",
    existing_ids: set[str] | None = None,
    probe_live: bool = False,
    api_key: str = "",
) -> list[dict[str, Any]]:
    exclusions = list(EXCLUDED_DEFAULT) + [x.strip() for x in exclusions_csv.split(",") if x.strip()]
    existing = existing_ids or set()
    q_low = (query + " " + countries).lower()

    pool: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # 1. Search curated global/EU catalog + replacement pool
    all_known = list(DISCOVERY_CATALOG) + list(REPLACEMENT_PORTALS.values()) + list(INITIAL_PORTALS)
    for item in all_known:
        if item["id"] in existing:
            continue
        if _is_excluded(item["name"] + " " + item["submit_url"], exclusions):
            continue
        hay = f"{item['name']} {item['country']} {item['category']} {item.get('niche', '')} {item.get('terms', '')}".lower()
        score = 0
        if any(w in q_low for w in ("квартир", "нерухом", "недвиж", "будинок", "дом", "apartment", "real estate", "spain", "іспан", "испан", "piso")):
            if item.get("niche") in ("real_estate", "universal"):
                score += 3
        if any(w in q_low for w in ("товар", "nfc", "візитк", "визитк", "телефон", "електрон", "электрон", "одяг", "одежд", "product", "shop", "маркетплейс", "послуг", "услуг")):
            if item.get("niche") in ("product", "universal"):
                score += 4
        for token in re.findall(r"[a-zа-яёіїєґ0-9]{3,}", q_low):
            if token in hay:
                score += 2
        if score > 0 or len(pool) < 8:
            c = dict(item)
            c["match_score"] = max(score, 1)
            c["source"] = "Каталог ЄС / Світ"
            seen_urls.add(c["submit_url"])
            pool.append(c)

    # 2. Optional Gemini AI Discovery (offloaded to thread so asyncio loop stays responsive)
    key = (api_key or GEMINI_API_KEY).strip()
    if key and query.strip():
        try:
            ai_items = await asyncio.to_thread(_run_gemini_discovery_sync, query, countries, exclusions, key)
            for idx, ai_p in enumerate(ai_items[:6]):
                url = str(ai_p.get("submit_url") or "").strip()
                name = str(ai_p.get("name") or "").strip()
                if not name or not url.startswith("http") or url in seen_urls:
                    continue
                if _is_excluded(name + " " + url, exclusions):
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or f"ai-{idx}"
                pool.insert(
                    0,
                    {
                        "id": f"ai-{slug}",
                        "name": name,
                        "country": str(ai_p.get("country") or countries),
                        "region_group": str(ai_p.get("country") or "Європа"),
                        "niche": "universal",
                        "category": str(ai_p.get("category") or "Маркетплейс"),
                        "submit_url": url,
                        "terms": str(ai_p.get("terms") or "Підібрано AI Discovery"),
                        "cost": str(ai_p.get("cost") or "Уточнити на сайті"),
                        "is_paid": bool(ai_p.get("is_paid", False)),
                        "estimated_cost_eur": 25 if ai_p.get("is_paid") else 0,
                        "method": str(ai_p.get("method") or "Playwright Form"),
                        "lang": str(ai_p.get("lang") or "en")[:2],
                        "limitation": str(ai_p.get("limitation") or "Потрібна первинна авторизація"),
                        "match_score": 10,
                        "source": "AI Discovery (Gemini)",
                        "field_mapping": {"max_photos": 15},
                    },
                )
                seen_urls.add(url)
        except Exception:
            pass

    pool.sort(key=lambda x: x.get("match_score", 0), reverse=True)
    top = pool[:12]

    if probe_live:
        probes = await asyncio.gather(*[_probe_url(item["submit_url"]) for item in top[:6]])
        for item, probe in zip(top[:6], probes):
            item["reachable"] = probe["reachable"]
            item["http_status"] = probe["http_status"]

    return top
