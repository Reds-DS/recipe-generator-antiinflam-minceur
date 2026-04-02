"""
Loads the CIQUAL 2025 CSV into a local SQLite database and provides ingredient lookup.

CIQUAL column mapping (French headers):
  alim_code       → unique food ID
  alim_nom_fr     → French food name
  Energie (kcal)  → calories
  Protéines       → protein
  Glucides        → carbohydrates
  Lipides         → fat
  Fibres          → fiber
  Sodium          → sodium (mg)
  Sucres          → sugars
"""
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.config import CIQUAL_CSV, CIQUAL_DB

# Mapping from cooking technique to CIQUAL cooking method keyword
TECHNIQUE_TO_CIQUAL_METHOD: dict[str, list[str]] = {
    "air_fryer": ["rôti", "grillé", "cuit au four"],
    "oven":      ["rôti", "cuit au four"],
    "grill":     ["grillé", "rôti"],
    "pan_fry":   ["poêlé", "sauté", "grillé"],
    "steamed":   ["vapeur", "cuit à la vapeur"],
    "boiled":    ["cuit à l'eau", "bouilli", "poché"],
}

# Ingredient categories that are "protein-type" (fallback to raw triggers high-severity warning)
PROTEIN_CATEGORIES = {"viande", "volaille", "poisson", "fruits de mer", "oeuf"}


@dataclass
class CiqualEntry:
    alim_code: int
    name_fr: str
    calories_kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float
    sodium_mg: float
    sugar_g: float


def build_db() -> None:
    """Download (or use cached) CIQUAL CSV and index it into SQLite."""
    if not CIQUAL_CSV.exists():
        raise FileNotFoundError(
            f"CIQUAL CSV not found at {CIQUAL_CSV}. "
            "Run: docker compose run app build-nutrition-db"
        )

    df = pd.read_csv(
        CIQUAL_CSV,
        sep=";",
        encoding="utf-8",
        decimal=",",
        na_values=["-", "traces", ""]
    )

    # Normalise column names (strip whitespace)
    df.columns = [c.strip() for c in df.columns]

    # Map French column names to internal names
    col_map = {
        "alim_code": "alim_code",
        "alim_nom_fr": "name_fr",
    }
    # Find nutrient columns by partial match (CIQUAL column names vary slightly by edition)
    for col in df.columns:
        cl = col.lower()
        if "nergie" in cl and "kcal" in cl:
            col_map[col] = "calories_kcal"
        elif "prot" in cl and col_map.get(col) is None:
            col_map[col] = "protein_g"
        elif "glucide" in cl and col_map.get(col) is None:
            col_map[col] = "carbs_g"
        elif "lipide" in cl and col_map.get(col) is None:
            col_map[col] = "fat_g"
        elif "fibre" in cl and col_map.get(col) is None:
            col_map[col] = "fiber_g"
        elif "sodium" in cl and col_map.get(col) is None:
            col_map[col] = "sodium_mg"
        elif "sucre" in cl and col_map.get(col) is None:
            col_map[col] = "sugar_g"

    needed = list(col_map.keys())
    df = df[[c for c in needed if c in df.columns]].rename(columns=col_map)
    df["name_fr_lower"] = df["name_fr"].str.lower().str.strip()

    # Fill missing nutrients with 0
    for col in ["calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg", "sugar_g"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    conn = sqlite3.connect(CIQUAL_DB)
    df.to_sql("ciqual", conn, if_exists="replace", index=False)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_name ON ciqual(name_fr_lower)")
    conn.commit()
    conn.close()
    print(f"CIQUAL DB built: {len(df)} entries → {CIQUAL_DB}")


def _get_conn() -> sqlite3.Connection:
    if not CIQUAL_DB.exists():
        raise FileNotFoundError(
            f"CIQUAL DB not found at {CIQUAL_DB}. "
            "Run: docker compose run app build-nutrition-db"
        )
    return sqlite3.connect(CIQUAL_DB)


def _row_to_entry(row: tuple) -> CiqualEntry:
    return CiqualEntry(
        alim_code=int(row[0]),
        name_fr=row[1],
        calories_kcal=float(row[2] or 0),
        protein_g=float(row[3] or 0),
        carbs_g=float(row[4] or 0),
        fat_g=float(row[5] or 0),
        fiber_g=float(row[6] or 0),
        sodium_mg=float(row[7] or 0),
        sugar_g=float(row[8] or 0),
    )


def lookup(
    ingredient_name: str,
    technique: str = "air_fryer",
) -> tuple[CiqualEntry | None, str]:
    """
    Look up an ingredient in CIQUAL using the fallback chain.
    Returns (entry | None, source_description).

    Fallback chain:
    1. Exact cooked match for the technique
    2. Sibling cooked techniques
    3. Any non-raw cooked entry
    4. Raw entry
    5. None (caller falls through to Open Food Facts)
    """
    conn = _get_conn()
    name = ingredient_name.lower().strip()
    cooked_methods = TECHNIQUE_TO_CIQUAL_METHOD.get(technique, ["rôti"])

    # Step 1 & 2: Try each cooked method for this technique
    for method in cooked_methods:
        row = _search(conn, name, method)
        if row:
            conn.close()
            return _row_to_entry(row), f"ciqual:{method}"

    # Step 3: Any non-raw entry
    row = _search_any_cooked(conn, name)
    if row:
        conn.close()
        return _row_to_entry(row), "ciqual:cooked_other"

    # Step 4: Raw entry
    row = _search(conn, name, "cru")
    if row is None:
        row = _search_base(conn, name)
    conn.close()
    if row:
        return _row_to_entry(row), "ciqual:raw"

    return None, "not_found"


def _search(conn: sqlite3.Connection, name: str, method_keyword: str) -> tuple | None:
    query = """
        SELECT alim_code, name_fr, calories_kcal, protein_g, carbs_g,
               fat_g, fiber_g, sodium_mg, sugar_g
        FROM ciqual
        WHERE name_fr_lower LIKE ? AND name_fr_lower LIKE ?
        ORDER BY LENGTH(name_fr)
        LIMIT 1
    """
    cur = conn.execute(query, (f"%{name}%", f"%{method_keyword}%"))
    return cur.fetchone()


def _search_any_cooked(conn: sqlite3.Connection, name: str) -> tuple | None:
    """Return any cooked entry (not 'cru') for the ingredient."""
    query = """
        SELECT alim_code, name_fr, calories_kcal, protein_g, carbs_g,
               fat_g, fiber_g, sodium_mg, sugar_g
        FROM ciqual
        WHERE name_fr_lower LIKE ? AND name_fr_lower NOT LIKE '%cru%'
        ORDER BY LENGTH(name_fr)
        LIMIT 1
    """
    cur = conn.execute(query, (f"%{name}%",))
    return cur.fetchone()


def _search_base(conn: sqlite3.Connection, name: str) -> tuple | None:
    """Broadest search — any entry that contains the ingredient name."""
    query = """
        SELECT alim_code, name_fr, calories_kcal, protein_g, carbs_g,
               fat_g, fiber_g, sodium_mg, sugar_g
        FROM ciqual
        WHERE name_fr_lower LIKE ?
        ORDER BY LENGTH(name_fr)
        LIMIT 1
    """
    cur = conn.execute(query, (f"%{name}%",))
    return cur.fetchone()
