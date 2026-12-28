"""
VerdeList AI — AI Content Studio & генератор випадкової демо-квартири в Іспанії (українська + 4 європейські мови, 0 смайликів).
"""
from __future__ import annotations

import json
import random
import struct
import time
import zlib
from typing import Any

from ..config import GEMINI_API_KEY, GEMINI_MODEL, UPLOADS_DIR


def _make_real_png_bytes(width: int, height: int, rgb_top: tuple[int, int, int], rgb_bot: tuple[int, int, int]) -> bytes:
    """Генерує справжній валідний RGB PNG без зовнішніх залежностей."""
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)
        t = y / max(1, height - 1)
        r = int(rgb_top[0] * (1 - t) + rgb_bot[0] * t)
        g = int(rgb_top[1] * (1 - t) + rgb_bot[1] * t)
        b = int(rgb_top[2] * (1 - t) + rgb_bot[2] * t)
        for x in range(width):
            is_border = (20 <= x <= width - 20 and (y in (20, 21, height - 20, height - 21))) or (
                20 <= y <= height - 20 and (x in (20, 21, width - 20, width - 21))
            )
            if is_border:
                raw_rows.extend((50, 201, 115))
            elif 42 <= x <= width - 42 and 42 <= y <= height - 42:
                raw_rows.extend((255, 255, 255) if (y < height // 2) else (236, 253, 243))
            else:
                raw_rows.extend((r, g, b))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw_rows), level=6))
        + _chunk(b"IEND", b"")
    )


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
                f"Картка: {json.dumps({k: v for k, v in listing.items() if k != 'photos'}, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.35, response_mime_type="application/json"),
            )
            parsed = json.loads((resp.text or "").strip())
            if isinstance(parsed, dict) and all(lang in parsed for lang in ("uk", "es", "en", "de", "fr")):
                return parsed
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
        area = _extract_spec(specs, "площ", "area", "m2", default="90")
        beds = _extract_spec(specs, "спальн", "bed", "кімнат", "комнат", default="3")
        baths = _extract_spec(specs, "ванн", "bath", default="2")
        floor = _extract_spec(specs, "поверх", "этаж", "floor", default="3 поверх з ліфтом")
        year = _extract_spec(specs, "рік", "год", "year", default="2018")
        energy = _extract_spec(specs, "енерго", "энерго", "cee", "energy", default="B")
        extras = _extract_spec(specs, "зручн", "удобств", "feature", default="Тераса, басейн, паркінг, кондиціонер")
        try:
            ppm = f"{int(price / max(1, float(area))):,}".replace(",", " ")
        except Exception:
            ppm = "3 100"

        return {
            "uk": {
                "title": f"Світла квартира {beds} спальні ({area} м²) у {city}, {district} — {price_fmt}",
                "description": (
                    f"Продається доглянута квартира {area} м² у престижному районі {district}, {city} ({province}, індекс {postal}). "
                    f"Чудовий варіант для життя біля моря в Іспанії або стабільного орендного доходу (~6% річних у євро).\n\n"
                    f"Основні параметри:\n"
                    f"- Площа: {area} м² ({ppm} {currency}/м²)\n"
                    f"- Планування: {beds} спальні, {baths} ванні кімнати\n"
                    f"- Поверх і рік: {floor}, будівля {year} р.\n"
                    f"- Енергосертифікат (CEE): клас {energy}\n"
                    f"- Переваги: {extras}\n\n"
                    f"Документи повністю готові до угоди, можливий онлайн-показ по відео. "
                    f"Контакт: {contact} | Тел/WhatsApp: {phone} | {email}."
                ),
            },
            "es": {
                "title": f"Luminoso piso de {beds} dorm. ({area} m²) en {district}, {city} — {price_fmt}",
                "description": (
                    f"Excelente oportunidad de compra en {district}, {city} ({province}, CP {postal}). "
                    f"Vivienda lista para entrar a vivir o rentabilizar desde el primer día (~6% rentabilidad anual).\n\n"
                    f"Características principales:\n"
                    f"- Superficie construida: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Distribución: {beds} dormitorios amplios y {baths} baños completos\n"
                    f"- Planta / Año: {floor}, construcción {year}\n"
                    f"- Certificado energético (CEE): {energy}\n"
                    f"- Equipamiento y extras: {extras}\n\n"
                    f"Documentación en regla y visita flexible (presencial o videollamada). "
                    f"Contacto directo: {contact} | Tel/WhatsApp: {phone} | {email}."
                ),
            },
            "en": {
                "title": f"Move-In Ready {beds}-Bed Apartment ({area} m²) in {district}, {city}, Spain — {price_fmt}",
                "description": (
                    f"Discover this sunlit {area} sqm apartment in {district}, {city} ({province}, {postal}) — "
                    f"ideal as a Mediterranean residence, holiday home, or high-yield rental investment.\n\n"
                    f"Key Highlights:\n"
                    f"- Living space: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Layout: {beds} bright bedrooms, {baths} full bathrooms\n"
                    f"- Floor & Year: {floor} | Built {year}\n"
                    f"- Energy Performance Certificate: Class {energy}\n"
                    f"- Features: {extras}\n\n"
                    f"All legal paperwork ready for fast closing. Live video tours available for international buyers. "
                    f"Direct contact: {contact} | WhatsApp/Phone: {phone} | {email}."
                ),
            },
            "de": {
                "title": f"Sonnige {beds}-Zimmer-Wohnung ({area} m²) in {city}, Spanien ({district}) — {price_fmt}",
                "description": (
                    f"Attraktive {area} m² Eigentumswohnung in gefragter Lage von {district}, {city} ({province}, PLZ {postal}). "
                    f"Perfekt als Ferienwohnung, Altersruhesitz oder renditestarke Kapitalanlage in Spanien.\n\n"
                    f"Objektdaten auf einen Blick:\n"
                    f"- Wohnfläche: {area} m² ({ppm} {currency}/m²)\n"
                    f"- Zimmer: {beds} Schlafzimmer, {baths} Badezimmer\n"
                    f"- Etage & Baujahr: {floor} | Baujahr {year}\n"
                    f"- Energieausweis: Klasse {energy}\n"
                    f"- Ausstattung: {extras}\n\n"
                    f"Online-Besichtigung jederzeit möglich. Direkter Kontakt: {contact} | Tel/WhatsApp: {phone} | {email}."
                ),
            },
            "fr": {
                "title": f"Bel appartement {beds} ch. ({area} m²) à {district}, {city}, Espagne — {price_fmt}",
                "description": (
                    f"Superbe appartement lumineux de {area} m² situé à {district}, {city} ({province}, {postal}). "
                    f"Idéal résidence secondaire au soleil ou investissement locatif rentable.\n\n"
                    f"Points forts :\n"
                    f"- Surface : {area} m² ({ppm} {currency}/m²)\n"
                    f"- Agencement : {beds} chambres, {baths} salles de bain\n"
                    f"- Étage / Année : {floor} | Construit en {year}\n"
                    f"- DPE / Classe énergie : {energy}\n"
                    f"- Prestations : {extras}\n\n"
                    f"Visite vidéo disponible. Contact direct : {contact} | Tél/WhatsApp : {phone} | {email}."
                ),
            },
        }

    name = str(listing.get("name") or "Premium Product")
    condition = str(listing.get("condition") or "Новий")
    bullets = "\n".join(f"- {k}: {v}" for k, v in specs.items() if str(v).strip())
    return {
        "uk": {
            "title": f"{name} ({condition}) — {price_fmt}"[:110],
            "description": f"{name} ({condition}). Локація: {city}, {listing.get('country','')}.\n\nХарактеристики:\n{bullets}\n\nЦіна: {price_fmt}. Зв'язок: {contact} | {phone} | {email}.",
        },
        "es": {
            "title": f"{name} ({condition}) — Envío rápido | {price_fmt}"[:110],
            "description": f"{name} en estado {condition}. Ubicación: {city}, {listing.get('country','')}.\n\nEspecificaciones:\n{bullets}\n\nPrecio: {price_fmt}. Contacto: {contact} ({phone}).",
        },
        "en": {
            "title": f"{name} ({condition}) — Fast EU Delivery | {price_fmt}"[:110],
            "description": f"{name} — Condition: {condition}. Shipped from {city}, {listing.get('country','')}.\n\nSpecifications:\n{bullets}\n\nPrice: {price_fmt}. Direct contact: {contact} ({phone}, {email}).",
        },
        "de": {
            "title": f"{name} ({condition}) — Schneller Versand | {price_fmt}"[:110],
            "description": f"{name}, Zustand: {condition}. Standort: {city}.\n\nDetails:\n{bullets}\n\nPreis: {price_fmt}. Kontakt: {contact} ({phone}).",
        },
        "fr": {
            "title": f"{name} ({condition}) — Livraison rapide | {price_fmt}"[:110],
            "description": f"{name} — État : {condition}. Ville : {city}.\n\nCaractéristiques :\n{bullets}\n\nPrix : {price_fmt}. Contact : {contact} ({phone}).",
        },
    }


def generate_marketing_kit(listing: dict[str, Any]) -> dict[str, Any]:
    """Живі продаючі тексти без жодного смайлика українською + іспанський WhatsApp."""
    price = f"{int(float(listing.get('price') or 0)):,} {listing.get('currency', 'EUR')}".replace(",", " ")
    city = listing.get("city", "Alicante")
    district = listing.get("district") or city
    specs = listing.get("specs") or {}
    area = _extract_spec(specs, "площ", "area", default="92")
    beds = _extract_spec(specs, "спальн", "bed", default="3")
    extras = _extract_spec(specs, "зручн", "удобств", "feature", default="тераса, басейн, паркінг")
    contact = f"{listing.get('contact_name', '')} ({listing.get('phone', '')})".strip()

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
    return {
        "whatsapp_es": whatsapp_es,
        "facebook_post": facebook_post,
        "video_scripts": video_scripts,
    }


_RANDOM_SPAIN_PRESETS = [
    ("Marbella", "Málaga / Costa del Sol", "Nueva Andalucía, Av. del Prado 28", "29660", 420000, 114, 3, 2, "B", "Тераса 24 м², Басейн, Паркінг, Вид на гори, Охорона 24/7"),
    ("Torrevieja", "Alicante / Costa Blanca", "Playa del Cura, Calle Bruselas 19", "03182", 189000, 78, 2, 2, "C", "Балкон 10 м², 200 м до пляжу, Ліфт, Кондиціонер, Меблі включено"),
    ("Benidorm", "Alicante / Costa Blanca", "Playa de Poniente, Av. Vicente Llorca", "03502", 315000, 96, 2, 2, "A", "Панорамний вид на море, Новий ЖК, Басейн-інфініті, Гараж"),
    ("Barcelona", "Barcelona / Cataluña", "Poblenou, Rambla del Poblenou 84", "08005", 495000, 88, 3, 2, "B", "Балкон, Ліфт, 10 хв до пляжу Богатель, Дизайнерський ремонт"),
    ("Estepona", "Málaga / Costa del Sol", "Cancelada / New Golden Mile", "29688", 345000, 104, 3, 2, "A", "Тераса 22 м², Закрита урбанізація, Басейн, Комора, Паркінг"),
    ("Denia", "Alicante / Costa Blanca", "Las Marinas, Km 2", "03700", 249000, 84, 2, 2, "B", "Перша лінія, Сад, Басейн, Паркомісце, Тихий район"),
]


def create_random_spanish_apartment() -> dict[str, Any]:
    """Створює реалістичну демо-квартиру в Іспанії з 3 реальними PNG-файлами на диску."""
    city, province, district, postal, base_price, area, beds, baths, energy, features = random.choice(_RANDOM_SPAIN_PRESETS)
    price = base_price + random.choice([-10000, -5000, 0, 5000, 10000])
    ts = int(time.time())
    item_id = f"item-es-{city.lower()}-{ts % 100000}"

    photo_specs = [
        ("01_living_terrace.png", (236, 253, 243), (192, 238, 211)),
        ("02_kitchen_suite.png", (245, 252, 248), (210, 245, 224)),
        ("03_pool_view.png", (226, 250, 236), (168, 234, 196)),
    ]
    photos: list[dict[str, Any]] = []
    for idx, (fname, c1, c2) in enumerate(photo_specs, start=1):
        stored = f"{item_id}_{idx}_{fname}"
        png_bytes = _make_real_png_bytes(480, 320, c1, c2)
        (UPLOADS_DIR / stored).write_bytes(png_bytes)
        photos.append(
            {
                "id": f"ph-{ts}-{idx}",
                "name": fname,
                "filename": stored,
                "url": f"/uploads/{stored}",
                "size_bytes": len(png_bytes),
            }
        )

    listing: dict[str, Any] = {
        "id": item_id,
        "item_type": "real_estate",
        "name": f"Квартира {beds} спальні ({area} м²) · {city}, {district.split(',')[0]}",
        "price": price,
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
            "Поверх": f"{random.randint(2, 6)} поверх (з ліфтом)",
            "Рік будівництва": str(random.randint(2016, 2024)),
            "Енергосертифікат (CEE)": energy,
            "Кадастровий номер": f"ES-{postal}-{random.randint(1000, 9999)}-VL",
            "Зручності": features,
        },
        "contact_name": random.choice(["Sofía Martínez", "Alejandro Ruiz", "Lucía Navarro"]),
        "seller_type": "private",
        "phone": f"+34 6{random.randint(10, 99)} {random.randint(100, 999)} {random.randint(100, 999)}",
        "email": f"demo.{city.lower()}@verdelist.example",
        "paid_approved": True,
        "paid_budget_eur": 300,
        "photos": photos,
        "texts": {},
    }
    listing["texts"] = generate_rich_multilingual_texts(listing)
    return listing
