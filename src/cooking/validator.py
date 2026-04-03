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


def _get_time_modifiers(
    baseline: AirFryerBaseline,
    cut_type: str | None,
    basket_load: str | None,
) -> tuple[int, int]:
    """
    Returns (thickness_delta, load_delta) in minutes.
    thickness_delta is applied to both min and max time.
    load_delta is applied only to max time (it represents added uncertainty/time).
    """
    thickness_delta = baseline.thickness_modifiers.get(cut_type or "standard", 0)
    load_delta = baseline.basket_load_modifiers.get(basket_load or "single_layer", 0)
    return thickness_delta, load_delta


def validate_air_fryer(
    settings: AirFryerSettings,
    main_ingredient_key: str,
    total_weight_g: float,
    cut_type: str | None = None,
) -> tuple[AirFryerSettings, list[str], list[str]]:
    """
    Validate and auto-correct air fryer settings for a single ingredient.
    Returns (corrected_settings, warnings, corrections).
    Used directly by unit tests; validate_cooking() uses per-component logic instead.
    """
    warnings: list[str] = []
    corrections: list[str] = []
    baseline, tier = find_baseline(main_ingredient_key)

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

    # Time correction with modifiers
    capped_weight = min(total_weight_g, baseline.reference_weight_g)
    thickness_delta, load_delta = _get_time_modifiers(
        baseline, cut_type, settings.basket_load
    )
    min_time = baseline.time_min_per_100g * capped_weight / 100 + thickness_delta
    max_time = baseline.time_max_per_100g * capped_weight / 100 + thickness_delta + load_delta

    if time < min_time:
        corrected_time = max(1, round(min_time))
        corrections.append(
            f"Durée {time} min trop courte pour {total_weight_g:.0f}g de '{main_ingredient_key}' "
            f"(min recommandé : {corrected_time} min). Corrigée."
        )
        corrected = corrected.model_copy(update={"cooking_time_min": corrected_time})
    elif time > max_time:
        corrected_time = max(1, round(max_time))
        corrections.append(
            f"Durée {time} min trop longue pour {total_weight_g:.0f}g de '{main_ingredient_key}' "
            f"(max recommandé : {corrected_time} min). Corrigée."
        )
        corrected = corrected.model_copy(update={"cooking_time_min": corrected_time})

    corrected = corrected.model_copy(
        update={"cooking_time_max_min": max(1, round(max_time))}
    )

    # Preheat
    if settings.preheat_required != baseline.preheat:
        corrections.append(
            f"Préchauffage corrigé à {'oui' if baseline.preheat else 'non'} "
            f"pour '{main_ingredient_key}'."
        )
        corrected = corrected.model_copy(update={"preheat_required": baseline.preheat})

    # Shake
    if baseline.shake and settings.shake_interval_min is None:
        if baseline.shake_interval_min is not None:
            corrections.append(
                f"Remuer/secouer ajouté toutes les {baseline.shake_interval_min} min "
                f"pour '{main_ingredient_key}'."
            )
            corrected = corrected.model_copy(
                update={"shake_interval_min": baseline.shake_interval_min}
            )
        else:
            warnings.append(
                f"Remuer requis pour '{main_ingredient_key}' mais intervalle "
                "non défini dans la baseline — vérification manuelle nécessaire."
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

    # Air fryer validation — per-component
    if draft.air_fryer is not None:
        basket_load = draft.air_fryer.basket_load

        # Collect per-component results
        @dataclass
        class _Component:
            name: str
            baseline: AirFryerBaseline
            t_min: float
            t_max: float
            tier: str

        components: list[_Component] = []

        for ing in draft.ingredients:
            key = ing.canonical_name.lower().replace(" ", "_")
            baseline, tier = find_baseline(key, ing.canonical_name)

            if tier == "none":
                warnings.append(
                    f"'{ing.name}' ignoré(e) dans le calcul de cuisson (catégorie inconnue)."
                )
                continue

            if tier == "category":
                warnings.append(
                    f"Aucune baseline spécifique pour '{ing.name}' — "
                    f"paramètres génériques [{baseline.key}] utilisés. "  # type: ignore[union-attr]
                    "Vérification manuelle recommandée."
                )

            assert baseline is not None  # tier != "none" guarantees this

            capped_weight = min(ing.quantity_g, baseline.reference_weight_g)

            thickness_delta, load_delta = _get_time_modifiers(
                baseline, ing.cut_type, basket_load
            )
            t_min = baseline.time_min_per_100g * capped_weight / 100 + thickness_delta
            t_max = baseline.time_max_per_100g * capped_weight / 100 + thickness_delta + load_delta

            components.append(_Component(
                name=ing.name,
                baseline=baseline,
                t_min=max(1.0, t_min),
                t_max=max(1.0, t_max),
                tier=tier,
            ))

        if components:
            # Slowest component wins
            recipe_t_min = max(c.t_min for c in components)
            recipe_t_max = max(c.t_max for c in components)

            # Temperature intersection
            temp_floor = max(c.baseline.temp_c_min for c in components)
            temp_ceil = min(c.baseline.temp_c_max for c in components)

            current_temp = draft.air_fryer.temperature_c
            corrected = draft.air_fryer.model_copy()

            if temp_floor > temp_ceil:
                warnings.append(
                    f"Plages de température incompatibles entre les ingrédients "
                    f"({temp_floor}°C min vs {temp_ceil}°C max). "
                    "Envisager une cuisson séparée pour les ingrédients aux températures très différentes."
                )
                # Fall back to dominant component (first one with a specific baseline)
                dominant = next(
                    (c for c in components if c.tier in ("exact", "token")),
                    components[0],
                )
                temp_floor = dominant.baseline.temp_c_min
                temp_ceil = dominant.baseline.temp_c_max

            if current_temp < temp_floor:
                corrections.append(
                    f"Température {current_temp}°C trop basse pour la combinaison d'ingrédients "
                    f"(min recommandé : {temp_floor}°C). Corrigée."
                )
                corrected = corrected.model_copy(update={"temperature_c": temp_floor})
            elif current_temp > temp_ceil:
                corrections.append(
                    f"Température {current_temp}°C trop élevée pour la combinaison d'ingrédients "
                    f"(max recommandé : {temp_ceil}°C). Corrigée."
                )
                corrected = corrected.model_copy(update={"temperature_c": temp_ceil})

            # Set time range from slowest component
            corrected_t_min = max(1, round(recipe_t_min))
            corrected_t_max = max(1, round(recipe_t_max))
            current_time = draft.air_fryer.cooking_time_min

            if current_time != corrected_t_min:
                corrections.append(
                    f"Durée corrigée de {current_time} min à {corrected_t_min}–{corrected_t_max} min "
                    "d'après les composants les plus lents."
                )
            corrected = corrected.model_copy(update={
                "cooking_time_min": corrected_t_min,
                "cooking_time_max_min": corrected_t_max,
                "validated": True,
            })

            # Preheat: require if any component requires it
            requires_preheat = any(c.baseline.preheat for c in components)
            if draft.air_fryer.preheat_required != requires_preheat:
                corrections.append(
                    f"Préchauffage corrigé à {'oui' if requires_preheat else 'non'} "
                    "d'après les composants."
                )
                corrected = corrected.model_copy(update={"preheat_required": requires_preheat})

            # Shake: use shortest interval among components that need shaking
            shake_intervals = [
                c.baseline.shake_interval_min
                for c in components
                if c.baseline.shake and c.baseline.shake_interval_min is not None
            ]
            has_shake_no_interval = any(
                c.baseline.shake and c.baseline.shake_interval_min is None
                for c in components
            )
            if has_shake_no_interval:
                warnings.append(
                    "Au moins un ingrédient nécessite de secouer mais l'intervalle "
                    "n'est pas défini dans la baseline — vérification manuelle nécessaire."
                )
            if shake_intervals and corrected.shake_interval_min is None:
                best_interval = min(shake_intervals)
                corrections.append(
                    f"Remuer/secouer ajouté toutes les {best_interval} min "
                    "d'après les composants."
                )
                corrected = corrected.model_copy(update={"shake_interval_min": best_interval})

            corrected_af = corrected

    passed = len([w for w in warnings if "après le début de cuisson" in w]) == 0
    return CookingValidationResult(
        passed=passed,
        warnings=warnings,
        corrections=corrections,
        corrected_air_fryer=corrected_af,
    )
