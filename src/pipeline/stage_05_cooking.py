"""
Stage 5 — Cooking Logic Validation (deterministic, no LLM).
Validates air fryer settings, step order, and quantity plausibility.
"""
from src.cooking.quantity_checker import check_quantities
from src.cooking.validator import validate_cooking
from src.models.recipe import AirFryerSettings, RecipeDraft


def run(draft: RecipeDraft, meal_type: str = "diner") -> tuple[RecipeDraft, list[str], list[str]]:
    """
    Returns (updated_draft, all_warnings, corrections).
    The returned draft has corrected AirFryerSettings if any corrections were made.
    """
    all_warnings: list[str] = []
    corrections: list[str] = []

    # Air fryer + step order validation
    cooking_result = validate_cooking(draft)
    all_warnings.extend(cooking_result.warnings)
    corrections.extend(cooking_result.corrections)

    # Update draft with corrected air fryer settings
    updated_draft = draft
    if cooking_result.corrected_air_fryer is not None:
        updated_draft = draft.model_copy(
            update={"air_fryer": cooking_result.corrected_air_fryer}
        )

    # Quantity plausibility
    qty_result = check_quantities(updated_draft, meal_type=meal_type)
    all_warnings.extend(qty_result.warnings)

    return updated_draft, all_warnings, corrections
