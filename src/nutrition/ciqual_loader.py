"""
Loads the CIQUAL 2025 XML files into a local SQLite database and provides
ingredient lookup.

XML source files (in data/ciqual/):
  alim_*.xml   — food items (alim_code, alim_nom_fr)
  compo_*.xml  — nutrition values per food × nutrient (alim_code, const_code, teneur)
  const_*.xml  — nutrient definitions (const_code, const_nom_fr)

Matching strategy (query side):
  - Accent-insensitive (queries + a pre-computed ASCII column on the DB).
  - Apostrophe-aware tokenization, with light French suffix stemming, so
    `sucré` / `sucrée` / `sucres` all resolve to the same stem `sucr`.
  - Qualifier / negation / packaging words that CIQUAL omits are dropped
    during progressive relaxation (e.g. `non`, `sans`, `conserve`, `minimum`).
  - Numeric and percent tokens (`70%`, `350`) are stripped — never identifying.
  - Relaxation walks: full set → drop qualifiers → drop one trailing word
    at a time → head noun only.
"""
import re
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from datetime import datetime

from src.config import CIQUAL_ALIAS_DB, CIQUAL_DB, CIQUAL_XML_DIR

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
_NUTRIENT_CODES: dict[int, str] = {
    328:   "calories_kcal",
    25000: "protein_g",
    31000: "carbs_g",
    40000: "fat_g",
    34100: "fiber_g",
    10110: "sodium_mg",
    32000: "sugar_g",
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


# ── Text normalization ─────────────────────────────────────────

_STOPWORDS = {
    "de", "du", "des", "le", "la", "les", "l", "d", "et", "ou",
    "a", "au", "aux", "en", "un", "une",
}

# Noise words CIQUAL omits but the LLM keeps adding — dropped during relaxation.
_QUALIFIER_WORDS = {
    # polarity / packaging
    "sans", "avec", "non",
    # freshness / state
    "entier", "entiere", "frais", "fraiche", "surgele", "surgelee",
    "emballe", "emballee", "pele", "pelee", "ajoute", "ajoutee",
    "ajoutes", "ajoutees",
    # approximation qualifiers
    "minimum", "maximum", "environ", "type", "nature",
    # processing / cooking (tiered search already handles these)
    "cuit", "cuite", "cuits", "cuites", "cru", "crue",
    "conserve", "egoutte", "egouttee",
    # edge
    "poule", "vierge", "extra",
}

_NUMERIC_RE = re.compile(r"^\d+[%°]?$|^\d+[.,]\d+$")
_TOKEN_SPLIT_RE = re.compile(r"[^\wÀ-ÿ]+", re.UNICODE)


def _strip_accents(text: str) -> str:
    """Fold accents: 'sucré' -> 'sucre', 'égoutté' -> 'egoutte'."""
    nfd = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _stem(word: str) -> str:
    """Very light French suffix stripping so plurals/participles collapse.

    Applied after accent stripping. Keeps at least 3 chars.
    """
    suffixes = ("ements", "ement", "eres", "ere", "ees", "ies", "ees",
                "es", "er", "ee", "ez", "e", "s", "x")
    for suf in suffixes:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: -len(suf)]
    return word


def _normalize_words(name: str) -> list[str]:
    """Tokenize → fold accents → drop stopwords/numerics → stem.

    Example: "Haricot rouge, en conserve, égoutté"
      → ["haricot", "rouge", "conserve", "egoutte"]  (qualifiers dropped later)
    """
    folded = _strip_accents(name.lower())
    raw = [t for t in _TOKEN_SPLIT_RE.split(folded) if t]
    keep: list[str] = []
    for t in raw:
        if t in _STOPWORDS:
            continue
        if _NUMERIC_RE.match(t):
            continue
        if len(t) < 2:
            continue
        keep.append(_stem(t))
    return keep


# ── DB build ───────────────────────────────────────────────────

def _find_xml(prefix: str) -> Path:
    matches = sorted(
        p for p in CIQUAL_XML_DIR.iterdir()
        if p.name.startswith(prefix) and p.suffix == ".xml"
    )
    if not matches:
        raise FileNotFoundError(
            f"No file starting with '{prefix}' found in {CIQUAL_XML_DIR}."
        )
    return matches[-1]


def _parse_teneur(value: str | None) -> float:
    if not value or value.strip() in ("-", "traces", ""):
        return 0.0
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return 0.0


def build_db() -> None:
    """Parse CIQUAL XML files and index them into SQLite, including an
    accent-folded lowercase column used by the matcher."""
    if not CIQUAL_XML_DIR.exists():
        raise FileNotFoundError(f"CIQUAL XML directory not found at {CIQUAL_XML_DIR}.")

    alim_path = _find_xml("alim_2")
    alim_tree = ET.parse(alim_path)
    foods: dict[int, str] = {}
    for elem in alim_tree.iter("ALIM"):
        code_el = elem.find("alim_code")
        name_el = elem.find("alim_nom_fr")
        if code_el is not None and code_el.text and name_el is not None and name_el.text:
            foods[int(code_el.text.strip())] = name_el.text.strip()

    compo_path = _find_xml("compo_")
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

    conn = sqlite3.connect(CIQUAL_DB)
    conn.execute("DROP TABLE IF EXISTS ciqual")
    conn.execute("""
        CREATE TABLE ciqual (
            alim_code         INTEGER,
            name_fr           TEXT,
            calories_kcal     FLOAT,
            protein_g         FLOAT,
            carbs_g           FLOAT,
            fat_g             FLOAT,
            fiber_g           FLOAT,
            sodium_mg         FLOAT,
            sugar_g           FLOAT,
            name_fr_lower     TEXT,
            name_fr_norm      TEXT
        )
    """)

    rows = []
    for alim_code, name_fr in foods.items():
        nutri = nutrition.get(alim_code, {c: 0.0 for c in _NUTRIENT_COLUMNS})
        name_lower = name_fr.lower().strip()
        name_norm = _strip_accents(name_lower)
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
            name_lower,
            name_norm,
        ))

    conn.executemany(
        "INSERT INTO ciqual VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_name ON ciqual(name_fr_lower)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_name_norm ON ciqual(name_fr_norm)")
    conn.commit()
    conn.close()
    print(f"CIQUAL DB built: {len(rows)} entries → {CIQUAL_DB}")


# ── Lookup infrastructure ──────────────────────────────────────

def _ensure_name_fr_norm(conn: sqlite3.Connection) -> None:
    """Lazy in-place migration: add the accent-folded column if the DB pre-dates it."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(ciqual)").fetchall()}
    if "name_fr_norm" in cols:
        return
    conn.execute("ALTER TABLE ciqual ADD COLUMN name_fr_norm TEXT")
    rows = conn.execute("SELECT rowid, name_fr_lower FROM ciqual").fetchall()
    conn.executemany(
        "UPDATE ciqual SET name_fr_norm = ? WHERE rowid = ?",
        [(_strip_accents(name_lower or ""), rowid) for rowid, name_lower in rows],
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_name_norm ON ciqual(name_fr_norm)")
    conn.commit()


def _get_conn() -> sqlite3.Connection:
    if not CIQUAL_DB.exists():
        raise FileNotFoundError(
            f"CIQUAL DB not found at {CIQUAL_DB}. "
            "Run: docker compose run app build-nutrition-db"
        )
    conn = sqlite3.connect(CIQUAL_DB)
    _ensure_name_fr_norm(conn)
    return conn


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


_SELECT_COLS = """SELECT alim_code, name_fr, calories_kcal, protein_g, carbs_g,
               fat_g, fiber_g, sodium_mg, sugar_g FROM ciqual"""


def _word_clauses_and_params(words: list[str]) -> tuple[str, list[str]]:
    """Build WHERE clauses matching stemmed query words against name_fr_norm.

    Short words (≤3 chars after stemming) use word-boundary patterns to avoid
    substring false positives; longer words use substring LIKE.
    """
    parts: list[str] = []
    params: list[str] = []
    for w in words:
        if len(w) <= 3:
            parts.append(
                "(name_fr_norm LIKE ? OR name_fr_norm LIKE ? "
                "OR name_fr_norm LIKE ? OR name_fr_norm LIKE ?)"
            )
            params.extend([f"{w} %", f"{w},%", f"% {w} %", f"% {w},%"])
        else:
            parts.append("name_fr_norm LIKE ?")
            params.append(f"%{w}%")
    return " AND ".join(parts), params


def _run_query(conn: sqlite3.Connection, where: str, params: list[str]) -> tuple | None:
    query = f"{_SELECT_COLS}\nWHERE {where}\nORDER BY LENGTH(name_fr)\nLIMIT 1"
    return conn.execute(query, params).fetchone()


def _run_query_multi(conn: sqlite3.Connection, where: str, params: list[str], limit: int) -> list[tuple]:
    query = f"{_SELECT_COLS}\nWHERE {where}\nORDER BY LENGTH(name_fr)\nLIMIT {int(limit)}"
    return conn.execute(query, params).fetchall()


def _method_patterns(method: str) -> list[str]:
    """Accent-folded LIKE patterns for a cooking method phrase."""
    return [f"%{_strip_accents(method.lower())}%"]


# ── Search building blocks ─────────────────────────────────────

def _search(conn: sqlite3.Connection, name: str, method_keyword: str) -> tuple | None:
    words = _normalize_words(name)
    if not words:
        return None
    w_clauses, w_params = _word_clauses_and_params(words)
    patterns = _method_patterns(method_keyword)
    where = f"{w_clauses} AND name_fr_norm LIKE ?"
    params = w_params + patterns
    return _run_query(conn, where, params)


def _search_any_cooked(conn: sqlite3.Connection, name: str) -> tuple | None:
    words = _normalize_words(name)
    if not words:
        return None
    w_clauses, w_params = _word_clauses_and_params(words)
    where = f"{w_clauses} AND name_fr_norm NOT LIKE '%cru%'"
    return _run_query(conn, where, w_params)


def _search_relaxed_sequence(conn: sqlite3.Connection, words: list[str]) -> list[tuple]:
    """Try progressive relaxations; return the hits of the first non-empty tier.

    Order:
      1. Full word set.
      2. Drop qualifier words (post-stemming, so `ajoutes` is in the set).
      3. Drop one trailing word at a time until 1 word remains, or a hit.
    """
    if not words:
        return []

    # 1. Full set
    w_clauses, w_params = _word_clauses_and_params(words)
    rows = _run_query_multi(conn, w_clauses, w_params, 10)
    if rows:
        return rows

    # 2. Drop qualifiers
    core = [w for w in words if w not in _QUALIFIER_WORDS]
    if core and core != words:
        w_clauses, w_params = _word_clauses_and_params(core)
        rows = _run_query_multi(conn, w_clauses, w_params, 10)
        if rows:
            return rows
    else:
        core = words[:]  # nothing was qualifier — keep going from full set

    # 3. Progressive trailing-word drop (keep at least 1 word)
    while len(core) > 1:
        core = core[:-1]
        w_clauses, w_params = _word_clauses_and_params(core)
        rows = _run_query_multi(conn, w_clauses, w_params, 10)
        if rows:
            return rows

    return []


def _search_base(conn: sqlite3.Connection, name: str) -> tuple | None:
    """Single-row relaxed search used by `lookup()` (backward-compat)."""
    rows = _search_relaxed_sequence(conn, _normalize_words(name))
    return rows[0] if rows else None


# ── Public API ─────────────────────────────────────────────────

def lookup_candidates(
    ingredient_name: str,
    technique: str = "air_fryer",
    limit: int = 8,
) -> list[CiqualEntry]:
    """Return up to `limit` candidate CIQUAL rows ranked by tier, then name length.

    Tiers:
      1. Preferred cooked methods for the technique.
      2. Any other non-raw cooked row.
      3. Raw ("cru") row.
      4. Relaxed search (drop qualifiers → drop trailing words) — catches names
         CIQUAL abbreviates more aggressively than the LLM's canonical name.
      5. Head-noun-only search (broad last resort). Guarantees *something* for
         ingredients whose head noun exists in CIQUAL but whose full name is
         too specific.
    Duplicates (same alim_code) are removed while preserving tier order.
    """
    conn = _get_conn()
    try:
        words = _normalize_words(ingredient_name)
        if not words:
            return []
        w_clauses, w_params = _word_clauses_and_params(words)
        cooked_methods = TECHNIQUE_TO_CIQUAL_METHOD.get(technique, ["rôti"])

        collected: list[tuple] = []
        seen: set[int] = set()

        def _extend(rows: list[tuple]) -> None:
            for r in rows:
                code = int(r[0])
                if code in seen:
                    continue
                seen.add(code)
                collected.append(r)

        # Tier 1 — preferred cooked methods
        for method in cooked_methods:
            if len(collected) >= limit:
                break
            where = f"{w_clauses} AND name_fr_norm LIKE ?"
            params = w_params + _method_patterns(method)
            _extend(_run_query_multi(conn, where, params, limit))

        # Tier 2 — any other non-raw cooked entry
        if len(collected) < limit:
            where = f"{w_clauses} AND name_fr_norm NOT LIKE '%cru%'"
            _extend(_run_query_multi(conn, where, w_params, limit))

        # Tier 3 — raw
        if len(collected) < limit:
            where = f"{w_clauses} AND name_fr_norm LIKE ?"
            params = w_params + ["%cru%"]
            _extend(_run_query_multi(conn, where, params, limit))

        # Tier 4 — relaxed (qualifiers dropped, then trailing words dropped)
        if len(collected) < limit:
            _extend(_search_relaxed_sequence(conn, words))

        # Tier 5 — head noun only (guaranteed broad catch-all)
        if len(collected) < limit and words:
            w_clauses_one, w_params_one = _word_clauses_and_params(words[:1])
            _extend(_run_query_multi(conn, w_clauses_one, w_params_one, limit))

        return [_row_to_entry(r) for r in collected[:limit]]
    finally:
        conn.close()


def fetch_by_code(alim_code: int) -> CiqualEntry | None:
    """Fetch a single CIQUAL entry by its alim_code (used by the alias cache)."""
    conn = _get_conn()
    try:
        row = conn.execute(
            f"{_SELECT_COLS}\nWHERE alim_code = ?\nLIMIT 1",
            (int(alim_code),),
        ).fetchone()
        return _row_to_entry(row) if row else None
    finally:
        conn.close()


# ── Alias cache ────────────────────────────────────────────────
#
# Records the LLM's chosen alim_code per canonical_name so future lookups can
# short-circuit the matcher and keep picks consistent across runs.

def _alias_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(CIQUAL_ALIAS_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS alias (
            canonical_name TEXT PRIMARY KEY,
            alim_code      INTEGER NOT NULL,
            first_seen     TEXT NOT NULL,
            last_seen      TEXT NOT NULL,
            hit_count      INTEGER NOT NULL DEFAULT 1
        )
    """)
    return conn


def _alias_key(canonical_name: str) -> str:
    """Canonicalize the alias key — fold accents, lowercase, collapse whitespace."""
    return " ".join(_strip_accents(canonical_name.lower()).split())


def get_alias(canonical_name: str) -> int | None:
    """Return the cached alim_code for this canonical_name, or None."""
    key = _alias_key(canonical_name)
    if not key:
        return None
    conn = _alias_conn()
    try:
        row = conn.execute(
            "SELECT alim_code FROM alias WHERE canonical_name = ?", (key,)
        ).fetchone()
        return int(row[0]) if row else None
    finally:
        conn.close()


def register_alias(canonical_name: str, alim_code: int) -> None:
    """Record / refresh an alias. No-ops on empty name or non-positive code."""
    key = _alias_key(canonical_name)
    if not key or alim_code is None or int(alim_code) <= 0:
        return
    now = datetime.now().isoformat(timespec="seconds")
    conn = _alias_conn()
    try:
        existing = conn.execute(
            "SELECT alim_code, hit_count FROM alias WHERE canonical_name = ?", (key,)
        ).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO alias (canonical_name, alim_code, first_seen, last_seen, hit_count) "
                "VALUES (?, ?, ?, ?, 1)",
                (key, int(alim_code), now, now),
            )
        else:
            # Keep the first-stored alim_code (stable). Just bump hit_count + last_seen.
            conn.execute(
                "UPDATE alias SET last_seen = ?, hit_count = hit_count + 1 "
                "WHERE canonical_name = ?",
                (now, key),
            )
        conn.commit()
    finally:
        conn.close()


def lookup(
    ingredient_name: str,
    technique: str = "air_fryer",
) -> tuple[CiqualEntry | None, str]:
    """Legacy single-result lookup with a tiered fallback chain."""
    conn = _get_conn()
    try:
        cooked_methods = TECHNIQUE_TO_CIQUAL_METHOD.get(technique, ["rôti"])

        for method in cooked_methods:
            row = _search(conn, ingredient_name, method)
            if row:
                return _row_to_entry(row), f"ciqual:{method}"

        row = _search_any_cooked(conn, ingredient_name)
        if row:
            return _row_to_entry(row), "ciqual:cooked_other"

        row = _search(conn, ingredient_name, "cru")
        if row is None:
            row = _search_base(conn, ingredient_name)
        if row:
            return _row_to_entry(row), "ciqual:raw"

        return None, "not_found"
    finally:
        conn.close()
