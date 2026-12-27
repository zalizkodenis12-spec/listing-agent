from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from typing import Any

from .config import DB_PATH
from .portals_seed import DEFAULT_LISTINGS, INITIAL_PORTALS


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def compute_listing_fingerprint(listing: dict[str, Any]) -> str:
    specs = listing.get("specs") or {}
    area = specs.get("Площадь (м²)") or specs.get("area") or ""
    raw = f"{listing.get('id')}|{listing.get('item_type')}|{listing.get('city')}|{listing.get('price')}|{listing.get('currency')}|{area}"
    return "FP-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8].upper()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS listings (
                id TEXT PRIMARY KEY,
                item_type TEXT NOT NULL DEFAULT 'real_estate',
                name TEXT NOT NULL,
                price REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'EUR',
                country TEXT NOT NULL DEFAULT 'Spain',
                city TEXT NOT NULL DEFAULT '',
                province TEXT NOT NULL DEFAULT '',
                district TEXT NOT NULL DEFAULT '',
                postal_code TEXT NOT NULL DEFAULT '',
                category_hint TEXT NOT NULL DEFAULT '',
                condition TEXT NOT NULL DEFAULT '',
                specs_json TEXT NOT NULL DEFAULT '{}',
                contact_name TEXT NOT NULL DEFAULT '',
                seller_type TEXT NOT NULL DEFAULT 'private',
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                paid_approved INTEGER NOT NULL DEFAULT 0,
                paid_budget_eur REAL NOT NULL DEFAULT 0,
                photos_json TEXT NOT NULL DEFAULT '[]',
                texts_json TEXT NOT NULL DEFAULT '{}',
                updated_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portals (
                id TEXT PRIMARY KEY,
                sort_order INTEGER NOT NULL DEFAULT 100,
                name TEXT NOT NULL,
                country TEXT NOT NULL,
                region_group TEXT NOT NULL DEFAULT 'Европа',
                niche TEXT NOT NULL DEFAULT 'real_estate',
                category TEXT NOT NULL,
                submit_url TEXT NOT NULL,
                terms TEXT NOT NULL DEFAULT '',
                cost TEXT NOT NULL DEFAULT 'Бесплатно',
                is_paid INTEGER NOT NULL DEFAULT 0,
                estimated_cost_eur REAL NOT NULL DEFAULT 0,
                method TEXT NOT NULL DEFAULT 'Playwright Form',
                lang TEXT NOT NULL DEFAULT 'es',
                limitation TEXT NOT NULL DEFAULT '',
                replacement_id TEXT,
                replacement_name TEXT,
                field_mapping_json TEXT NOT NULL DEFAULT '{}',
                enabled INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS publications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id TEXT NOT NULL,
                listing_fingerprint TEXT NOT NULL,
                portal_id TEXT NOT NULL,
                portal_name TEXT NOT NULL,
                status TEXT NOT NULL,
                confirmation_id TEXT DEFAULT '',
                listing_url TEXT DEFAULT '',
                note TEXT DEFAULT '',
                filled_fields_json TEXT DEFAULT '[]',
                screenshot_path TEXT DEFAULT '',
                ai_summary TEXT DEFAULT '',
                attempts INTEGER DEFAULT 1,
                updated_ts INTEGER NOT NULL,
                UNIQUE(listing_fingerprint, portal_id)
            );

            CREATE TABLE IF NOT EXISTS error_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id TEXT NOT NULL,
                portal_id TEXT NOT NULL,
                portal_name TEXT NOT NULL,
                error_code TEXT NOT NULL,
                message TEXT NOT NULL,
                page_url TEXT DEFAULT '',
                dom_hints TEXT DEFAULT '',
                screenshot_path TEXT DEFAULT '',
                resolved INTEGER NOT NULL DEFAULT 0,
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS run_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id TEXT DEFAULT '',
                portal_name TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'info',
                message TEXT NOT NULL,
                created_ts INTEGER NOT NULL
            );
            """
        )

        # Seed default settings
        default_settings = {
            "cdp_url": "http://127.0.0.1:9222",
            "browser_mode": "cdp_or_visible",  # cdp_or_visible | sandbox_real | headless
            "dry_run": "0",
            "gemini_api_key": "",
            "gemini_model": "gemini-2.5-flash",
            "typing_speed": "normal",  # fast | normal | human
            "excluded_keywords": "idealista,fotocasa",
        }
        for k, v in default_settings.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        # Seed 30 initial portals if empty
        portal_cnt = conn.execute("SELECT COUNT(*) FROM portals").fetchone()[0]
        if portal_cnt == 0:
            for idx, p in enumerate(INITIAL_PORTALS, start=1):
                _insert_portal_row(conn, p, idx)

        # Seed sample listings if empty
        listing_cnt = conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
        if listing_cnt == 0:
            now_ts = int(time.time())
            for item in DEFAULT_LISTINGS:
                _upsert_listing_row(conn, item, now_ts)


def _insert_portal_row(conn: sqlite3.Connection, p: dict[str, Any], sort_order: int) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO portals (
            id, sort_order, name, country, region_group, niche, category,
            submit_url, terms, cost, is_paid, estimated_cost_eur, method,
            lang, limitation, replacement_id, replacement_name, field_mapping_json, enabled
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            p["id"],
            sort_order,
            p["name"],
            p["country"],
            p.get("region_group", "Европа"),
            p.get("niche", "real_estate"),
            p.get("category", "Портал недвижимости"),
            p["submit_url"],
            p.get("terms", ""),
            p.get("cost", "Бесплатно"),
            1 if p.get("is_paid") else 0,
            float(p.get("estimated_cost_eur", 0) or 0),
            p.get("method", "Playwright Form"),
            p.get("lang", "es"),
            p.get("limitation", ""),
            p.get("replacement_id"),
            p.get("replacement_name"),
            json.dumps(p.get("field_mapping") or {}, ensure_ascii=False),
            1 if p.get("enabled", True) else 0,
        ),
    )


def _upsert_listing_row(conn: sqlite3.Connection, item: dict[str, Any], ts: int) -> None:
    conn.execute(
        """
        INSERT INTO listings (
            id, item_type, name, price, currency, country, city, province,
            district, postal_code, category_hint, condition, specs_json,
            contact_name, seller_type, phone, email, paid_approved,
            paid_budget_eur, photos_json, texts_json, updated_ts
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            item_type=excluded.item_type,
            name=excluded.name,
            price=excluded.price,
            currency=excluded.currency,
            country=excluded.country,
            city=excluded.city,
            province=excluded.province,
            district=excluded.district,
            postal_code=excluded.postal_code,
            category_hint=excluded.category_hint,
            condition=excluded.condition,
            specs_json=excluded.specs_json,
            contact_name=excluded.contact_name,
            seller_type=excluded.seller_type,
            phone=excluded.phone,
            email=excluded.email,
            paid_approved=excluded.paid_approved,
            paid_budget_eur=excluded.paid_budget_eur,
            photos_json=excluded.photos_json,
            texts_json=excluded.texts_json,
            updated_ts=excluded.updated_ts
        """,
        (
            item["id"],
            item.get("item_type", "real_estate"),
            item.get("name", "Объявление"),
            float(item.get("price", 0) or 0),
            item.get("currency", "EUR"),
            item.get("country", "Spain"),
            item.get("city", ""),
            item.get("province", ""),
            item.get("district", ""),
            item.get("postal_code", ""),
            item.get("category_hint", ""),
            item.get("condition", ""),
            json.dumps(item.get("specs") or {}, ensure_ascii=False),
            item.get("contact_name", ""),
            item.get("seller_type", "private"),
            item.get("phone", ""),
            item.get("email", ""),
            1 if item.get("paid_approved") else 0,
            float(item.get("paid_budget_eur", 0) or 0),
            json.dumps(item.get("photos") or [], ensure_ascii=False),
            json.dumps(item.get("texts") or {}, ensure_ascii=False),
            ts,
        ),
    )


def _row_to_listing(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["specs"] = json.loads(d.pop("specs_json", "{}") or "{}")
    d["photos"] = json.loads(d.pop("photos_json", "[]") or "[]")
    d["texts"] = json.loads(d.pop("texts_json", "{}") or "{}")
    d["paid_approved"] = bool(d.get("paid_approved"))
    d["fingerprint"] = compute_listing_fingerprint(d)
    return d


def _row_to_portal(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["is_paid"] = bool(d.get("is_paid"))
    d["enabled"] = bool(d.get("enabled", 1))
    d["field_mapping"] = json.loads(d.pop("field_mapping_json", "{}") or "{}")
    return d


def get_settings() -> dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


def update_settings(patch: dict[str, Any]) -> dict[str, str]:
    with get_conn() as conn:
        for k, v in patch.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(k), str(v)),
            )
    return get_settings()


def list_listings() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM listings ORDER BY updated_ts DESC").fetchall()
        return [_row_to_listing(r) for r in rows]


def get_listing(listing_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
        return _row_to_listing(row) if row else None


def save_listing(item: dict[str, Any]) -> dict[str, Any]:
    ts = int(time.time())
    with get_conn() as conn:
        _upsert_listing_row(conn, item, ts)
    return get_listing(item["id"])  # type: ignore[return-value]


def delete_listing(listing_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))


def list_portals() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM portals ORDER BY sort_order ASC, id ASC").fetchall()
        return [_row_to_portal(r) for r in rows]


def get_portal(portal_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM portals WHERE id = ?", (portal_id,)).fetchone()
        return _row_to_portal(row) if row else None


def upsert_portal(portal: dict[str, Any], sort_order: int | None = None) -> dict[str, Any]:
    with get_conn() as conn:
        if sort_order is None:
            existing = conn.execute("SELECT sort_order FROM portals WHERE id = ?", (portal["id"],)).fetchone()
            if existing:
                sort_order = int(existing["sort_order"])
            else:
                mx = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM portals").fetchone()[0]
                sort_order = int(mx) + 1
        _insert_portal_row(conn, portal, sort_order)
    return get_portal(portal["id"])  # type: ignore[return-value]


def delete_portal(portal_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM portals WHERE id = ?", (portal_id,))


def replace_portal_in_db(old_id: str, new_portal: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT sort_order FROM portals WHERE id = ?", (old_id,)).fetchone()
        order = int(row["sort_order"]) if row else 99
        conn.execute("DELETE FROM portals WHERE id = ?", (old_id,))
        conn.execute("DELETE FROM publications WHERE portal_id = ?", (old_id,))
        _insert_portal_row(conn, new_portal, order)
    return get_portal(new_portal["id"])  # type: ignore[return-value]


def get_publications_for_listing(listing_id: str) -> dict[str, dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM publications WHERE listing_id = ? ORDER BY updated_ts DESC",
            (listing_id,),
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            d["filled_fields"] = json.loads(d.pop("filled_fields_json", "[]") or "[]")
            out[d["portal_id"]] = d
        return out


def get_existing_publication(fingerprint: str, portal_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM publications WHERE listing_fingerprint = ? AND portal_id = ?",
            (fingerprint, portal_id),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["filled_fields"] = json.loads(d.pop("filled_fields_json", "[]") or "[]")
        return d


def upsert_publication(
    *,
    listing_id: str,
    fingerprint: str,
    portal_id: str,
    portal_name: str,
    status: str,
    confirmation_id: str,
    listing_url: str,
    note: str,
    filled_fields: list[str] | None = None,
    screenshot_path: str = "",
    ai_summary: str = "",
) -> dict[str, Any]:
    now_ts = int(time.time())
    existing = get_existing_publication(fingerprint, portal_id)
    attempts = (existing["attempts"] + 1) if existing else 1
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO publications (
                listing_id, listing_fingerprint, portal_id, portal_name,
                status, confirmation_id, listing_url, note,
                filled_fields_json, screenshot_path, ai_summary, attempts, updated_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(listing_fingerprint, portal_id) DO UPDATE SET
                listing_id = excluded.listing_id,
                portal_name = excluded.portal_name,
                status = excluded.status,
                confirmation_id = excluded.confirmation_id,
                listing_url = excluded.listing_url,
                note = excluded.note,
                filled_fields_json = excluded.filled_fields_json,
                screenshot_path = excluded.screenshot_path,
                ai_summary = excluded.ai_summary,
                attempts = excluded.attempts,
                updated_ts = excluded.updated_ts
            """,
            (
                listing_id,
                fingerprint,
                portal_id,
                portal_name,
                status,
                confirmation_id,
                listing_url,
                note,
                json.dumps(filled_fields or [], ensure_ascii=False),
                screenshot_path,
                ai_summary,
                attempts,
                now_ts,
            ),
        )
    return get_existing_publication(fingerprint, portal_id)  # type: ignore[return-value]


def reset_publications_for_listing(listing_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM publications WHERE listing_id = ?", (listing_id,))


def add_error_log(
    *,
    listing_id: str,
    portal_id: str,
    portal_name: str,
    error_code: str,
    message: str,
    page_url: str = "",
    dom_hints: str = "",
    screenshot_path: str = "",
) -> int:
    now_ts = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO error_logs (
                listing_id, portal_id, portal_name, error_code,
                message, page_url, dom_hints, screenshot_path, resolved, created_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (listing_id, portal_id, portal_name, error_code, message, page_url, dom_hints, screenshot_path, now_ts),
        )
        return int(cur.lastrowid or 0)


def list_error_logs(limit: int = 120) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM error_logs ORDER BY created_ts DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def resolve_error_log(error_id: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE error_logs SET resolved = 1 WHERE id = ?", (error_id,))


def clear_error_logs() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM error_logs")


def add_run_log(portal_name: str, message: str, *, level: str = "info", listing_id: str = "") -> None:
    now_ts = int(time.time())
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO run_logs (listing_id, portal_name, level, message, created_ts) VALUES (?, ?, ?, ?, ?)",
            (listing_id, portal_name, level, message, now_ts),
        )


def list_run_logs(limit: int = 150) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM run_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def clear_run_logs() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM run_logs")
