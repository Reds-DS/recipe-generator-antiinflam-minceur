"""
SQLite cache for Open Food Facts API results (30-day TTL).
"""
import json
import sqlite3
from datetime import datetime, timedelta

from src.config import NUTRITION_CACHE_DB

TTL_DAYS = 30


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(NUTRITION_CACHE_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS off_cache (
            canonical_name TEXT PRIMARY KEY,
            nutrients_json TEXT NOT NULL,
            cached_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def get(canonical_name: str) -> dict | None:
    conn = _get_conn()
    cur = conn.execute(
        "SELECT nutrients_json, cached_at FROM off_cache WHERE canonical_name = ?",
        (canonical_name.lower(),),
    )
    row = cur.fetchone()
    conn.close()
    if row is None:
        return None
    cached_at = datetime.fromisoformat(row[1])
    if datetime.now() - cached_at > timedelta(days=TTL_DAYS):
        return None
    return json.loads(row[0])


def put(canonical_name: str, nutrients: dict) -> None:
    conn = _get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO off_cache (canonical_name, nutrients_json, cached_at) VALUES (?, ?, ?)",
        (canonical_name.lower(), json.dumps(nutrients), datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()
