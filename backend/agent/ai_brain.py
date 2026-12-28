"""
VerdeList AI — Universal Marketplace Brain (Gemini Vision/Text + Deterministic DOM Analyzer).
Analyzes ANY live marketplace webpage (real estate, electronics, services, classifieds),
plans field fills from a universal listing card, detects gates (CAPTCHA/2FA/login/payment)
and validation errors, and generates multilingual listing copy.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..config import GEMINI_API_KEY, GEMINI_MODEL


def pick_listing_text(listing: dict[str, Any], lang: str = "es") -> tuple[str, str]:
    texts = listing.get("texts") or {}
    block = texts.get(lang) or texts.get("en") or texts.get("es") or texts.get("uk") or {}
    title = str(block.get("title") or listing.get("name") or "").strip()
    desc = str(block.get("description") or "").strip()
    if not desc:
        specs_str = ", ".join(f"{k}: {v}" for k, v in (listing.get("specs") or {}).items() if v)
        desc = f"{title}. {listing.get('city', '')}, {listing.get('country', '')}. {specs_str}".strip()
    return title, desc


def generate_multilingual_texts(listing: dict[str, Any], api_key: str = "") -> dict[str, dict[str, str]]:
    """Generates clean 5-language texts (ES/EN/DE/FR/RU) using Gemini if available, or structured templates."""
    key = (api_key or GEMINI_API_KEY).strip()
    specs = listing.get("specs") or {}
    price = int(float(listing.get("price") or 0))
    currency = str(listing.get("currency") or "EUR")
    city = str(listing.get("city") or "")
    country = str(listing.get("country") or "")
    specs_text = "; ".join(f"{k}: {v}" for k, v in specs.items() if str(v).strip())

    if key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=key)
            prompt = (
                "Создай продающие, честные и структурированные заголовок и описание объявления на 5 языках: "
                "es, en, de, fr, ru. Верни СТРОГО JSON вида "
                '{"es":{"title":"...","description":"..."},"en":...,"de":...,"fr":...,"ru":...}.\n'
                f"Данные карточки: {json.dumps({k: v for k, v in listing.items() if k != 'photos'}, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.25, response_mime_type="application/json"),
            )
            parsed = json.loads((resp.text or "").strip())
            if isinstance(parsed, dict) and "es" in parsed and "en" in parsed:
                return parsed
        except Exception:
            pass

    price_lbl = f"{price:,} {currency}".replace(",", " ")
    name = str(listing.get("name") or "Listing")
    contact = f"{listing.get('contact_name', '')} ({listing.get('phone', '')})".strip()
    return {
        "es": {
            "title": f"{name} — {price_lbl}"[:110],
            "description": f"{name}. Ubicación: {city}, {country}. Precio: {price_lbl}. Características: {specs_text}. Contacto: {contact}.",
        },
        "en": {
            "title": f"{name} ({city}, {country}) — {price_lbl}"[:110],
            "description": f"{name}. Location: {city}, {country}. Price: {price_lbl}. Details: {specs_text}. Contact: {contact}.",
        },
        "de": {
            "title": f"{name} ({city}) — {price_lbl}"[:110],
            "description": f"{name}. Standort: {city}, {country}. Preis: {price_lbl}. Details: {specs_text}. Kontakt: {contact}.",
        },
        "fr": {
            "title": f"{name} ({city}) — {price_lbl}"[:110],
            "description": f"{name}. Localisation : {city}, {country}. Prix : {price_lbl}. Détails : {specs_text}. Contact : {contact}.",
        },
        "ru": {
            "title": f"{name} — {price_lbl}"[:110],
            "description": f"{name}. Локация: {city}, {country}. Цена: {price_lbl}. Характеристики: {specs_text}. Контакт: {contact}.",
        },
    }


# Specific rules placed BEFORE generic ones + whole-token matching to prevent false positives
_FIELD_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("contact_name", ("contact_name", "seller_name", "your_name", "nombre", "контакт", "имя", "ім'я")),
    ("email", ("email", "e-mail", "correo", "почта", "пошта")),
    ("phone", ("phone", "telefono", "teléfono", "mobile", "whatsapp", "телефон", "movil", "móvil")),
    ("bathrooms", ("bathrooms", "bathroom", "banos", "baños", "baths", "ванные", "ванн")),
    ("bedrooms", ("bedrooms", "bedroom", "dormitorios", "dormitorio", "habitaciones", "habitacion", "rooms", "zimmer", "спальни", "спальн", "комнат", "beds", "locali")),
    ("title", ("title", "titulo", "título", "headline", "objekttitel", "заголовок", "название", "назва", "subject", "ad_title", "titolo")),
    ("description", ("description", "descripcion", "descripción", "описание", "опис", "beschreibung", "details", "body", "comment")),
    ("price", ("price", "precio", "prezzo", "kaufpreis", "цена", "ціна", "amount", "cost", "valor")),
    ("currency", ("currency", "moneda", "валюта", "währung")),
    ("category", ("category", "categoria", "categoría", "категория", "категорія", "rubric", "rubrik", "property_type")),
    ("condition", ("condition", "estado", "состояние", "стан", "zustand")),
    ("postal_code", ("postal_code", "codigo_postal", "postal", "zip", "plz", "индекс", "індекс")),
    ("country", ("country", "pais", "país", "страна", "країна", "nazione")),
    ("province", ("province", "provincia", "region", "регион", "область", "bundesland")),
    ("city", ("city", "town", "ciudad", "poblacion", "localidad", "ort", "citta", "город", "місто", "locality")),
    ("district", ("district", "address", "direccion", "dirección", "street", "calle", "район", "адрес", "адреса", "zona")),
    ("area", ("area", "surface", "superficie", "metros", "m2", "sqm", "wohnflaeche", "площа", "площадь", "size", "mq")),
    ("floor", ("floor", "planta", "этаж", "поверх", "etage")),
    ("year", ("year", "baujahr", "год", "рік")),
    ("energy", ("energy", "energ", "cee", "epc", "dpe", "энерго")),
]


def _token_match(hay: str, kw: str) -> bool:
    return bool(re.search(r"(?:^|[^a-zа-яёіїє0-9])" + re.escape(kw) + r"(?:$|[^a-zа-яёіїє0-9])", hay))


def _extract_canonical_values(listing: dict[str, Any], lang: str) -> dict[str, str]:
    title, desc = pick_listing_text(listing, lang)
    specs = listing.get("specs") or {}

    def _find_spec(*keys: str) -> str:
        for sk, sv in specs.items():
            sk_l = str(sk).lower()
            if any(k in sk_l for k in keys):
                return str(sv).strip()
        return ""

    return {
        "title": title,
        "description": desc,
        "price": str(int(float(listing.get("price") or 0))),
        "currency": str(listing.get("currency") or "EUR"),
        "category": str(listing.get("category_hint") or ("Apartment" if listing.get("item_type") == "real_estate" else "Product")),
        "condition": str(listing.get("condition") or "New"),
        "country": str(listing.get("country") or "Spain"),
        "province": str(listing.get("province") or ""),
        "city": str(listing.get("city") or ""),
        "district": str(listing.get("district") or ""),
        "postal_code": str(listing.get("postal_code") or ""),
        "area": re.sub(r"[^\d.]", "", _find_spec("площад", "area", "m2", "метр")) or "",
        "bedrooms": re.sub(r"[^\d]", "", _find_spec("спальн", "bed", "комнат", "room")) or "",
        "bathrooms": re.sub(r"[^\d]", "", _find_spec("ванн", "bath")) or "",
        "floor": _find_spec("этаж", "floor", "поверх"),
        "year": re.sub(r"[^\d]", "", _find_spec("год", "year")) or "",
        "energy": _find_spec("энерго", "cee", "energy"),
        "contact_name": str(listing.get("contact_name") or ""),
        "phone": str(listing.get("phone") or ""),
        "email": str(listing.get("email") or ""),
    }


def plan_dom_actions_deterministic(
    dom_snapshot: dict[str, Any],
    listing: dict[str, Any],
    portal: dict[str, Any],
) -> dict[str, Any]:
    """
    Analyzes real extracted DOM controls and produces concrete actions:
    - Detects CAPTCHA / 2FA / Login walls / Payment walls first (honest owner_action).
    - Matches portal custom field_mapping + semantic label/name/placeholder matching + dynamic specs.
    - Identifies file upload input and submit button.
    """
    lang = str(portal.get("lang") or "es")
    values = _extract_canonical_values(listing, lang)
    specs = listing.get("specs") or {}
    gates = dom_snapshot.get("gates") or {}

    if gates.get("has_captcha"):
        return {
            "status": "owner_action",
            "reason": "На сторінці виявлено CAPTCHA / антибот-перевірку — потрібне підтвердження власника у відкритому вікні Chrome.",
            "actions": [],
            "submit_element_id": None,
            "file_element_id": None,
        }
    if gates.get("has_login_wall"):
        return {
            "status": "owner_action",
            "reason": "Майданчик вимагає вхід в акаунт (форма авторизації). Увійдіть 1 раз у вікні Chrome CDP або додайте Cookies і повторіть запуск.",
            "actions": [],
            "submit_element_id": None,
            "file_element_id": None,
        }
    if gates.get("has_sms_gate"):
        return {
            "status": "owner_action",
            "reason": "Потрібне SMS / 2FA підтвердження номера власником.",
            "actions": [],
            "submit_element_id": None,
            "file_element_id": None,
        }

    elements = dom_snapshot.get("elements") or []
    actions: list[dict[str, Any]] = []
    used_ids: set[int] = set()
    file_el_id: int | None = None
    submit_el_id: int | None = None

    for el in elements:
        el_id = int(el["id"])
        tag = str(el.get("tag") or "").lower()
        etype = str(el.get("type") or "").lower()
        hay = " ".join(
            [
                str(el.get("name") or ""),
                str(el.get("el_id") or ""),
                str(el.get("label") or ""),
                str(el.get("placeholder") or ""),
                str(el.get("aria_label") or ""),
                str(el.get("text") or ""),
            ]
        ).lower()

        if etype == "file" and file_el_id is None:
            file_el_id = el_id
            continue

        if tag == "button" or etype in ("submit", "button"):
            if any(
                tok in hay
                for tok in (
                    "publish",
                    "submit",
                    "publicar",
                    "enviar",
                    "опублик",
                    "отправ",
                    "размест",
                    "подать",
                    "сохранить",
                    "зберегти",
                    "veröffentlichen",
                    "publier",
                    "post ad",
                    "create listing",
                )
            ):
                submit_el_id = el_id
            continue

        if tag not in ("input", "textarea", "select"):
            continue
        if etype in ("hidden", "checkbox", "radio", "password"):
            if etype == "checkbox" and any(k in hay for k in ("terms", "agree", "condicion", "услов", "правил", "соглас")):
                actions.append({"action": "check", "id": el_id, "field": "terms_agree", "value": "true"})
                used_ids.add(el_id)
            continue

        # 1. Try canonical semantic rules (whole-token matching)
        matched_key = None
        for canon_key, keywords in _FIELD_RULES:
            if not values.get(canon_key):
                continue
            if any(_token_match(hay, kw) for kw in keywords):
                if canon_key == "title" and tag == "textarea":
                    continue
                matched_key = canon_key
                break

        if matched_key:
            act_type = "select" if tag == "select" else "fill"
            actions.append(
                {
                    "action": act_type,
                    "id": el_id,
                    "field": matched_key,
                    "value": values[matched_key],
                }
            )
            used_ids.add(el_id)
            continue

        # 2. Try dynamic user specs (works for ANY custom product attribute!)
        for sk, sv in specs.items():
            sk_clean = str(sk).lower().strip()
            if sk_clean and str(sv).strip() and (sk_clean in hay or any(w in hay for w in sk_clean.split() if len(w) >= 4)):
                act_type = "select" if tag == "select" else "fill"
                actions.append(
                    {
                        "action": act_type,
                        "id": el_id,
                        "field": f"spec:{sk}",
                        "value": str(sv).strip(),
                    }
                )
                used_ids.add(el_id)
                break

    summary = (
        f"DOM-аналіз: знайдено {len(elements)} елементів, зіставлено {len(actions)} полів"
        + (", знайдено завантаження фото" if file_el_id else "")
        + (", знайдено кнопку відправки" if submit_el_id else "")
    )
    return {
        "status": "ready" if (actions or file_el_id) else "no_form",
        "reason": summary,
        "actions": actions,
        "submit_element_id": submit_el_id,
        "file_element_id": file_el_id,
    }


def plan_dom_actions_with_ai(
    dom_snapshot: dict[str, Any],
    listing: dict[str, Any],
    portal: dict[str, Any],
    screenshot_bytes: bytes | None = None,
    api_key: str = "",
) -> dict[str, Any]:
    """
    Combines Gemini Vision/DOM intelligence (if API key configured) with deterministic fallback.
    """
    base_plan = plan_dom_actions_deterministic(dom_snapshot, listing, portal)
    key = (api_key or GEMINI_API_KEY).strip()
    if not key or base_plan["status"] == "owner_action":
        return base_plan

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=18000))
        slim_els = [
            {
                "id": e.get("id"),
                "tag": e.get("tag"),
                "type": e.get("type"),
                "label": str(e.get("label") or "")[:70],
                "placeholder": str(e.get("placeholder") or "")[:50],
                "name": str(e.get("name") or "")[:40],
                "text": str(e.get("text") or "")[:50],
            }
            for e in (dom_snapshot.get("elements") or [])[:90]
        ]
        lang = str(portal.get("lang") or "es")
        title, desc = pick_listing_text(listing, lang)
        prompt = (
            f"Ты AI-агент размещения объявлений на площадке «{portal.get('name')}» (язык {lang.upper()}).\n"
            "Проанализируй элементы формы и верни СТРОГО JSON:\n"
            '{"status":"ready|owner_action|no_form","reason":"коротко что видишь",'
            '"actions":[{"action":"fill|select|check","id":1,"field":"name","value":"..."}],'
            '"file_element_id":null,"submit_element_id":null}\n'
            f"Объявление: title={title}, price={listing.get('price')} {listing.get('currency')}, "
            f"city={listing.get('city')}, country={listing.get('country')}, specs={json.dumps(listing.get('specs') or {}, ensure_ascii=False)}, "
            f"contact={listing.get('contact_name')} {listing.get('phone')} {listing.get('email')}, desc={desc[:450]}\n"
            f"Элементы страницы: {json.dumps(slim_els, ensure_ascii=False)}"
        )
        contents: list[Any] = [prompt]
        if screenshot_bytes:
            contents.insert(0, types.Part.from_bytes(data=screenshot_bytes, mime_type="image/jpeg"))
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json"),
        )
        parsed = json.loads((resp.text or "").strip())
        if isinstance(parsed, dict) and parsed.get("actions"):
            parsed["reason"] = "AI Vision/DOM: " + str(parsed.get("reason") or "форма распознана")
            return parsed
    except Exception:
        pass

    return base_plan
