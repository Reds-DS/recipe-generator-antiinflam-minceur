"""
Stage 5a — Air fryer settings validator and step-order checker.
Pure code, no LLM.
"""
from dataclasses import dataclass

from src.cooking.air_fryer_table import AirFryerBaseline, find_baseline
from src.models.recipe import AirFryerSettings, RecipeDraft


@dataclass
class CookingValidationResult:
    passed: bool
    warnings: list[str]
    corrections: list[str]
    corrected_air_fryer: AirFryerSettings | None = None


# Keywords that signal a prep action (must come before cooking steps)
_PREP_KEYWORDS = [
    "couper", "émincer", "hacher", "éplucher", "laver", "mélanger", "mariner",
    "assaisonner", "préparer", "rincer", "égoutter", "sécher", "râper",
]
_COOK_KEYWORDS = [
    "cuire", "chauffer", "faire revenir", "frire", "griller", "rôtir",
    "préchauffer", "placer dans", "mettre dans", "enfourner",
]


def validate_step_order(instructions: list[str]) -> list[str]:
    """Return a list of warnings if prep steps appear after cooking steps."""
    warnings: list[str] = []
    cooking_started = False
    for i, step in enumerate(instructions, 1):
        step_lower = step.lower()
        is_cooking = any(kw in step_lower for kw in _COOK_KEYWORDS)
        is_prep = any(kw in step_lower for kw in _PREP_KEYWORDS)
        if is_cooking:
            cooking_started = True
        if cooking_started and is_prep and not is_cooking:
            warnings.append(
                f"Étape {i} : action de préparation ('{step[:60]}...') après le début de cuisson."
            )
    return warnings


def validate_air_fryer(
    settings: AirFryerSettings,
    main_ingredient_key: str,
    total_weight_g: float,
) -> tuple[AirFryerSettings, list[str], list[str]]:
    """
    Validate and auto-correct air fryer settings against the baseline table.
    Returns (corrected_settings, warnings, corrections).
    """
    warnings: list[str] = []
    corrections: list[str] = []
    baseline: AirFryerBaseline | None = find_baseline(main_ingredient_key)

    if baseline is None:
        warnings.append(
            f"Aucune baseline air fryer trouvée pour '{main_ingredient_key}'. "
            "Paramètres non validés."
        )
        return settings, warnings, corrections

    corrected = settings.model_copy()
    temp = settings.temperature_c
    time = settings.cooking_time_min

    # Temperature correction
    if temp < baseline.temp_c_min:
        corrections.append(
            f"Température {temp}°C trop basse pour '{main_ingredient_key}' "
            f"(min recommandé : {baseline.temp_c_min}°C). Corrigée à {baseline.temp_c_min}°C."
        )
        corrected = corrected.model_copy(update={"temperature_c": baseline.temp_c_min})
    elif temp > baseline.temp_c_max:
        corrections.append(
            f"Température {temp}°C trop élevée pour '{main_ingredient_key}' "
            f"(max recommandé : {baseline.temp_c_max}°C). Corrigée à {baseline.temp_c_max}°C."
        )
        corrected = corrected.model_copy(update={"temperature_c": baseline.temp_c_max})

    # Time correction
    min_time = baseline.time_min_per_100g * total_weight_g / 100
    max_time = baseline.time_max_per_100g * total_weight_g / 100
    if time < min_time:
        corrected_time = round(min_time)
        corrections.append(
            f"Durée {time} min trop courte pour {total_weight_g}g de '{main_ingredient_key}' "
            f"(min recommandé : {corrected_time} min). Corrigée."
        )
        corrected = corrected.model_copy(update={"cooking_time_min": corrected_time})
    elif time > max_time:
        corrected_time = round(max_time)
        corrections.append(
            f"Durée {time} min trop longue pour {total_weight_g}g de '{main_ingredient_key}' "
            f"(max recommandé : {corrected_time} min). Corrigée."
        )
        corrected = corrected.model_copy(update={"cooking_time_min": corrected_time})

    # Preheat
    if settings.preheat_required != baseline.preheat:
        corrections.append(
            f"Préchauffage corrigé à {'oui' if baseline.preheat else 'non'} "
            f"pour '{main_ingredient_key}'."
        )
        corrected = corrected.model_copy(update={"preheat_required": baseline.preheat})

    # Shake
    if baseline.shake and settings.shake_interval_min is None:
        corrections.append(
            f"Remuer/secouer ajouté toutes les {baseline.shake_interval_min} min "
            f"pour '{main_ingredient_key}'."
        )
        corrected = corrected.model_copy(
            update={"shake_interval_min": baseline.shake_interval_min}
        )

    corrected = corrected.model_copy(update={"validated": True})
    return corrected, warnings, corrections


def validate_cooking(draft: RecipeDraft) -> CookingValidationResult:
    warnings: list[str] = []
    corrections: list[str] = []
    corrected_af: AirFryerSettings | None = draft.air_fryer

    # Step order
    step_warnings = validate_step_order(draft.instructions)
    warnings.extend(step_warnings)

    # Air fryer validation
    if draft.air_fryer is not None:
        # Derive main ingredient key from first ingredient
        main_key = draft.ingredients[0].canonical_name.lower().replace(" ", "_") if draft.ingredients else "poulet"
        total_protein_g = sum(
            ing.quantity_g for ing in draft.ingredients
            if any(p in ing.canonical_name.lower() for p in ["poulet", "poisson", "boeuf", "porc", "crevette", "tofu", "oeuf"])
        )
        if total_protein_g == 0:
            total_protein_g = sum(ing.quantity_g for ing in draft.ingredients)

        corrected_af, af_warnings, af_corrections = validate_air_fryer(
            draft.air_fryer, main_key, total_protein_g
        )
        warnings.extend(af_warnings)
        corrections.extend(af_corrections)

    passed = len([w for w in warnings if "après le début de cuisson" in w]) == 0
    return CookingValidationResult(
        passed=passed,
        warnings=warnings,
        corrections=corrections,
        corrected_air_fryer=corrected_af,
    )
