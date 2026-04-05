"""
Deduplication checker — prevents generating near-duplicate recipes.
Uses SQLite fingerprint store.
"""
import hashlib
import sqlite3
from collections import Counter
from dataclasses import dataclass, field

from pathlib import Path

from src.config import DEDUP_DB
from src.models.recipe import Recipe


@dataclass
class DedupResult:
    is_duplicate: bool
    reason: str = ""


@dataclass
class DiversityResult:
    is_diverse: bool
    reason: str = ""


@dataclass
class ExistingSummary:
    """Concise summary of existing recipes for injection into ideation prompt."""
    main_ingredients: Counter[str] = field(default_factory=Counter)
    cuisine_styles: Counter[str] = field(default_factory=Counter)
    titles: list[str] = field(default_factory=list)
    total: int = 0

    def to_prompt_block(self) -> str:
        if self.total == 0:
            return ""
        lines = [
            f"\nRECETTES DÉJÀ DANS LE LIVRE ({self.total} recettes) — DIVERSITÉ OBLIGATOIRE :",
        ]
        if self.main_ingredients:
            top = self.main_ingredients.most_common(15)
            items = ", ".join(f"{name} ({n}x)" for name, n in top)
            lines.append(f"- Ingrédients principaux déjà utilisés : {items}")
        if self.cuisine_styles:
            top = self.cuisine_styles.most_common(10)
            items = ", ".join(f"{name} ({n}x)" for name, n in top)
            lines.append(f"- Styles culinaires déjà utilisés : {items}")
        lines.append(
            "Tu DOIS proposer un ingrédient principal DIFFÉRENT de ceux listés ci-dessus. "
            "Privilégie la variété de saveurs, de techniques et de cuisines."
        )
        return "\n".join(lines)


def _get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or DEDUP_DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS recipes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            ingredient_fingerprint TEXT NOT NULL,
            diet_tags TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS recipe_meta (
            id TEXT PRIMARY KEY,
            main_ingredient TEXT NOT NULL,
            cuisine_style TEXT NOT NULL DEFAULT '',
            ingredients_sketch TEXT NOT NULL DEFAULT ''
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


def check(recipe: Recipe, db_path: Path | None = None) -> DedupResult:
    conn = _get_conn(db_path)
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


def get_existing_summary(db_path: Path | None = None) -> ExistingSummary:
    """Build a concise summary of all existing recipes for diversity guidance."""
    conn = _get_conn(db_path)
    summary = ExistingSummary()

    cur = conn.execute("SELECT title FROM recipes")
    for (title,) in cur.fetchall():
        summary.titles.append(title)
    summary.total = len(summary.titles)

    cur = conn.execute("SELECT main_ingredient, cuisine_style FROM recipe_meta")
    for main_ing, style in cur.fetchall():
        summary.main_ingredients[main_ing.lower()] += 1
        if style:
            summary.cuisine_styles[style.lower()] += 1

    conn.close()
    return summary


def check_diversity(
    main_ingredient: str,
    ingredients_sketch: list[str],
    db_path: Path | None = None,
) -> DiversityResult:
    """Check whether a proposed recipe idea is diverse enough vs existing recipes."""
    conn = _get_conn(db_path)

    # 1. Main ingredient already used 3+ times → not diverse
    cur = conn.execute(
        "SELECT COUNT(*) FROM recipe_meta WHERE LOWER(main_ingredient) = ?",
        (main_ingredient.lower(),),
    )
    count = cur.fetchone()[0]
    if count >= 3:
        conn.close()
        return DiversityResult(
            is_diverse=False,
            reason=f"'{main_ingredient}' déjà utilisé {count} fois. Propose un autre ingrédient principal.",
        )

    # 2. Ingredient sketch overlap > 60% with any existing recipe
    sketch_set = {s.lower() for s in ingredients_sketch}
    cur = conn.execute("SELECT id, ingredients_sketch FROM recipe_meta")
    for _, existing_sketch_str in cur.fetchall():
        if not existing_sketch_str:
            continue
        existing_set = {s.strip().lower() for s in existing_sketch_str.split("|")}
        if not sketch_set or not existing_set:
            continue
        overlap = len(sketch_set & existing_set) / len(sketch_set | existing_set)
        if overlap > 0.6:
            conn.close()
            return DiversityResult(
                is_diverse=False,
                reason=f"Ingrédients trop similaires à une recette existante (similarité {overlap:.0%}). Propose des ingrédients différents.",
            )

    conn.close()
    return DiversityResult(is_diverse=True)


def register(recipe: Recipe, main_ingredient: str = "", cuisine_style: str = "",
             ingredients_sketch: list[str] | None = None, db_path: Path | None = None) -> None:
    """Add recipe to the dedup store after generation."""
    conn = _get_conn(db_path)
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
    sketch_str = "|".join(ingredients_sketch) if ingredients_sketch else ""
    conn.execute(
        "INSERT OR IGNORE INTO recipe_meta (id, main_ingredient, cuisine_style, ingredients_sketch) "
        "VALUES (?, ?, ?, ?)",
        (recipe.id, main_ingredient, cuisine_style, sketch_str),
    )
    conn.commit()
    conn.close()
