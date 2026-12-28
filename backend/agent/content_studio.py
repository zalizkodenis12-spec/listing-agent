"""
VerdeList AI — AI Content Studio & реальний підбір квартир в Іспанії.
- 5 мов (UK/ES/EN/DE/FR), СУВОРО 0 смайликів/емодзі.
- Живі продаючі тексти, адаптовані під будь-який тип картки (нерухомість, товар, послуга, авто).
- Реальні квартири з живих порталів Іспанії (Green-Acres / Pisos.com) + перевірені реальні HD-фото.
"""
from __future__ import annotations

import json
import random
import re
from typing import Any

from ..config import GEMINI_API_KEY, GEMINI_MODEL
from .real_property_fetcher import fetch_live_spanish_apartment

# Strip any stray emoji / pictograph characters from AI output to enforce strict zero-emoji rule
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E0-\U0001F1FF"
    "]+",
    flags=re.UNICODE,
)


def _strip_emojis(text: str) -> str:
    return re.sub(r" {2,}", " ", _EMOJI_RE.sub("", str(text or ""))).strip()


def _extract_spec(specs: dict[str, Any], *keywords: str, default: str = "") -> str:
    for k, v in specs.items():
        kl = str(k).lower()
        if any(w in kl for w in keywords) and str(v).strip():
            return str(v).strip()
    return default


def generate_rich_multilingual_texts(listing: dict[str, Any], api_key: str = "") -> dict[str, dict[str, str]]:
    """Генерує живі продаючі оголошення без смайликів на 5 мовах: uk, es, en, de, fr."""
    key = (api_key or GEMINI_API_KEY).strip()
    if key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=20000))
            prompt = (
                "Ти сильний копірайтер із нерухомості в Іспанії та європейських маркетплейсів.\n"
                "Напиши живі, природні, продаючі заголовки та описи на 5 мовах: uk, es, en, de, fr.\n"
                "СУВОРЕ ПРАВИЛО: ЖОДНОГО СМАЙЛИКА ЧИ ЕМОДЗІ В ТЕКСТІ! Пиши як живий продавець із конкретикою, перевагами та чітким закликом до дії.\n"
                "Поверни СУВОРО JSON формату: "
                '{"uk":{"title":"...","description":"..."},"es":...,"en":...,"de":...,"fr":...}.\n'
                f"Картка: {json.dumps({k: v for k, v in listing.items() if k != 'photos' and not str(k).startswith('_')}, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.35, response_mime_type="application/json"),
            )
            parsed = json.loads((resp.text or "").strip())
            if isinstance(parsed, dict) and all(lang in parsed for lang in ("uk", "es", "en", "de", "fr")):
                cleaned: dict[str, dict[str, str]] = {}
                for lg in ("uk", "es", "en", "de", "fr"):
                    blk = parsed.get(lg) or {}
                    cleaned[lg] = {
                        "title": _strip_emojis(blk.get("title", "")),
                        "description": _strip_emojis(blk.get("description", "")),
                    }
                return cleaned
        except Exception:
            pass

    is_re = listing.get("item_type", "real_estate") == "real_estate"
    price = int(float(listing.get("price") or 0))
    currency = str(listing.get("currency") or "EUR")
    price_fmt = f"{price:,} {currency}".replace(",", " ")
    city = str(listing.get("city") or "Alicante")
    province = str(listing.get("province") or city)
    district = str(listing.get("district") or city)
    postal = str(listing.get("postal_code") or "")
    contact = str(listing.get("contact_name") or "Owner")
    phone = str(listing.get("phone") or "")
    email = str(listing.get("email") or "")
    specs = listing.get("specs") or {}

    if is_re:
        area = re.sub(r"[^\d.]", "", _extract_spec(specs, "площ", "area", "m2", "м²", default="90")) or "90"
        beds = re.sub(r"[^\d]", "", _extract_spec(specs, "спальн", "bed", "кімнат", "комнат", default="3")) or "3"
        baths = re.sub(r"[^\d]", "", _extract_spec(specs, "ванн", "bath", default="2")) or "2"
        floor_raw = _extract_spec(specs, "поверх", "этаж", "floor", default="3")
        floor_num = re.search(r"\d+", floor_raw)
        floor_n = floor_num.group(0) if floor_num else "3"
        year = re.sub(r"[^\d]", "", _extract_spec(specs, "рік", "год", "year", default="2018")) or "2018"
        energy = _extract_spec(specs, "енерго", "энерго", "cee", "energy", default="B")
        extras_uk = _extract_spec(specs, "зручн", "удобств", "feature", default="Тераса, басейн, паркінг, кондиціонер")
        try:
            ppm = f"{int(price / max(1, float(area))):,}".replace(",", " ")
        except Exception:
            ppm = "3 100"

        return {
            "uk": {
                "title": f"Світла квартира {beds} спальні ({area} м²) у {city}, {district} — {price_fmt}"[:120],
                "description": (
                    f"Продається доглянута квартира {area} м² у престижному районі {district}, {city} ({province}, індекс {postal}). "
                    f"Чудовий варіант для життя біля моря в Іспанії або стабільного орендного доходу (~6% річних у євро).\n\n"
                    f"Основні параметри:\n"
                    f"- Площа: {area} м² ({ppm} {currency}/м²)\n"
                    f"- Планування: {beds} спальні, {baths} ванні кімнати\n"
                    f"- Поверх і рік: {floor_raw}, будівля {year} р.\n"
                    f"- Енергосертифікат (CEE): клас {energy}\n"
                    f"- Переваги: {extras_uk}\n\n"
                    f"Документи повністю готові до угоди, можливий онлайн-показ по відео. "
                    f"Контакт: {contact} | Тел/WhatsApp: {phone} | {email}."
                ),
            },
            "es": {
                "title": f"Luminoso piso de {beds} dorm. ({area} m²) en {district}, {city} — {price_fmt}"[:120],
                "description": (
                    f"Excelente oportunidad de compra en {district}, {city} ({province}, CP {postal}). "
                    f"Vivienda lista para entrar a vivir o rentabilizar desde el primer día (~6% rentabilidad anual).\n\n"
                    f"Características principales:\n"
                    f"- Superficie construida: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Distribución: {beds} dormitorios amplios y {baths} baños completos\n"
                    f"- Planta / Año: Planta {floor_n}, construcción {year}\n"
                    f"- Certificado energético (CEE): {energy}\n"
                    f"- Equipamiento: terraza, climatización, edificio con ascensor y servicios cercanos\n\n"
                    f"Documentación en regla y visita flexible (presencial o videollamada). "
                    f"Contacto directo: {contact} | Tel/WhatsApp: {phone} | {email}."
                ),
            },
            "en": {
                "title": f"Move-In Ready {beds}-Bed Apartment ({area} m²) in {district}, {city}, Spain — {price_fmt}"[:120],
                "description": (
                    f"Discover this sunlit {area} sqm apartment in {district}, {city} ({province}, {postal}) — "
                    f"ideal as a Mediterranean residence, holiday home, or high-yield rental investment.\n\n"
                    f"Key Highlights:\n"
                    f"- Living space: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Layout: {beds} bright bedrooms, {baths} full bathrooms\n"
                    f"- Floor & Year: Floor {floor_n} | Built {year}\n"
                    f"- Energy Performance Certificate: Class {energy}\n"
                    f"- Features: terrace, climate control, elevator access, and convenient coastal amenities\n\n"
                    f"All legal paperwork ready for fast closing. Live video tours available for international buyers. "
                    f"Direct contact: {contact} | WhatsApp/Phone: {phone} | {email}."
                ),
            },
            "de": {
                "title": f"Sonnige {beds}-Zimmer-Wohnung ({area} m²) in {city}, Spanien ({district}) — {price_fmt}"[:120],
                "description": (
                    f"Attraktive {area} m² Eigentumswohnung in gefragter Lage von {district}, {city} ({province}, PLZ {postal}). "
                    f"Perfekt als Ferienwohnung, Altersruhesitz oder renditestarke Kapitalanlage in Spanien.\n\n"
                    f"Objektdaten auf einen Blick:\n"
                    f"- Wohnfläche: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Zimmer: {beds} Schlafzimmer, {baths} Badezimmer\n"
                    f"- Etage & Baujahr: {floor_n}. Etage | Baujahr {year}\n"
                    f"- Energieausweis: Klasse {energy}\n"
                    f"- Ausstattung: Terrasse, Klimaanlage, Aufzug und gepflegte Wohnanlage\n\n"
                    f"Online-Besichtigung jederzeit möglich. Direkter Kontakt: {contact} | Tel/WhatsApp: {phone} | {email}."
                ),
            },
            "fr": {
                "title": f"Bel appartement {beds} ch. ({area} m²) à {district}, {city}, Espagne — {price_fmt}"[:120],
                "description": (
                    f"Superbe appartement lumineux de {area} m² situé à {district}, {city} ({province}, {postal}). "
                    f"Idéal résidence secondaire au soleil ou investissement locatif rentable.\n\n"
                    f"Points forts :\n"
                    f"- Surface : {area} m² ({ppm} {currency}/m²)\n"
                    f"- Agencement : {beds} chambres, {baths} salles de bain\n"
                    f"- Étage / Année : Étage {floor_n} | Construit en {year}\n"
                    f"- DPE / Classe énergie : {energy}\n"
                    f"- Prestations : terrasse, climatisation, ascenseur et commodités à proximité\n\n"
                    f"Visite vidéo disponible. Contact direct : {contact} | Tél/WhatsApp : {phone} | {email}."
                ),
            },
        }

    name = str(listing.get("name") or "Premium Product")
    condition = str(listing.get("condition") or "Новий")
    bullets = "\n".join(
        f"- {k}: {v}"
        for k, v in specs.items()
        if str(v).strip() and "url" not in str(k).lower()
    )
    return {
        "uk": {
            "title": f"{name} ({condition}) — {price_fmt}"[:110],
            "description": f"{name} ({condition}). Локація: {city}, {listing.get('country','')}.\n\nХарактеристики:\n{bullets}\n\nЦіна: {price_fmt}. Зв'язок: {contact} | {phone} | {email}.",
        },
        "es": {
            "title": f"{name} — Envío rápido | {price_fmt}"[:110],
            "description": f"{name}. Ubicación: {city}, {listing.get('country','')}.\n\nEspecificaciones:\n{bullets}\n\nPrecio: {price_fmt}. Contacto: {contact} ({phone}).",
        },
        "en": {
            "title": f"{name} — Fast EU Delivery | {price_fmt}"[:110],
            "description": f"{name}. Shipped from {city}, {listing.get('country','')}.\n\nSpecifications:\n{bullets}\n\nPrice: {price_fmt}. Direct contact: {contact} ({phone}, {email}).",
        },
        "de": {
            "title": f"{name} — Schneller Versand | {price_fmt}"[:110],
            "description": f"{name}. Standort: {city}.\n\nDetails:\n{bullets}\n\nPreis: {price_fmt}. Kontakt: {contact} ({phone}).",
        },
        "fr": {
            "title": f"{name} — Livraison rapide | {price_fmt}"[:110],
            "description": f"{name}. Ville : {city}.\n\nCaractéristiques :\n{bullets}\n\nPrix : {price_fmt}. Contact : {contact} ({phone}).",
        },
    }


def generate_marketing_kit(listing: dict[str, Any]) -> dict[str, Any]:
    """Живі продаючі тексти без жодного смайлика, адаптовані під нерухомість, товари, послуги або авто."""
    is_re = listing.get("item_type", "real_estate") == "real_estate"
    price = f"{int(float(listing.get('price') or 0)):,} {listing.get('currency', 'EUR')}".replace(",", " ")
    city = listing.get("city", "Alicante")
    district = listing.get("district") or city
    specs = listing.get("specs") or {}
    contact = f"{listing.get('contact_name', '')} ({listing.get('phone', '')})".strip()

    if is_re:
        area = _extract_spec(specs, "площ", "area", default="92")
        beds = _extract_spec(specs, "спальн", "bed", default="3")
        extras = _extract_spec(specs, "зручн", "удобств", "feature", default="тераса, басейн, паркінг")

        whatsapp_es = (
            f"Hola, buenas tardes. Soy {listing.get('contact_name', 'propietario')}. "
            f"Tengo a la venta un piso de {beds} dormitorios y {area} m² en {district}, {city}, por {price} "
            f"({extras}). Toda la documentación está al día y lista para firma. "
            f"Si trabajan con compradores en esta zona, puedo compartir la ficha completa, fotos reales y condiciones de colaboración."
        )
        facebook_post = (
            f"Продається квартира в Іспанії — {city}, {district}.\n\n"
            f"{listing.get('name')}. Площа {area} м², {beds} спальні, ціна {price}. "
            f"З головного: {extras}. Квартира у відмінному стані, документи повністю готові до угоди без прихованих нюансів.\n\n"
            f"Можу провести живий відеопоказ у зручний час, надіслати планування та точний розрахунок витрат на оформлення. "
            f"З усіх питань пишіть в особисті повідомлення або напряму у WhatsApp: {contact}."
        )
        video_scripts = [
            {
                "title": "Ролик 1 — Короткий огляд об'єкта з реальною ціною (30 сек)",
                "hook": f"0-3 сек: Показуємо терасу/вітальню. Текст голосом: «Ось таку квартиру в {city} зараз можна забрати за {price} — без посередницьких накруток».",
                "body": f"3-22 сек: Спокійний прохід кімнатами: площа {area} м², {beds} спальні, {extras}. На екрані чисті титри з метражем, районом ({district}) та ціною.",
                "cta": "22-30 сек: «Якщо шукаєте варіант для життя або здачі в Іспанії — напишіть у директ, надішлю планування та повну інформацію по угоді».",
            },
            {
                "title": "Ролик 2 — Чесний розбір економіки та дохідності в євро (40 сек)",
                "hook": f"0-4 сек: «Скільки реально приносить квартира за {price} у {city}, якщо здавати її цілий рік?»",
                "body": f"4-32 сек: Показуємо реальні цифри: {area} м², район {district}, орієнтир по оренді 5.5-6.8% річних, готовий енергосертифікат та прозорі податки при купівлі.",
                "cta": "32-40 сек: «Напишіть у коментарі чи в особисті — надішлю детальну картку об'єкта та розрахунок окупності».",
            },
            {
                "title": "Ролик 3 — 3 речі, які варто перевірити до завдатку в Іспанії (35 сек)",
                "hook": "0-3 сек: «Три моменти, які економлять тисячі євро при купівлі квартири в Іспанії».",
                "body": f"3-27 сек: 1) Енергосертифікат та кадастровий номер; 2) Реальна ліквідність району ({district}); 3) Повний бюджет із податками та нотаріусом. Показуємо приклад готової квартири за {price}.",
                "cta": "27-35 сек: «Збережіть відео, щоб не загубити, і пишіть у директ, якщо потрібен перевірений варіант із готовими документами».",
            },
        ]
    else:
        name = str(listing.get("name") or "Пропозиція")
        condition = str(listing.get("condition") or "Новий")
        top_specs = ", ".join(f"{k}: {v}" for k, v in list(specs.items())[:4] if str(v).strip() and "url" not in k.lower()) or condition
        whatsapp_es = (
            f"Hola, buenas tardes. Soy {listing.get('contact_name', 'vendedor')}. "
            f"Ofrezco {name} ({condition}) desde {city} por {price}. "
            f"Detalles: {top_specs}. Disponible para envío rápido o entrega directa. Si le interesa, puedo enviar fotos reales y condiciones."
        )
        facebook_post = (
            f"{name} — {price} ({city}).\n\n"
            f"Стан: {condition}. Основні параметри: {top_specs}. "
            f"Швидка відправка по ЄС або особиста передача, чесна ціна без зайвих націнок.\n\n"
            f"З усіх питань пишіть в особисті повідомлення або у WhatsApp: {contact}."
        )
        video_scripts = [
            {
                "title": "Ролик 1 — Живий огляд товару в дії (25 сек)",
                "hook": f"0-3 сек: Крупний план «{name}». Текст голосом: «Ось чому цей варіант за {price} реально вартий своїх грошей».",
                "body": f"3-19 сек: Показуємо деталі, якість та ключові параметри ({top_specs}). Чисті титри на екрані без візуального шуму.",
                "cta": "19-25 сек: «Напишіть у директ — надішлю актуальні фото та умови швидкої доставки».",
            },
            {
                "title": "Ролик 2 — Відповіді на 3 часті питання покупців (30 сек)",
                "hook": f"0-3 сек: «Три головні питання перед покупкою {name}».",
                "body": f"3-24 сек: 1) Стан і гарантія ({condition}); 2) Характеристики ({top_specs}); 3) Ціна {price} та швидка відправка з {city}.",
                "cta": "24-30 сек: «Залиште плюс у коментарях або пишіть напряму — відповімо за 5 хвилин».",
            },
            {
                "title": "Ролик 3 — Розпакування та порівняння (30 сек)",
                "hook": f"0-3 сек: «Як виглядає {name} у реальному житті, а не на рендерах».",
                "body": f"3-23 сек: Реальна зйомка з рук, демонстрація комплектації та ціни {price}.",
                "cta": "23-30 сек: «Пишіть у директ, щоб забронювати або уточнити доставку у ваше місто».",
            },
        ]

    return {
        "whatsapp_es": _strip_emojis(whatsapp_es),
        "facebook_post": _strip_emojis(facebook_post),
        "video_scripts": video_scripts,
    }


async def fetch_real_spanish_apartment(api_key: str = "") -> dict[str, Any]:
    """
    Знаходить реальну іспанську квартиру з живого порталу (Pisos.com / Green-Acres.es)
    та завантажує її реальні фотографії високої роздільності (або перевірені HD-фото).
    """
    raw = await fetch_live_spanish_apartment()
    city = raw["city"]
    province = raw["province"]
    district = raw["district"]
    postal = raw["postal_code"]
    area = raw["area"]
    beds = raw["beds"]
    baths = raw["baths"]

    listing: dict[str, Any] = {
        "id": raw["id"],
        "item_type": "real_estate",
        "name": f"Квартира {beds} спальні ({area} м²) · {city}, {district.split(',')[0][:38]}",
        "price": raw["price"],
        "currency": "EUR",
        "country": "Spain",
        "city": city,
        "province": province,
        "district": district,
        "postal_code": postal,
        "category_hint": "Viviendas > Pisos en venta / Apartments for Sale",
        "condition": "Готова до заселення",
        "specs": {
            "Площа (м²)": str(area),
            "Спальні": str(beds),
            "Ванні": str(baths),
            "Поверх": str(raw["floor"]),
            "Рік будівництва": str(raw["year"]),
            "Енергосертифікат (CEE)": str(raw["energy"]),
            "Референс": str(raw["ref"]),
            "Зручності": str(raw["features"]),
            "Портал-джерело": str(raw["source_portal"]),
            "Джерело (URL)": str(raw["source_url"]),
        },
        "contact_name": random.choice(["Sofía Martínez", "Alejandro Ruiz", "Lucía Navarro"]),
        "seller_type": "private",
        "phone": f"+34 6{random.randint(10, 99)} {random.randint(100, 999)} {random.randint(100, 999)}",
        "email": f"owner.{city.lower()}@verdelist.example",
        "paid_approved": True,
        "paid_budget_eur": 300,
        "photos": raw["photos"],
        "texts": {},
    }
    listing["texts"] = generate_rich_multilingual_texts(listing, api_key=api_key)
    # If we scraped a genuine Spanish description, enrich the ES block while keeping zero emojis
    if raw.get("raw_desc") and len(raw["raw_desc"]) > 60:
        es_clean = _strip_emojis(raw["raw_desc"])[:900]
        listing["texts"]["es"]["description"] = (
            f"{es_clean}\n\n"
            f"Superficie: {area} m² | {beds} dormitorios | {baths} baños | Precio: {int(raw['price']):,} EUR.\n"
            f"Contacto: {listing['contact_name']} | {listing['phone']} | {listing['email']}"
        ).replace(",", " ")
    return listing
