"""
Stage 4 — Nutrition Calculation.
Replaces any LLM-generated nutrition with CIQUAL/Open Food Facts values.
"""
from src.models.nutrition import NutritionInfo
from src.models.recipe import RecipeDraft
from src.nutrition.calculator import calculate


def run(draft: RecipeDraft, technique: str = "air_fryer") -> tuple[NutritionInfo, list[str]]:
    """
    Calculate nutrition for the recipe draft.
    Also attaches per-serving carb values to each ingredient for Stage 3 GI rules.
    Returns (NutritionInfo, warnings).
    """
    return calculate(draft, technique)
