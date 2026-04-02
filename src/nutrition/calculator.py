"""
Computes per-ingredient and per-serving nutrition using CIQUAL + Open Food Facts.
Attaches carb data to ingredients for use by diet rules in Stage 3.
"""
from typing import Literal

from src.models.nutrition import IngredientNutrition, NutritionInfo
from src.models.recipe import Ingredient, RecipeDraft
from src.nutrition import ciqual_loader, fallback

SERVINGS = 2


def calculate(draft: RecipeDraft, technique: str = "air_fryer") -> tuple[NutritionInfo, list[str]]:
    """
    Calculate per-serving nutrition for a recipe draft.
    Also attaches `_carbs_per_serving_g` to each ingredient for GI rule use.

    Returns:
        (NutritionInfo, list_of_warnings)
    """
    totals = {
        "calories_kcal": 0.0,
        "protein_g": 0.0,
        "carbs_g": 0.0,
        "fat_g": 0.0,
        "fiber_g": 0.0,
        "sodium_mg": 0.0,
        "sugar_g": 0.0,
    }
    sources_used: set[str] = set()
    missing_ingredients: list[str] = []
    all_warnings: list[str] = []

    for ing in draft.ingredients:
        ciqual_entry, ciqual_source = ciqual_loader.lookup(ing.canonical_name, technique)
        nutrients, source_label, warning = fallback.resolve(
            ing.canonical_name, technique, ciqual_source, ciqual_entry
        )

        if warning:
            all_warnings.append(warning)

        if nutrients is None:
            missing_ingredients.append(ing.name)
            ing.nutrition_source = "missing"
            object.__setattr__(ing, "_carbs_per_serving_g", None)
            continue

        factor = ing.quantity_g / 100.0
        for key in totals:
            totals[key] += nutrients[key] * factor

        ing.nutrition_source = source_label  # type: ignore[assignment]
        ing.ciqual_alim_code = ciqual_entry.alim_code if ciqual_entry else None
        sources_used.add(source_label)

        # Attach per-serving carbs for GI rule evaluation
        carbs_per_serving = (nutrients["carbs_g"] * factor) / SERVINGS
        object.__setattr__(ing, "_carbs_per_serving_g", carbs_per_serving)

    # Attach total carbs per serving to draft for Layer 4
    total_carbs_per_serving = totals["carbs_g"] / SERVINGS
    object.__setattr__(draft, "_total_carbs_per_serving_g", total_carbs_per_serving)

    # Determine source label
    if "missing" in sources_used or missing_ingredients:
        source: Literal["ciqual", "open_food_facts", "mixed", "fallback"] = "fallback"
        confidence: Literal["high", "medium", "low"] = "low"
    elif "open_food_facts" in sources_used and "ciqual" in sources_used:
        source = "mixed"
        confidence = "medium"
    elif "open_food_facts" in sources_used:
        source = "open_food_facts"
        confidence = "medium"
    else:
        source = "ciqual"
        confidence = "high"

    per_serving = NutritionInfo(
        calories_kcal=round(totals["calories_kcal"] / SERVINGS, 1),
        protein_g=round(totals["protein_g"] / SERVINGS, 1),
        carbs_g=round(totals["carbs_g"] / SERVINGS, 1),
        fat_g=round(totals["fat_g"] / SERVINGS, 1),
        fiber_g=round(totals["fiber_g"] / SERVINGS, 1),
        sodium_mg=round(totals["sodium_mg"] / SERVINGS, 1),
        sugar_g=round(totals["sugar_g"] / SERVINGS, 1),
        source=source,
        missing_ingredients=missing_ingredients,
        confidence=confidence,
    )
    return per_serving, all_warnings
