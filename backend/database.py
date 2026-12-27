import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "verdelist.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS publications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                property_id TEXT NOT NULL,
                property_fingerprint TEXT NOT NULL,
                portal_id TEXT NOT NULL,
                portal_name TEXT NOT NULL,
                status TEXT NOT NULL,
                confirmation_id TEXT,
                listing_url TEXT,
                note TEXT,
                attempts INTEGER DEFAULT 1,
                updated_ts INTEGER NOT NULL,
                UNIQUE(property_fingerprint, portal_id)
            )
            """
        )


def get_existing_publication(fingerprint: str, portal_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM publications WHERE property_fingerprint = ? AND portal_id = ?",
            (fingerprint, portal_id),
        ).fetchone()
        return dict(row) if row else None


def upsert_publication(
    *,
    property_id: str,
    fingerprint: str,
    portal_id: str,
    portal_name: str,
    status: str,
    confirmation_id: str,
    listing_url: str,
    note: str,
) -> dict:
    now_ts = int(time.time())
    existing = get_existing_publication(fingerprint, portal_id)
    attempts = (existing["attempts"] + 1) if existing else 1
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO publications (
                property_id, property_fingerprint, portal_id, portal_name,
                status, confirmation_id, listing_url, note, attempts, updated_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(property_fingerprint, portal_id) DO UPDATE SET
                status = excluded.status,
                confirmation_id = excluded.confirmation_id,
                listing_url = excluded.listing_url,
                note = excluded.note,
                attempts = excluded.attempts,
                updated_ts = excluded.updated_ts
            """,
            (
                property_id,
                fingerprint,
                portal_id,
                portal_name,
                status,
                confirmation_id,
                listing_url,
                note,
                attempts,
                now_ts,
            ),
        )
    return {
        "portal_id": portal_id,
        "portal_name": portal_name,
        "status": status,
        "confirmation_id": confirmation_id,
        "listing_url": listing_url,
        "note": note,
        "attempts": attempts,
        "updated_at": time.strftime("%H:%M:%S", time.localtime(now_ts)),
    }
