"""
VerdeList AI — Universal Marketplace Brain (Gemini Vision/Text + Deterministic DOM Analyzer).
Analyzes ANY live marketplace webpage (real estate, electronics, services, classifieds),
matches custom portal field_mapping + semantic rules + dynamic Ukrainian/EU specs,
detects gates (CAPTCHA/2FA/login/payment) honestly, and plans concrete form actions.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..config import GEMINI_API_KEY, GEMINI_MODEL


def pick_listing_text(listing: dict[str, Any], lang: str = "es") -> tuple[str, str]:
    texts = listing.get("texts") or {}
    if lang == "ru":
        block = texts.get("ru") or texts.get("uk") or texts.get("en") or texts.get("es") or {}
    else:
        block = texts.get(lang) or texts.get("en") or texts.get("es") or texts.get("uk") or {}
    title = str(block.get("title") or listing.get("name") or "").strip()
    desc = str(block.get("description") or "").strip()
    if not desc:
        specs_str = ", ".join(f"{k}: {v}" for k, v in (listing.get("specs") or {}).items() if v)
        desc = f"{title}. {listing.get('city', '')}, {listing.get('country', '')}. {specs_str}".strip()
    return title, desc


# Specific rules placed BEFORE generic ones + whole-token matching to prevent false positives
_FIELD_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("contact_name", ("contact_name", "seller_name", "your_name", "nombre", "контакт", "имя", "ім'я", "власник")),
    ("email", ("email", "e-mail", "correo", "почта", "пошта")),
    ("phone", ("phone", "telefono", "teléfono", "mobile", "whatsapp", "телефон", "movil", "móvil")),
    ("bathrooms", ("bathrooms", "bathroom", "banos", "baños", "baths", "ванные", "ванн")),
    ("bedrooms", ("bedrooms", "bedroom", "dormitorios", "dormitorio", "habitaciones", "habitacion", "rooms", "zimmer", "спальни", "спальн", "комнат", "кімнат", "beds", "locali")),
    ("title", ("title", "titulo", "título", "headline", "objekttitel", "заголовок", "название", "назва", "subject", "ad_title", "titolo")),
    ("description", ("description", "descripcion", "descripción", "описание", "опис", "beschreibung", "details", "body", "comment")),
    ("price", ("price", "precio", "prezzo", "kaufpreis", "цена", "ціна", "amount", "cost", "valor")),
    ("currency", ("currency", "moneda", "валюта", "währung")),
    ("category", ("category", "categoria", "categoría", "категория", "категорія", "rubric", "rubrik", "property_type")),
    ("condition", ("condition", "estado", "состояние", "стан", "zustand")),
    ("postal_code", ("postal_code", "codigo_postal", "postal", "zip", "plz", "индекс", "індекс")),
    ("country", ("country", "pais", "país", "страна", "країна", "nazione")),
    ("province", ("province", "provincia", "region", "регион", "регіон", "область", "bundesland")),
    ("city", ("city", "town", "ciudad", "poblacion", "localidad", "ort", "citta", "город", "місто", "locality")),
    ("district", ("district", "address", "direccion", "dirección", "street", "calle", "район", "адрес", "адреса", "zona")),
    ("area", ("area", "surface", "superficie", "metros", "m2", "sqm", "wohnflaeche", "площа", "площадь", "size", "mq")),
    ("floor", ("floor", "planta", "этаж", "поверх", "etage")),
    ("year", ("year", "baujahr", "год", "рік")),
    ("energy", ("energy", "energ", "cee", "epc", "dpe", "энерго", "енерго")),
]

# Cross-language synonyms for dynamic user specs (Ukrainian <-> Russian <-> English <-> Spanish)
_SPEC_SYNONYMS: dict[str, tuple[str, ...]] = {
    "матеріал": ("material", "материал", "матеріал"),
    "материал": ("material", "материал", "матеріал"),
    "бренд": ("brand", "marca", "бренд"),
    "колір": ("color", "colour", "цвет", "колір"),
    "гарантія": ("warranty", "guarantee", "гарантия", "гарантія"),
    "доставка": ("shipping", "delivery", "envio", "доставка"),
    "стан": ("condition", "estado", "состояние", "стан"),
}

# Maps portal field_mapping JSON keys -> canonical listing value keys
_MAPPING_TO_CANON: dict[str, str] = {
    "title_field": "title",
    "price_field": "price",
    "description_field": "description",
    "desc_field": "description",
    "area_field": "area",
    "rooms_field": "bedrooms",
    "beds_field": "bedrooms",
    "baths_field": "bathrooms",
    "location_field": "city",
    "city_field": "city",
    "postal_field": "postal_code",
    "phone_field": "phone",
    "email_field": "email",
}


def _token_match(hay: str, kw: str) -> bool:
    return bool(re.search(r"(?:^|[^a-zа-яёіїєґ0-9])" + re.escape(kw) + r"(?:$|[^a-zа-яёіїєґ0-9])", hay))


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
        "condition": str(listing.get("condition") or "Новий"),
        "country": str(listing.get("country") or "Spain"),
        "province": str(listing.get("province") or ""),
        "city": str(listing.get("city") or ""),
        "district": str(listing.get("district") or ""),
        "postal_code": str(listing.get("postal_code") or ""),
        "area": re.sub(r"[^\d.]", "", _find_spec("площ", "area", "m2", "м²", "метр", "superficie")) or "",
        "bedrooms": re.sub(r"[^\d]", "", _find_spec("спальн", "bed", "кімнат", "комнат", "room", "dorm", "hab")) or "",
        "bathrooms": re.sub(r"[^\d]", "", _find_spec("ванн", "bath", "bañ")) or "",
        "floor": _find_spec("поверх", "этаж", "floor", "planta"),
        "year": re.sub(r"[^\d]", "", _find_spec("рік", "год", "year", "año", "baujahr")) or "",
        "energy": _find_spec("енерго", "энерго", "cee", "energy", "epc"),
        "contact_name": str(listing.get("contact_name") or ""),
        "phone": str(listing.get("phone") or ""),
        "email": str(listing.get("email") or ""),
    }


def _match_portal_selector_hint(el: dict[str, Any], selector: str) -> bool:
    """Checks if a portal field_mapping CSS selector hint matches an extracted DOM control."""
    sel = str(selector or "").strip()
    if not sel or sel.startswith("<") or sel.startswith("api.") or sel.startswith("rtdf."):
        return False
    el_name = str(el.get("name") or "").lower()
    el_id = str(el.get("el_id") or "").lower()
    # Check [name='foo'] or [name="foo"]
    m_name = re.search(r"name\s*=\s*['\"]?([a-zA-Z0-9_.\-\[\]]+)", sel, re.I)
    if m_name and el_name and m_name.group(1).lower() == el_name:
        return True
    # Check #id
    m_id = re.search(r"#([a-zA-Z0-9_\-]+)", sel)
    if m_id and el_id and m_id.group(1).lower() == el_id:
        return True
    return False


def plan_dom_actions_deterministic(
    dom_snapshot: dict[str, Any],
    listing: dict[str, Any],
    portal: dict[str, Any],
) -> dict[str, Any]:
    """
    Analyzes real extracted DOM controls and produces concrete actions:
    - Detects CAPTCHA / 2FA / Login walls first (honest owner_action).
    - Matches portal custom field_mapping first, then semantic rules, then dynamic specs.
    - Identifies file upload input and submit button.
    """
    lang = str(portal.get("lang") or "es")
    values = _extract_canonical_values(listing, lang)
    specs = listing.get("specs") or {}
    gates = dom_snapshot.get("gates") or {}
    field_mapping = portal.get("field_mapping") or {}

    if gates.get("has_captcha"):
        return {
            "status": "owner_action",
            "reason": "На сторінці виявлено CAPTCHA / антибот-перевірку — потрібне підтвердження власника.",
            "actions": [],
            "submit_element_id": None,
            "file_element_id": None,
        }
    if gates.get("has_login_wall"):
        return {
            "status": "owner_action",
            "reason": "Майданчик вимагає вхід в акаунт (форма авторизації). Додайте Cookies JSON у вкладці «Акаунти» або увійдіть у Chrome CDP.",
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
        # Exclude <select> concatenated option text from hay to prevent false keyword collisions
        el_text = "" if tag == "select" else str(el.get("text") or "")
        hay = " ".join(
            [
                str(el.get("name") or ""),
                str(el.get("el_id") or ""),
                str(el.get("label") or ""),
                str(el.get("placeholder") or ""),
                str(el.get("aria_label") or ""),
                el_text,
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
                    "опублік",
                    "опублик",
                    "відправ",
                    "отправ",
                    "розміст",
                    "размест",
                    "подат",
                    "подать",
                    "зберегти",
                    "сохранить",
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
            if etype == "checkbox" and any(k in hay for k in ("terms", "agree", "condicion", "умов", "услов", "правил", "погод", "соглас")):
                actions.append({"action": "check", "id": el_id, "field": "terms_agree", "value": "true"})
                used_ids.add(el_id)
            continue

        # 0. Highest priority: explicit portal field_mapping selector hints
        mapped_canon = None
        for map_key, canon_key in _MAPPING_TO_CANON.items():
            sel_hint = field_mapping.get(map_key)
            if sel_hint and values.get(canon_key) and _match_portal_selector_hint(el, str(sel_hint)):
                mapped_canon = canon_key
                break

        if mapped_canon:
            act_type = "select" if tag == "select" else "fill"
            actions.append({"action": act_type, "id": el_id, "field": mapped_canon, "value": values[mapped_canon]})
            used_ids.add(el_id)
            continue

        # 1. Canonical semantic rules (whole-token matching)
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

        # 2. Dynamic user specs (cross-language synonyms + direct token match)
        for sk, sv in specs.items():
            sk_clean = str(sk).lower().strip()
            sv_clean = str(sv).strip()
            if not sk_clean or not sv_clean:
                continue
            synonyms = list(_SPEC_SYNONYMS.get(sk_clean, ()))
            tokens = [sk_clean] + synonyms + [w for w in re.split(r"[\s/(),-]+", sk_clean) if len(w) >= 4]
            if any(tok and tok in hay for tok in tokens):
                act_type = "select" if tag == "select" else "fill"
                actions.append(
                    {
                        "action": act_type,
                        "id": el_id,
                        "field": f"spec:{sk}",
                        "value": sv_clean,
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

        valid_ids = {int(e["id"]) for e in (dom_snapshot.get("elements") or [])}
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=18000))
        slim_els = [
            {
                "id": e.get("id"),
                "tag": e.get("tag"),
                "type": e.get("type"),
                "label": str(e.get("label") or "")[:70],
                "placeholder": str(e.get("placeholder") or "")[:50],
                "name": str(e.get("name") or "")[:40],
                "text": "" if e.get("tag") == "select" else str(e.get("text") or "")[:50],
            }
            for e in (dom_snapshot.get("elements") or [])[:90]
        ]
        lang = str(portal.get("lang") or "es")
        title, desc = pick_listing_text(listing, lang)
        prompt = (
            f"Ти AI-агент розміщення оголошень на майданчику «{portal.get('name')}» (мова {lang.upper()}).\n"
            "Проаналізуй елементи форми і поверни СУВОРО JSON українською у полі reason:\n"
            '{"status":"ready|owner_action|no_form","reason":"коротко що бачиш",'
            '"actions":[{"action":"fill|select|check","id":1,"field":"name","value":"..."}],'
            '"file_element_id":null,"submit_element_id":null}\n'
            f"Оголошення: title={title}, price={listing.get('price')} {listing.get('currency')}, "
            f"city={listing.get('city')}, country={listing.get('country')}, specs={json.dumps(listing.get('specs') or {}, ensure_ascii=False)}, "
            f"contact={listing.get('contact_name')} {listing.get('phone')} {listing.get('email')}, desc={desc[:450]}\n"
            f"Елементи сторінки: {json.dumps(slim_els, ensure_ascii=False)}"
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
        if isinstance(parsed, dict):
            if parsed.get("status") == "owner_action":
                return {
                    "status": "owner_action",
                    "reason": "AI Vision/DOM: " + str(parsed.get("reason") or "потрібна дія власника"),
                    "actions": [],
                    "submit_element_id": None,
                    "file_element_id": None,
                }
            ai_actions = [
                a for a in (parsed.get("actions") or [])
                if isinstance(a, dict) and isinstance(a.get("id"), int) and a["id"] in valid_ids
            ]
            if ai_actions:
                return {
                    "status": "ready",
                    "reason": "AI Vision/DOM: " + str(parsed.get("reason") or "форму розпізнано"),
                    "actions": ai_actions,
                    "file_element_id": parsed.get("file_element_id") if parsed.get("file_element_id") in valid_ids else base_plan.get("file_element_id"),
                    "submit_element_id": parsed.get("submit_element_id") if parsed.get("submit_element_id") in valid_ids else base_plan.get("submit_element_id"),
                }
    except Exception:
        pass

    return base_plan
