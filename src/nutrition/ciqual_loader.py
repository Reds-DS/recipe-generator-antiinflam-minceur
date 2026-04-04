"""
Loads the CIQUAL 2025 XML files into a local SQLite database and provides ingredient lookup.

XML source files (in data/ciqual/):
  alim_*.xml   — food items (alim_code, alim_nom_fr)
  compo_*.xml  — nutrition values per food × nutrient (alim_code, const_code, teneur)
  const_*.xml  — nutrient definitions (const_code, const_nom_fr)
"""
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from src.config import CIQUAL_DB, CIQUAL_XML_DIR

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

# CIQUAL nutrient codes → internal column names
# Verified against const_2025_11_03.xml definitions
_NUTRIENT_CODES: dict[int, str] = {
    328:   "calories_kcal",   # Energie, Règlement UE N° 1169/2011 (kcal/100 g)
    25000: "protein_g",       # Protéines, N x facteur de Jones (g/100 g)
    31000: "carbs_g",         # Glucides (g/100 g)
    40000: "fat_g",           # Lipides (g/100 g)
    34100: "fiber_g",         # Fibres alimentaires (g/100 g)
    10110: "sodium_mg",       # Sodium (mg/100 g)
    32000: "sugar_g",         # Sucres (g/100 g)
}

_NUTRIENT_COLUMNS = list(_NUTRIENT_CODES.values())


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


def _find_xml(prefix: str) -> Path:
    """
    Find a single XML file whose name starts with the given prefix.
    Uses exact prefix matching to avoid collisions (e.g. 'alim_2' won't match 'alim_grp_2').
    """
    matches = sorted(
        p for p in CIQUAL_XML_DIR.iterdir()
        if p.name.startswith(prefix) and p.suffix == ".xml"
    )
    if not matches:
        raise FileNotFoundError(
            f"No file starting with '{prefix}' found in {CIQUAL_XML_DIR}. "
            "Ensure CIQUAL XML files are placed in data/ciqual/."
        )
    return matches[-1]  # latest version if multiple


def _parse_teneur(value: str | None) -> float:
    """Convert a CIQUAL teneur value to float. Handles comma decimals, '-', 'traces'."""
    if not value or value.strip() in ("-", "traces", ""):
        return 0.0
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return 0.0


def build_db() -> None:
    """Parse CIQUAL XML files and index them into SQLite."""
    if not CIQUAL_XML_DIR.exists():
        raise FileNotFoundError(
            f"CIQUAL XML directory not found at {CIQUAL_XML_DIR}. "
            "Place CIQUAL XML files in data/ciqual/."
        )

    # 1. Parse food items: alim_code → name_fr
    alim_path = _find_xml("alim_2")
    alim_tree = ET.parse(alim_path)
    foods: dict[int, str] = {}
    for elem in alim_tree.iter("ALIM"):
        code_el = elem.find("alim_code")
        name_el = elem.find("alim_nom_fr")
        if code_el is not None and code_el.text and name_el is not None and name_el.text:
            foods[int(code_el.text.strip())] = name_el.text.strip()

    # 2. Parse composition: collect nutrient values per food
    compo_path = _find_xml("compo_")
    # nutrition[alim_code][column_name] = value
    nutrition: dict[int, dict[str, float]] = {}
    target_codes = set(_NUTRIENT_CODES.keys())

    compo_tree = ET.parse(compo_path)
    for elem in compo_tree.iter("COMPO"):
        alim_code_el = elem.find("alim_code")
        const_code_el = elem.find("const_code")
        teneur_el = elem.find("teneur")

        if alim_code_el is None or const_code_el is None:
            continue

        try:
            const_code = int(const_code_el.text.strip())  # type: ignore[union-attr]
        except (ValueError, TypeError, AttributeError):
            continue

        if const_code not in target_codes:
            continue

        try:
            alim_code = int(alim_code_el.text.strip())  # type: ignore[union-attr]
        except (ValueError, TypeError, AttributeError):
            continue

        col_name = _NUTRIENT_CODES[const_code]
        raw_text = teneur_el.text.strip() if teneur_el is not None and teneur_el.text else None
        value = _parse_teneur(raw_text)

        if alim_code not in nutrition:
            nutrition[alim_code] = {c: 0.0 for c in _NUTRIENT_COLUMNS}
        nutrition[alim_code][col_name] = value

    # 3. Build SQLite rows
    conn = sqlite3.connect(CIQUAL_DB)
    conn.execute("DROP TABLE IF EXISTS ciqual")
    conn.execute("""
        CREATE TABLE ciqual (
            alim_code       INTEGER,
            name_fr         TEXT,
            calories_kcal   FLOAT,
            protein_g       FLOAT,
            carbs_g         FLOAT,
            fat_g           FLOAT,
            fiber_g         FLOAT,
            sodium_mg       FLOAT,
            sugar_g         FLOAT,
            name_fr_lower   TEXT
        )
    """)

    rows = []
    for alim_code, name_fr in foods.items():
        nutri = nutrition.get(alim_code, {c: 0.0 for c in _NUTRIENT_COLUMNS})
        rows.append((
            alim_code,
            name_fr,
            nutri.get("calories_kcal", 0.0),
            nutri.get("protein_g", 0.0),
            nutri.get("carbs_g", 0.0),
            nutri.get("fat_g", 0.0),
            nutri.get("fiber_g", 0.0),
            nutri.get("sodium_mg", 0.0),
            nutri.get("sugar_g", 0.0),
            name_fr.lower().strip(),
        ))

    conn.executemany(
        "INSERT INTO ciqual VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_name ON ciqual(name_fr_lower)")
    conn.commit()
    conn.close()
    print(f"CIQUAL DB built: {len(rows)} entries → {CIQUAL_DB}")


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


_STOPWORDS = {"de", "du", "des", "le", "la", "les", "l", "d", "et", "ou", "à", "au", "aux", "en", "un", "une"}

# Qualifiers the LLM may add that CIQUAL often omits — dropped during relaxation
_QUALIFIER_WORDS = {"sans", "avec", "entier", "entière", "frais", "fraîche", "poule", "vierge", "extra"}

_SELECT_COLS = """SELECT alim_code, name_fr, calories_kcal, protein_g, carbs_g,
               fat_g, fiber_g, sodium_mg, sugar_g FROM ciqual"""


def _normalize_words(name: str) -> list[str]:
    """Split a name into searchable keywords, dropping short filler words."""
    words = name.lower().replace(",", " ").split()
    return [w for w in words if w not in _STOPWORDS and len(w) > 1]


def _word_clauses_and_params(words: list[str]) -> tuple[str, list[str]]:
    """Build WHERE clauses for word-based matching.

    Short words (≤4 chars) use boundary-aware patterns to avoid substring
    false positives (e.g. 'sel' matching 'selle', 'oeuf' matching 'boeuf').
    Matches word at start of string OR preceded by a delimiter (space/comma).
    """
    parts: list[str] = []
    params: list[str] = []
    for w in words:
        if len(w) <= 4:
            # Match at start of name OR after a delimiter, followed by a non-alpha boundary
            # e.g. "sel " or "sel," but not "selle"
            parts.append(
                "(name_fr_lower LIKE ? OR name_fr_lower LIKE ? "
                "OR name_fr_lower LIKE ? OR name_fr_lower LIKE ?)"
            )
            params.extend([f"{w} %", f"{w},%", f"% {w} %", f"% {w},%"])
        else:
            parts.append("name_fr_lower LIKE ?")
            params.append(f"%{w}%")
    return " AND ".join(parts), params


def _run_query(conn: sqlite3.Connection, where: str, params: list[str]) -> tuple | None:
    query = f"{_SELECT_COLS}\nWHERE {where}\nORDER BY LENGTH(name_fr)\nLIMIT 1"
    return conn.execute(query, params).fetchone()


def _search(conn: sqlite3.Connection, name: str, method_keyword: str) -> tuple | None:
    words = _normalize_words(name)
    w_clauses, w_params = _word_clauses_and_params(words)
    where = f"{w_clauses} AND name_fr_lower LIKE ?"
    params = w_params + [f"%{method_keyword}%"]
    return _run_query(conn, where, params)


def _search_any_cooked(conn: sqlite3.Connection, name: str) -> tuple | None:
    """Return any cooked entry (not 'cru') for the ingredient."""
    words = _normalize_words(name)
    w_clauses, w_params = _word_clauses_and_params(words)
    where = f"{w_clauses} AND name_fr_lower NOT LIKE '%cru%'"
    return _run_query(conn, where, w_params)


def _search_base(conn: sqlite3.Connection, name: str) -> tuple | None:
    """Broadest search with progressive relaxation.

    Tries all words first. If no match, drops qualifier words one at a time
    (e.g. 'sans', 'entier', 'poule') to widen the search.
    Keeps at least the first word (the core ingredient).
    """
    words = _normalize_words(name)
    # Try full set first
    w_clauses, w_params = _word_clauses_and_params(words)
    row = _run_query(conn, w_clauses, w_params)
    if row:
        return row

    # Progressive relaxation: drop qualifier words from the end
    core = [w for w in words if w not in _QUALIFIER_WORDS]
    if core != words and len(core) >= 1:
        w_clauses, w_params = _word_clauses_and_params(core)
        row = _run_query(conn, w_clauses, w_params)
        if row:
            return row

    # Last resort: first word only (the ingredient name itself)
    if len(words) > 1:
        w_clauses, w_params = _word_clauses_and_params(words[:1])
        return _run_query(conn, w_clauses, w_params)

    return None
