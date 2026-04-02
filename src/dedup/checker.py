"""
Deduplication checker — prevents generating near-duplicate recipes.
Uses SQLite fingerprint store.
"""
import hashlib
import sqlite3
from dataclasses import dataclass

from src.config import DEDUP_DB
from src.models.recipe import Recipe


@dataclass
class DedupResult:
    is_duplicate: bool
    reason: str = ""


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DEDUP_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS recipes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            ingredient_fingerprint TEXT NOT NULL,
            diet_tags TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def _ingredient_fingerprint(recipe: Recipe) -> str:
    names = sorted(i.canonical_name.lower() for i in recipe.ingredients)
    return hashlib.sha256("|".join(names).encode()).hexdigest()


def _trigram_similarity(a: str, b: str) -> float:
    def trigrams(s: str) -> set[str]:
        s = s.lower()
        return {s[i:i+3] for i in range(len(s) - 2)}
    t_a, t_b = trigrams(a), trigrams(b)
    if not t_a or not t_b:
        return 0.0
    return len(t_a & t_b) / len(t_a | t_b)


def check(recipe: Recipe) -> DedupResult:
    conn = _get_conn()
    fingerprint = _ingredient_fingerprint(recipe)
    diet_str = ",".join(sorted(recipe.diet_tags))

    # 1. Exact title match
    cur = conn.execute("SELECT id FROM recipes WHERE title = ?", (recipe.title,))
    if cur.fetchone():
        conn.close()
        return DedupResult(is_duplicate=True, reason=f"Titre identique : '{recipe.title}'")

    # 2. Same ingredient fingerprint + same diet
    cur = conn.execute(
        "SELECT title FROM recipes WHERE ingredient_fingerprint = ? AND diet_tags = ?",
        (fingerprint, diet_str),
    )
    row = cur.fetchone()
    if row:
        conn.close()
        return DedupResult(
            is_duplicate=False,
            reason=f"Avertissement : ingrédients similaires à '{row[0]}' (même régime).",
        )

    # 3. Title trigram similarity
    cur = conn.execute("SELECT title FROM recipes WHERE diet_tags = ?", (diet_str,))
    for (existing_title,) in cur.fetchall():
        sim = _trigram_similarity(recipe.title, existing_title)
        if sim > 0.7:
            conn.close()
            return DedupResult(
                is_duplicate=False,
                reason=f"Avertissement : titre similaire à '{existing_title}' (similarité {sim:.0%}).",
            )

    conn.close()
    return DedupResult(is_duplicate=False)


def register(recipe: Recipe) -> None:
    """Add recipe to the dedup store after generation."""
    conn = _get_conn()
    conn.execute(
        "INSERT OR IGNORE INTO recipes (id, title, ingredient_fingerprint, diet_tags, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            recipe.id,
            recipe.title,
            _ingredient_fingerprint(recipe),
            ",".join(sorted(recipe.diet_tags)),
            recipe.created_at.isoformat(),
        ),
    )
    conn.commit()
    conn.close()
