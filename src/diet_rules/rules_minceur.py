"""
Minceur diet rules — per-meal-type calorie and macro thresholds.
All rules are post-nutrition only: they read `draft._nutrition` (NutritionInfo)
attached by Stage 4. If nutrition is not yet available, rules pass with a warning.
"""
import unicodedata
from typing import Literal

from src.diet_rules.base_rule import BaseDietRule
from src.models.diet import RuleResult
from src.models.recipe import RecipeDraft


def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn"
    )

MealType = Literal["petit-dejeuner", "dejeuner", "collation", "diner", "dessert"]

VALID_MEAL_TYPES: tuple[str, ...] = ("petit-dejeuner", "dejeuner", "collation", "diner", "dessert")

# Per-serving thresholds (1 person out of 2)
MINCEUR_THRESHOLDS: dict[str, dict[str, float]] = {
    "petit-dejeuner": {"calorie_max": 400, "fat_max": 12, "protein_min": 10, "fiber_min": 3},
    "dejeuner":       {"calorie_max": 600, "fat_max": 20, "protein_min": 20, "fiber_min": 5},
    "collation":      {"calorie_max": 250, "fat_max":  7, "protein_min":  5, "fiber_min": 2},
    "diner":          {"calorie_max": 550, "fat_max": 18, "protein_min": 15, "fiber_min": 4},
    "dessert":        {"calorie_max": 250, "fat_max": 10, "protein_min":  3, "fiber_min": 2},
}


def _get_nutrition(draft: RecipeDraft):  # type: ignore[return]
    """Return the NutritionInfo transient attribute set by Stage 4, or None."""
    return getattr(draft, "_nutrition", None)


class MinceurCalorieRule(BaseDietRule):
    """Blocking: calories per serving must not exceed the meal-type maximum."""

    def __init__(self, meal_type: str) -> None:
        self.meal_type = meal_type
        self._thresholds = MINCEUR_THRESHOLDS[meal_type]

    @property
    def name(self) -> str:
        return f"minceur-calories-{self.meal_type}"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        nutrition = _get_nutrition(draft)
        if nutrition is None:
            return self._ok([f"Minceur calories ({self.meal_type}) : données nutritionnelles non disponibles, vérification reportée."])
        limit = self._thresholds["calorie_max"]
        actual = nutrition.calories_kcal
        if actual > limit:
            return self._fail([
                f"Calories trop élevées pour {self.meal_type} : {actual:.0f} kcal/portion "
                f"(limite minceur : {limit:.0f} kcal)."
            ])
        return self._ok()

    def constraint_text(self) -> str:
        t = self._thresholds
        meal_label = self.meal_type.replace("-", " ").title()
        return (
            f"RÉGIME MINCEUR — Objectifs nutritionnels par portion ({meal_label}) :\n"
            f"• Calories : ≤ {t['calorie_max']:.0f} kcal (BLOQUANT)\n"
            f"• Lipides : ≤ {t['fat_max']:.0f} g (BLOQUANT)\n"
            f"• Protéines : ≥ {t['protein_min']:.0f} g recommandé\n"
            f"• Fibres : ≥ {t['fiber_min']:.0f} g recommandé\n"
            "Privilégier : viandes maigres, poissons, légumineuses, légumes non féculents, céréales complètes."
        )


class MinceurFatRule(BaseDietRule):
    """Blocking: fat per serving must not exceed the meal-type maximum."""

    def __init__(self, meal_type: str) -> None:
        self.meal_type = meal_type
        self._thresholds = MINCEUR_THRESHOLDS[meal_type]

    @property
    def name(self) -> str:
        return f"minceur-lipides-{self.meal_type}"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        nutrition = _get_nutrition(draft)
        if nutrition is None:
            return self._ok([f"Minceur lipides ({self.meal_type}) : données nutritionnelles non disponibles, vérification reportée."])
        limit = self._thresholds["fat_max"]
        actual = nutrition.fat_g
        if actual > limit:
            return self._fail([
                f"Lipides trop élevés pour {self.meal_type} : {actual:.1f} g/portion "
                f"(limite minceur : {limit:.0f} g)."
            ])
        return self._ok()


class MinceurProteinRule(BaseDietRule):
    """Warning only: protein per serving should meet the meal-type minimum."""

    def __init__(self, meal_type: str) -> None:
        self.meal_type = meal_type
        self._thresholds = MINCEUR_THRESHOLDS[meal_type]

    @property
    def name(self) -> str:
        return f"minceur-proteines-{self.meal_type}"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        nutrition = _get_nutrition(draft)
        if nutrition is None:
            return self._ok([f"Minceur protéines ({self.meal_type}) : données nutritionnelles non disponibles, vérification reportée."])
        target = self._thresholds["protein_min"]
        actual = nutrition.protein_g
        if actual < target:
            return self._ok([
                f"Protéines insuffisantes pour {self.meal_type} : {actual:.1f} g/portion "
                f"(objectif minceur : ≥ {target:.0f} g)."
            ])
        return self._ok()


class MinceurFiberRule(BaseDietRule):
    """Warning only: fiber per serving should meet the meal-type minimum."""

    def __init__(self, meal_type: str) -> None:
        self.meal_type = meal_type
        self._thresholds = MINCEUR_THRESHOLDS[meal_type]

    @property
    def name(self) -> str:
        return f"minceur-fibres-{self.meal_type}"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        nutrition = _get_nutrition(draft)
        if nutrition is None:
            return self._ok([f"Minceur fibres ({self.meal_type}) : données nutritionnelles non disponibles, vérification reportée."])
        target = self._thresholds["fiber_min"]
        actual = nutrition.fiber_g
        if actual < target:
            return self._ok([
                f"Fibres insuffisantes pour {self.meal_type} : {actual:.1f} g/portion "
                f"(objectif minceur : ≥ {target:.0f} g)."
            ])
        return self._ok()


class DessertNoErythritolRule(BaseDietRule):
    """Blocking: desserts must not contain erythritol (any form)."""

    @property
    def name(self) -> str:
        return "dessert-sans-erythritol"

    def evaluate(self, draft: RecipeDraft) -> RuleResult:
        violations: list[str] = []
        for ing in draft.ingredients:
            haystack = _strip_accents(f"{ing.name} {ing.canonical_name}".lower())
            if "erythritol" in haystack:
                violations.append(
                    f"Ingrédient interdit pour un dessert : '{ing.name}' "
                    f"(l'érythritol n'est pas autorisé dans les desserts de ce livre)."
                )
        if violations:
            return self._fail(violations)
        return self._ok()

    def constraint_text(self) -> str:
        return (
            "DESSERT — Érythritol strictement interdit (sous toutes ses formes, "
            "y compris mélanges érythritol + stévia). Utilise stévia pure, "
            "fruit du moine, fruits entiers, ou purée de fruits."
        )


def make_minceur_rules(meal_type: str) -> list[BaseDietRule]:
    """Factory: returns the minceur rule instances for the given meal type."""
    if meal_type not in VALID_MEAL_TYPES:
        raise ValueError(
            f"Type de repas '{meal_type}' non reconnu. "
            f"Valeurs acceptées : {list(VALID_MEAL_TYPES)}"
        )
    rules: list[BaseDietRule] = [
        MinceurCalorieRule(meal_type),
        MinceurFatRule(meal_type),
        MinceurProteinRule(meal_type),
        MinceurFiberRule(meal_type),
    ]
    if meal_type == "dessert":
        rules.append(DessertNoErythritolRule())
    return rules
