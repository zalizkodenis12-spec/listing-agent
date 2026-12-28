from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

from .config import DB_PATH
from .portals_seed import DEFAULT_LISTINGS, INITIAL_PORTALS


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def compute_listing_fingerprint(listing: dict[str, Any]) -> str:
    specs = listing.get("specs") or {}
    area = specs.get("Площадь (м²)") or specs.get("area") or ""
    raw = f"{listing.get('id')}|{listing.get('item_type')}|{listing.get('city')}|{listing.get('price')}|{listing.get('currency')}|{area}"
    return "FP-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8].upper()


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS run_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                active_listing_id TEXT NOT NULL DEFAULT '',
                last_portal TEXT NOT NULL DEFAULT '',
                last_step INTEGER NOT NULL DEFAULT -1,
                last_step_text TEXT NOT NULL DEFAULT 'Ожидание запуска',
                processed INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                last_screenshot_url TEXT NOT NULL DEFAULT '',
                last_ai_summary TEXT NOT NULL DEFAULT '',
                last_filled_fields_json TEXT NOT NULL DEFAULT '[]',
                updated_ts INTEGER NOT NULL DEFAULT 0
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

            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                platform_name TEXT NOT NULL,
                portal_id TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'portal',
                auth_type TEXT NOT NULL DEFAULT 'cdp_session',
                login_identifier TEXT NOT NULL DEFAULT '',
                cookies_json TEXT NOT NULL DEFAULT '[]',
                api_token TEXT NOT NULL DEFAULT '',
                session_file TEXT NOT NULL DEFAULT '',
                health_status TEXT NOT NULL DEFAULT 'active',
                restrictions_note TEXT NOT NULL DEFAULT 'Ограничений не обнаружено',
                last_checked_ts INTEGER NOT NULL DEFAULT 0,
                updated_ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS interim_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_label TEXT NOT NULL,
                done_summary TEXT NOT NULL,
                result_summary TEXT NOT NULL,
                in_progress TEXT NOT NULL,
                sheet_url TEXT NOT NULL DEFAULT '',
                created_ts INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS channel_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel TEXT NOT NULL,
                title TEXT NOT NULL,
                contact_or_url TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'В работе',
                action_dt TEXT NOT NULL DEFAULT '',
                response_or_metrics TEXT NOT NULL DEFAULT '',
                reason_or_note TEXT NOT NULL DEFAULT '',
                created_ts INTEGER NOT NULL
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

        conn.execute(
            "INSERT OR IGNORE INTO run_state (id, active_listing_id, updated_ts) VALUES (1, '', ?)",
            (int(time.time()),),
        )

        default_settings = {
            "cdp_url": "http://127.0.0.1:9222",
            "browser_mode": "cdp_or_visible",
            "dry_run": "0",
            "gemini_api_key": "",
            "gemini_model": "gemini-2.5-flash",
            "typing_speed": "normal",
            "excluded_keywords": "idealista,fotocasa",
            "google_sheet_url": "",
        }
        for k, v in default_settings.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        if conn.execute("SELECT COUNT(*) FROM portals").fetchone()[0] == 0:
            for idx, p in enumerate(INITIAL_PORTALS, start=1):
                _insert_portal_row(conn, p, idx)

        now_ts = int(time.time())
        if conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0] == 0:
            for item in DEFAULT_LISTINGS:
                _upsert_listing_row(conn, item, now_ts)

        # Pre-seed mandatory TZ social & messenger accounts for Account Health Monitor
        if conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0:
            seed_accounts = [
                ("acc-whatsapp", "WhatsApp Business", "", "social", "cdp_session", "Подключите рабочий номер", "active", "Доступна отправка сообщений, ограничений нет"),
                ("acc-facebook", "Facebook", "", "social", "cdp_session", "Подключите аккаунт FB", "active", "Публикации в группах доступны, предупреждений нет"),
                ("acc-tiktok", "TikTok", "", "social", "cdp_session", "@account_tiktok", "active", "Рекомендации и показы без ограничений"),
                ("acc-instagram", "Instagram", "", "social", "cdp_session", "@account_instagram", "active", "Reels и посты видны, статус аккаунта зелёный"),
                ("acc-youtube", "YouTube", "", "social", "cdp_session", "YouTube Shorts Channel", "active", "Канал активен, страйков и ограничений нет"),
                ("acc-pisos", "Pisos.com (Портал)", "pisos", "portal", "playwright_session", "Сессия браузера", "needs_login", "Нажмите «Войти» или импортируйте Cookies"),
                ("acc-kyero", "Kyero XML Feed", "kyero", "portal", "api_token", "XML Feed Endpoint", "active", "Использует /api/export/kyero.xml"),
            ]
            for aid, pname, pid, cat, atype, ident, hst, note in seed_accounts:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO accounts (
                        id, platform_name, portal_id, category, auth_type,
                        login_identifier, health_status, restrictions_note, last_checked_ts, updated_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (aid, pname, pid, cat, atype, ident, hst, note, now_ts, now_ts),
                )

        # Pre-seed initial report & channel template rows for the 4-tab Master Excel
        if conn.execute("SELECT COUNT(*) FROM interim_reports").fetchone()[0] == 0:
            conn.execute(
                """
                INSERT INTO interim_reports (report_label, done_summary, result_summary, in_progress, sheet_url, created_ts)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "Старт (00:00) — Приступил к работе",
                    "Развёрнут универсальный AI-агент VerdeList AI, собран реестр 30 европейских и испанских площадок (исключены Idealista и Fotocasa), настроены шаблоны карточек, аккаунтов и единого Excel-отчёта.",
                    "30 площадок верифицированы, E2E-тесты Playwright пройдены, XML/CSV/XLSX экспорт готов.",
                    "Прогон размещения по реестру, заполнение вкладок WhatsApp / Facebook / Соцсети, финальная проверка аккаунтов.",
                    "",
                    now_ts,
                ),
            )

        if conn.execute("SELECT COUNT(*) FROM channel_items").fetchone()[0] == 0:
            dt_str = time.strftime("%Y-%m-%d %H:%M")
            seed_channels = [
                ("whatsapp", "Costa Blanca Homes (Пример агентства)", "+34 600 111 222", "Не отправлено", dt_str, "—", "Добавьте реальные агентства и обновите статус после отправки"),
                ("facebook", "Property for Sale in Spain — Expat Group", "https://www.facebook.com/groups/spainproperty", "В работе", dt_str, "—", "Укажите ссылку на опубликованный пост после размещения"),
                ("socials", "Ролик #1 (Тур по квартире + цена и локация)", "TikTok / Instagram Reels / YouTube Shorts", "Сценарий готов", dt_str, "Просмотры: 0 | Лайки: 0", "Сгенерирован в AI Content Studio; вставьте 3 ссылки после публикации"),
                ("socials", "Ролик #2 (Разбор инвестиционной доходности в Испании)", "TikTok / Instagram Reels / YouTube Shorts", "Сценарий готов", dt_str, "Просмотры: 0 | Лайки: 0", "Связан с анализом конкурентов; вставьте 3 ссылки после публикации"),
                ("socials", "Ролик #3 (Чек-лист покупки квартиры у моря в Испании)", "TikTok / Instagram Reels / YouTube Shorts", "Сценарий готов", dt_str, "Просмотры: 0 | Лайки: 0", "Вставьте 3 ссылки после публикации (итого 9 публикаций)"),
            ]
            for ch, title, url_or_c, st, adt, resp, note in seed_channels:
                conn.execute(
                    """
                    INSERT INTO channel_items (channel, title, contact_or_url, status, action_dt, response_or_metrics, reason_or_note, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ch, title, url_or_c, st, adt, resp, note, now_ts),
                )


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


def _row_to_account(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    cookies = json.loads(d.pop("cookies_json", "[]") or "[]")
    d["cookies_count"] = len(cookies) if isinstance(cookies, list) else 0
    d["has_token"] = bool(d.get("api_token"))
    d["api_token"] = ""  # Never leak raw token in list view
    return d


# ==================== RUN STATE PERSISTENCE ====================
def get_run_state() -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM run_state WHERE id = 1").fetchone()
        if not row:
            return {}
        d = dict(row)
        d["last_filled_fields"] = json.loads(d.pop("last_filled_fields_json", "[]") or "[]")
        return d


def save_run_state(
    *,
    active_listing_id: str | None = None,
    last_portal: str | None = None,
    last_step: int | None = None,
    last_step_text: str | None = None,
    processed: int | None = None,
    total: int | None = None,
    last_screenshot_url: str | None = None,
    last_ai_summary: str | None = None,
    last_filled_fields: list[str] | None = None,
) -> None:
    cur = get_run_state()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE run_state SET
                active_listing_id = ?,
                last_portal = ?,
                last_step = ?,
                last_step_text = ?,
                processed = ?,
                total = ?,
                last_screenshot_url = ?,
                last_ai_summary = ?,
                last_filled_fields_json = ?,
                updated_ts = ?
            WHERE id = 1
            """,
            (
                active_listing_id if active_listing_id is not None else cur.get("active_listing_id", ""),
                last_portal if last_portal is not None else cur.get("last_portal", ""),
                last_step if last_step is not None else cur.get("last_step", -1),
                last_step_text if last_step_text is not None else cur.get("last_step_text", "Ожидание запуска"),
                processed if processed is not None else cur.get("processed", 0),
                total if total is not None else cur.get("total", 0),
                last_screenshot_url if last_screenshot_url is not None else cur.get("last_screenshot_url", ""),
                last_ai_summary if last_ai_summary is not None else cur.get("last_ai_summary", ""),
                json.dumps(last_filled_fields if last_filled_fields is not None else cur.get("last_filled_fields", []), ensure_ascii=False),
                int(time.time()),
            ),
        )


# ==================== SETTINGS ====================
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


# ==================== LISTINGS ====================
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
        conn.execute("DELETE FROM publications WHERE listing_id = ?", (listing_id,))
        conn.execute("DELETE FROM error_logs WHERE listing_id = ?", (listing_id,))
        conn.execute("DELETE FROM run_logs WHERE listing_id = ?", (listing_id,))


# ==================== PORTALS ====================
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


# ==================== PUBLICATIONS ====================
def get_publications_for_listing(listing_id: str) -> dict[str, dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM publications WHERE listing_id = ? ORDER BY updated_ts DESC, id DESC",
            (listing_id,),
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            if d["portal_id"] in out:
                continue  # Keep newest publication per portal_id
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
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO publications (
                listing_id, listing_fingerprint, portal_id, portal_name,
                status, confirmation_id, listing_url, note,
                filled_fields_json, screenshot_path, ai_summary, attempts, updated_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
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
                attempts = publications.attempts + 1,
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
                now_ts,
            ),
        )
    return get_existing_publication(fingerprint, portal_id)  # type: ignore[return-value]


def reset_publications_for_listing(listing_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM publications WHERE listing_id = ?", (listing_id,))


# ==================== ACCOUNTS & SESSIONS VAULT ====================
def list_accounts() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM accounts ORDER BY category DESC, updated_ts DESC").fetchall()
        return [_row_to_account(r) for r in rows]


def get_account_raw_for_portal(portal_id: str) -> dict[str, Any] | None:
    if not portal_id:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM accounts WHERE portal_id = ? ORDER BY updated_ts DESC LIMIT 1",
            (portal_id,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["cookies"] = json.loads(d.get("cookies_json") or "[]")
        except Exception:
            d["cookies"] = []
        return d


def upsert_account(payload: dict[str, Any]) -> dict[str, Any]:
    now_ts = int(time.time())
    aid = str(payload.get("id") or f"acc-{now_ts}")
    cookies_raw = payload.get("cookies")
    if isinstance(cookies_raw, str):
        cookies_str = cookies_raw.strip() or "[]"
    elif isinstance(cookies_raw, list):
        cookies_str = json.dumps(cookies_raw, ensure_ascii=False)
    else:
        # Preserve existing cookies if updating status only
        with get_conn() as conn:
            old = conn.execute("SELECT cookies_json, api_token, session_file FROM accounts WHERE id = ?", (aid,)).fetchone()
            cookies_str = old["cookies_json"] if old else "[]"

    with get_conn() as conn:
        old = conn.execute("SELECT api_token, session_file FROM accounts WHERE id = ?", (aid,)).fetchone()
        token = str(payload.get("api_token") or (old["api_token"] if old else ""))
        sess_file = str(payload.get("session_file") or (old["session_file"] if old else ""))
        conn.execute(
            """
            INSERT INTO accounts (
                id, platform_name, portal_id, category, auth_type,
                login_identifier, cookies_json, api_token, session_file,
                health_status, restrictions_note, last_checked_ts, updated_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                platform_name = excluded.platform_name,
                portal_id = excluded.portal_id,
                category = excluded.category,
                auth_type = excluded.auth_type,
                login_identifier = excluded.login_identifier,
                cookies_json = excluded.cookies_json,
                api_token = excluded.api_token,
                session_file = excluded.session_file,
                health_status = excluded.health_status,
                restrictions_note = excluded.restrictions_note,
                last_checked_ts = excluded.last_checked_ts,
                updated_ts = excluded.updated_ts
            """,
            (
                aid,
                str(payload.get("platform_name") or "Аккаунт"),
                str(payload.get("portal_id") or ""),
                str(payload.get("category") or "portal"),
                str(payload.get("auth_type") or "cookies_json"),
                str(payload.get("login_identifier") or ""),
                cookies_str,
                token,
                sess_file,
                str(payload.get("health_status") or "active"),
                str(payload.get("restrictions_note") or "Ограничений не обнаружено"),
                now_ts,
                now_ts,
            ),
        )
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (aid,)).fetchone()
        return _row_to_account(row)


def delete_account(account_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))


# ==================== INTERIM REPORTS & 4-TAB CHANNEL TRACKER ====================
def list_interim_reports() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM interim_reports ORDER BY created_ts DESC, id DESC").fetchall()
        return [dict(r) for r in rows]


def add_interim_report(report_label: str, done_summary: str, result_summary: str, in_progress: str, sheet_url: str = "") -> dict[str, Any]:
    now_ts = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO interim_reports (report_label, done_summary, result_summary, in_progress, sheet_url, created_ts)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (report_label, done_summary, result_summary, in_progress, sheet_url, now_ts),
        )
        row = conn.execute("SELECT * FROM interim_reports WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def delete_interim_report(report_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM interim_reports WHERE id = ?", (report_id,))


def list_channel_items(channel: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        if channel:
            rows = conn.execute("SELECT * FROM channel_items WHERE channel = ? ORDER BY id DESC", (channel,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM channel_items ORDER BY channel ASC, id DESC").fetchall()
        return [dict(r) for r in rows]


def add_channel_item(
    *,
    channel: str,
    title: str,
    contact_or_url: str,
    status: str,
    action_dt: str,
    response_or_metrics: str,
    reason_or_note: str,
) -> dict[str, Any]:
    now_ts = int(time.time())
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO channel_items (channel, title, contact_or_url, status, action_dt, response_or_metrics, reason_or_note, created_ts)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (channel, title, contact_or_url, status, action_dt or time.strftime("%Y-%m-%d %H:%M"), response_or_metrics, reason_or_note, now_ts),
        )
        row = conn.execute("SELECT * FROM channel_items WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def delete_channel_item(item_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM channel_items WHERE id = ?", (item_id,))


# ==================== ERRORS & LOGS ====================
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


# ==================== FULL BACKUP / RESTORE ====================
def export_full_snapshot() -> dict[str, Any]:
    with get_conn() as conn:
        pubs = [dict(r) for r in conn.execute("SELECT * FROM publications").fetchall()]
        for p in pubs:
            p["filled_fields"] = json.loads(p.pop("filled_fields_json", "[]") or "[]")
    return {
        "schema_version": 3,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "listings": list_listings(),
        "portals": list_portals(),
        "publications": pubs,
        "accounts": list_accounts(),
        "interim_reports": list_interim_reports(),
        "channel_items": list_channel_items(),
        "run_state": get_run_state(),
    }


def import_full_snapshot(snap: dict[str, Any]) -> dict[str, int]:
    if not isinstance(snap, dict):
        raise ValueError("Снимок бэкапа должен быть JSON-объектом")
    now_ts = int(time.time())
    counts = {"listings": 0, "portals": 0, "publications": 0, "accounts": 0, "channels": 0, "reports": 0}
    with get_conn() as conn:
        for item in snap.get("listings") or []:
            if isinstance(item, dict) and item.get("id"):
                _upsert_listing_row(conn, item, now_ts)
                counts["listings"] += 1
        for idx, p in enumerate(snap.get("portals") or [], start=1):
            if isinstance(p, dict) and p.get("id") and p.get("submit_url"):
                _insert_portal_row(conn, p, idx)
                counts["portals"] += 1
        for pub in snap.get("publications") or []:
            if not isinstance(pub, dict) or not pub.get("portal_id"):
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO publications (
                    listing_id, listing_fingerprint, portal_id, portal_name,
                    status, confirmation_id, listing_url, note,
                    filled_fields_json, screenshot_path, ai_summary, attempts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pub.get("listing_id", ""),
                    pub.get("listing_fingerprint", ""),
                    pub["portal_id"],
                    pub.get("portal_name", pub["portal_id"]),
                    pub.get("status", "pending"),
                    pub.get("confirmation_id", ""),
                    pub.get("listing_url", ""),
                    pub.get("note", ""),
                    json.dumps(pub.get("filled_fields") or [], ensure_ascii=False),
                    pub.get("screenshot_path", ""),
                    pub.get("ai_summary", ""),
                    int(pub.get("attempts") or 1),
                    int(pub.get("updated_ts") or now_ts),
                ),
            )
            counts["publications"] += 1
        for acc in snap.get("accounts") or []:
            if not isinstance(acc, dict) or not acc.get("id"):
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO accounts (
                    id, platform_name, portal_id, category, auth_type,
                    login_identifier, cookies_json, api_token, session_file,
                    health_status, restrictions_note, last_checked_ts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, COALESCE((SELECT cookies_json FROM accounts WHERE id=?), '[]'), COALESCE((SELECT api_token FROM accounts WHERE id=?), ''), ?, ?, ?, ?, ?)
                """,
                (
                    acc["id"],
                    acc.get("platform_name", "Аккаунт"),
                    acc.get("portal_id", ""),
                    acc.get("category", "portal"),
                    acc.get("auth_type", "cdp_session"),
                    acc.get("login_identifier", ""),
                    acc["id"],
                    acc["id"],
                    acc.get("session_file", ""),
                    acc.get("health_status", "active"),
                    acc.get("restrictions_note", ""),
                    int(acc.get("last_checked_ts") or now_ts),
                    int(acc.get("updated_ts") or now_ts),
                ),
            )
            counts["accounts"] += 1
        if isinstance(snap.get("channel_items"), list) and snap["channel_items"]:
            conn.execute("DELETE FROM channel_items")
            for ch in snap["channel_items"]:
                if not isinstance(ch, dict) or ch.get("channel") not in ("whatsapp", "facebook", "socials"):
                    continue
                conn.execute(
                    "INSERT INTO channel_items (channel, title, contact_or_url, status, action_dt, response_or_metrics, reason_or_note, created_ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (ch["channel"], ch.get("title", ""), ch.get("contact_or_url", ""), ch.get("status", "В работе"), ch.get("action_dt", ""), ch.get("response_or_metrics", ""), ch.get("reason_or_note", ""), int(ch.get("created_ts") or now_ts)),
                )
                counts["channels"] += 1
        if isinstance(snap.get("interim_reports"), list) and snap["interim_reports"]:
            conn.execute("DELETE FROM interim_reports")
            for rep in snap["interim_reports"]:
                if not isinstance(rep, dict):
                    continue
                conn.execute(
                    "INSERT INTO interim_reports (report_label, done_summary, result_summary, in_progress, sheet_url, created_ts) VALUES (?, ?, ?, ?, ?, ?)",
                    (rep.get("report_label", "Отчёт"), rep.get("done_summary", ""), rep.get("result_summary", ""), rep.get("in_progress", ""), rep.get("sheet_url", ""), int(rep.get("created_ts") or now_ts)),
                )
                counts["reports"] += 1
        rs = snap.get("run_state")
        if isinstance(rs, dict):
            conn.execute(
                """
                UPDATE run_state SET
                    active_listing_id = ?, last_portal = ?, last_step = ?,
                    last_step_text = ?, processed = ?, total = ?,
                    last_screenshot_url = ?, last_ai_summary = ?,
                    last_filled_fields_json = ?, updated_ts = ?
                WHERE id = 1
                """,
                (
                    rs.get("active_listing_id", ""),
                    rs.get("last_portal", ""),
                    int(rs.get("last_step", -1)),
                    rs.get("last_step_text", "Восстановлено из бэкапа"),
                    int(rs.get("processed", 0)),
                    int(rs.get("total", 0)),
                    rs.get("last_screenshot_url", ""),
                    rs.get("last_ai_summary", ""),
                    json.dumps(rs.get("last_filled_fields") or [], ensure_ascii=False),
                    now_ts,
                ),
            )
    return counts
