"""
Low-GI diet rules — four validation layers.
Source: Atkinson et al. (2021) International GI Tables.
"""
import json

from src.config import GI_TABLE
from src.diet_rules.base_rule import BaseDietRule
from src.models.diet import RuleResult
from src.models.recipe import Ingredient, RecipeDraft

SERVINGS = 2

# Layer 1: unconditionally forbidden regardless of quantity
FORBIDDEN_INGREDIENTS: set[str] = {
    "riz blanc", "riz blanc cuit", "pain blanc", "baguette", "pain de mie",
    "sucre blanc", "sucre roux", "sucre",
    "sirop de glucose", "sirop de maïs", "fécule de maïs", "maïzena",
    "pâtes blanches", "spaghetti blancs", "tagliatelles blanches",
    "farine blanche", "farine de blé raffinée", "riz soufflé",
    "corn flakes", "céréales soufflées",
}

# Potato: allowed only in very small amounts — checked separately
POTATO_MAX_G_PER_PERSON = 80.0

# GI thresholds
GI_BLOCKING = 70
GI_WARNING_LOW = 56
GI_WARNING_HIGH = 69

# Glycemic Load thresholds (per serving)
GL_MEDIUM_INGREDIENT = 5    # Layer 2: medium-GI ingredient GL threshold
GL_RECIPE_OK = 10           # Layer 3: whole-recipe GL threshold — allowed
GL_RECIPE_WARNING = 19      # Layer 3: whole-recipe GL threshold — warning limit
CARBS_MAX_PER_SERVING = 45  # Layer 4: total carb safety net (g)


def _load_gi_table() -> dict[str, int]:
    with open(GI_TABLE, encoding="utf-8") as f:
        raw = json.load(f)
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def _lookup_gi(canonical_name: str, gi_table: dict[str, int]) -> tuple[int | None, str]:
    """
    Case-insensitive lookup with partial matching.
    Returns (gi_value, warning_message).

    When multiple entries match (ambiguous canonical name like "riz"),
    returns the highest GI — conservative approach for a low-GI cookbook —
    and emits a warning so the ambiguity is logged against the recipe.
    """
    name = canonical_name.lower()
    if name in gi_table:
        return gi_table[name], ""
    matches = {key: gi for key, gi in gi_table.items() if key in name or name in key}
    if not matches:
        return None, ""
    if len(matches) == 1:
        return next(iter(matches.values())), ""
    # Ambiguous — multiple entries match
    max_gi = max(matches.values())
    matched_keys = ", ".join(f"'{k}' (IG {v})" for k, v in sorted(matches.items()))
    warning = (
        f"Ambiguïté IG pour '{canonical_name}' : {len(matches)} correspondances trouvées "
        f"[{matched_keys}]. "
        f"IG le plus élevé retenu ({max_gi}) par précaution — vérification manuelle recommandée."
    )
    return max_gi, warning


def _leads_with_forbidden(name: str) -> bool:
    """
    Returns True only if the canonical name starts with a forbidden term.
    A forbidden term must appear at the very beginning of the name, optionally
    followed by a space, comma, or end of string — never in the middle or end.

    This prevents false positives where a forbidden word appears as a qualifier
    rather than as the main ingredient:
      "sucre blanc"             → blocked  (starts with "sucre")
      "sirop d'agave sans sucre"→ passes   (starts with "sirop")
      "pâtes blanches de konjac"→ blocked  (starts with "pâtes blanches")
      "vinaigre de riz blanc"   → passes   (starts with "vinaigre")
    """
    for forbidden in FORBIDDEN_INGREDIENTS:
        if name == forbidden:
            return True
        if name.startswith(forbidden + " ") or name.startswith(forbidden + ","):
            return True
    return False


class LowGIForbiddenIngredientRule(BaseDietRule):
    """Layer 1 — Hard block on unconditionally forbidden high-GI ingredients."""

    @property
    def name(self) -> str:
        return "low_gi_forbidden_ingredient"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        violations: list[str] = []
        for ing in draft.ingredients:
            name = ing.canonical_name.lower()
            if _leads_with_forbidden(name):
                violations.append(
                    f"Ingrédient interdit (index glycémique élevé) : '{ing.name}'."
                )
            # Potato check
            if "pomme de terre" in name:
                per_person = ing.quantity_g / SERVINGS
                if per_person > POTATO_MAX_G_PER_PERSON:
                    violations.append(
                        f"'{ing.name}' : {per_person:.0f}g/personne dépasse la limite "
                        f"de {POTATO_MAX_G_PER_PERSON}g/personne pour un régime low-GI."
                    )
        if violations:
            return self._fail(violations)
        return self._ok()

    def constraint_text(self) -> str:
        """Returns the constraint text to inject into the LLM system prompt."""
        forbidden_str = ", ".join(sorted(FORBIDDEN_INGREDIENTS))
        return (
            f"RÉGIME LOW-GI — Ingrédients strictement interdits : {forbidden_str}. "
            f"Les pommes de terre sont limitées à {POTATO_MAX_G_PER_PERSON}g par personne maximum."
        )


class LowGIGlycemicIndexRule(BaseDietRule):
    """
    Layer 2 — Three-tier GI check per ingredient.
    GI ≥ 70 → blocking. GI 56-69 → warning unless GL ≤ 5/serving. GI ≤ 55 → allowed.
    Requires nutrition data (runs after Stage 4).
    """

    @property
    def name(self) -> str:
        return "low_gi_glycemic_index"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        gi_table = _load_gi_table()
        violations: list[str] = []
        warnings: list[str] = []

        for ing in draft.ingredients:
            gi, ambiguity_warning = _lookup_gi(ing.canonical_name, gi_table)
            if ambiguity_warning:
                warnings.append(ambiguity_warning)

            if gi is None:
                warnings.append(
                    f"'{ing.name}' : index glycémique inconnu — à vérifier manuellement."
                )
                continue

            if gi >= GI_BLOCKING:
                violations.append(
                    f"'{ing.name}' : IG={gi} ≥ {GI_BLOCKING} (IG élevé — interdit)."
                )
            elif GI_WARNING_LOW <= gi <= GI_WARNING_HIGH:
                # Compute ingredient GL per serving using carbs from nutrition data
                carbs_per_serving = _get_ingredient_carbs_per_serving(ing)
                if carbs_per_serving is not None:
                    gl = (gi * carbs_per_serving) / 100
                    if gl > GL_MEDIUM_INGREDIENT:
                        violations.append(
                            f"'{ing.name}' : IG={gi} (modéré) avec CG={gl:.1f}/portion "
                            f"> {GL_MEDIUM_INGREDIENT} — quantité trop importante."
                        )
                    else:
                        warnings.append(
                            f"'{ing.name}' : IG={gi} (modéré) mais CG={gl:.1f}/portion "
                            f"≤ {GL_MEDIUM_INGREDIENT} — quantité acceptable."
                        )
                else:
                    warnings.append(
                        f"'{ing.name}' : IG={gi} (modéré) — données glucides manquantes "
                        "pour calculer la charge glycémique."
                    )

        if violations:
            return self._fail(violations, warnings)
        return self._ok(warnings)


def _get_ingredient_carbs_per_serving(ing: Ingredient) -> float | None:
    """Extract per-serving carbs from the ingredient's attached nutrition data if available."""
    # Nutrition is stored on the ingredient via the NutritionInfo attached during Stage 4
    # At this stage, carbs_g may be attached as a transient attribute set by the calculator
    carbs = getattr(ing, "_carbs_per_serving_g", None)
    return carbs


class LowGIGlycemicLoadRule(BaseDietRule):
    """
    Layer 3 — Whole-recipe Glycemic Load check.
    GL = Σ(GI_i × carbs_g_i_per_serving) / 100
    Requires nutrition data (runs after Stage 4).
    """

    @property
    def name(self) -> str:
        return "low_gi_glycemic_load"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        gi_table = _load_gi_table()
        total_gl: float = 0.0
        missing: list[str] = []
        warnings: list[str] = []

        for ing in draft.ingredients:
            gi, ambiguity_warning = _lookup_gi(ing.canonical_name, gi_table)
            if ambiguity_warning:
                warnings.append(ambiguity_warning)
            carbs = getattr(ing, "_carbs_per_serving_g", None)

            if gi is None or carbs is None:
                missing.append(ing.name)
                continue
            total_gl += (gi * carbs) / 100

        if missing:
            missing_note = f"données manquantes pour : {', '.join(missing)}"
            if total_gl > GL_RECIPE_OK:
                return self._fail(
                    [f"CG totale estimée {total_gl:.1f} > {GL_RECIPE_OK} ({missing_note})."],
                    warnings,
                )
            return self._ok(warnings + [f"CG totale : {total_gl:.1f} ({missing_note})."])

        if total_gl >= GL_RECIPE_WARNING:
            return self._fail(
                [f"Charge glycémique totale {total_gl:.1f}/portion ≥ {GL_RECIPE_WARNING} (élevée)."],
                warnings,
            )
        if total_gl > GL_RECIPE_OK:
            return self._ok(warnings + [
                f"Charge glycémique {total_gl:.1f}/portion (modérée, entre "
                f"{GL_RECIPE_OK} et {GL_RECIPE_WARNING})."
            ])
        return self._ok(warnings if warnings else None)


class LowGITotalCarbRule(BaseDietRule):
    """
    Layer 4 — Total carbohydrate safety net.
    Total carbs ≤ 45g/serving regardless of GI values.
    Requires nutrition data (runs after Stage 4).
    """

    @property
    def name(self) -> str:
        return "low_gi_total_carbs"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        total_carbs = getattr(draft, "_total_carbs_per_serving_g", None)
        if total_carbs is None:
            return self._ok(["Données glucides totales non disponibles — vérification ignorée."])
        if total_carbs > CARBS_MAX_PER_SERVING:
            return self._fail(
                [f"Glucides totaux {total_carbs:.1f}g/portion > {CARBS_MAX_PER_SERVING}g "
                 "(limite low-GI dépassée)."]
            )
        return self._ok()
