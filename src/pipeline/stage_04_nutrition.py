"""
Stage 4 — Nutrition. LLM (Gemini 3.1 Pro Preview) picks the best CIQUAL
entry per ingredient from a pre-filtered shortlist and computes the
per-serving totals.
"""
import json

from src.llm import client as llm
from src.llm.output_schemas import NutritionOutput
from src.llm.prompts import nutrition as nutrition_prompts
from src.models.nutrition import NutritionInfo
from src.models.recipe import RecipeDraft
from src.nutrition import ciqual_loader

CANDIDATES_PER_INGREDIENT = 8
DIVERGENCE_THRESHOLD = 0.05  # 5 % — warn if LLM's per_serving and the sum-of-per_ingredient disagree


def _candidates_with_alias(
    canonical_name: str, technique: str, limit: int
) -> tuple[list[ciqual_loader.CiqualEntry], int | None]:
    """Return (candidates, alias_code). If an alias exists, ensure its row is
    first in the list so the LLM sees its prior choice at the top.
    """
    alias_code = ciqual_loader.get_alias(canonical_name)
    cands = ciqual_loader.lookup_candidates(canonical_name, technique=technique, limit=limit)

    if alias_code is None:
        return cands, None

    # Promote the alias row to position 0 (fetch if missing from candidates).
    already = next((c for c in cands if c.alim_code == alias_code), None)
    if already is not None:
        cands = [already] + [c for c in cands if c.alim_code != alias_code]
    else:
        fetched = ciqual_loader.fetch_by_code(alias_code)
        if fetched is not None:
            cands = [fetched] + cands[: max(0, limit - 1)]
    return cands, alias_code


def run(draft: RecipeDraft, technique: str = "air_fryer") -> tuple[NutritionInfo, list[str]]:
    """Return (NutritionInfo, warnings) for a 2-serving draft.

    Flow:
      1. Per ingredient: fetch top-N CIQUAL candidates and check the alias
         cache (prior runs' picks).
      2. Prompt the LLM with the ingredients + candidate lists and let it
         pick/compute everything.
      3. Parse the response, derive confidence, emit warnings, update the
         alias cache, and attach per-ingredient provenance to the draft.
    """
    warnings: list[str] = []

    # 1. Candidates + alias hints per ingredient.
    ingredients_payload: list[dict] = []
    candidates_by_name: dict[str, list[ciqual_loader.CiqualEntry]] = {}
    alias_codes: list[int | None] = []  # aligned with draft.ingredients
    for ing in draft.ingredients:
        cands, alias_code = _candidates_with_alias(
            ing.canonical_name, technique, CANDIDATES_PER_INGREDIENT
        )
        candidates_by_name[ing.canonical_name] = cands
        alias_codes.append(alias_code)
        ingredients_payload.append({
            "name": ing.name,
            "canonical_name": ing.canonical_name,
            "quantity_g": float(ing.quantity_g),
            "quantity_display": ing.quantity_display,
        })

    # 2. LLM call.
    system = nutrition_prompts.build_system()
    schema_json = json.dumps(NutritionOutput.model_json_schema(), ensure_ascii=False, indent=2)
    user = nutrition_prompts.build_user(
        ingredients=ingredients_payload,
        candidates_by_name=candidates_by_name,
        schema_json=schema_json,
        technique=technique,
        recipe_title=draft.title,
    )
    raw = llm.create_message(system, user, max_tokens=6144, thinking_budget=4000)

    try:
        output = NutritionOutput.model_validate_json(raw)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Stage 4 LLM response could not be parsed as NutritionOutput: {e}") from e

    # 3a. Confidence + missing-ingredient accounting.
    total = len(output.per_ingredient)
    null_picks = [p for p in output.per_ingredient if p.ciqual_alim_code is None]
    missing_names = [p.ingredient_name for p in null_picks]

    if not null_picks:
        confidence = "high"
    elif len(null_picks) * 2 > total:
        confidence = "low"
    else:
        confidence = "medium"

    for name in missing_names:
        warnings.append(f"Aucun candidat CIQUAL pour '{name}' — valeurs estimées par le LLM.")

    # 3b. Per-ingredient vs per-serving divergence check (observational).
    for field in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg", "sugar_g"):
        recipe_total = sum(getattr(p, field) for p in output.per_ingredient)
        derived_per_serving = recipe_total / 2.0
        llm_per_serving = getattr(output.per_serving, field)
        if llm_per_serving <= 0:
            continue
        rel = abs(derived_per_serving - llm_per_serving) / llm_per_serving
        if rel > DIVERGENCE_THRESHOLD:
            warnings.append(
                f"Écart {field} : total/2 = {derived_per_serving:.1f} vs "
                f"per_serving LLM = {llm_per_serving:.1f} ({rel * 100:.0f} %)"
            )

    # 3c. Attach per-ingredient provenance + derive match_source for telemetry.
    match_sources: list[str] = []  # "alias" | "matcher" | "llm_estimate"
    alias_hits = 0
    matcher_hits = 0
    for ing, pick, alias_code in zip(draft.ingredients, output.per_ingredient, alias_codes):
        if pick.ciqual_alim_code is None:
            object.__setattr__(ing, "nutrition_source", "llm_estimate")
            object.__setattr__(ing, "ciqual_alim_code", None)
            object.__setattr__(ing, "match_source", "llm_estimate")
            match_sources.append("llm_estimate")
        else:
            code = int(pick.ciqual_alim_code)
            object.__setattr__(ing, "nutrition_source", f"ciqual:{code}")
            object.__setattr__(ing, "ciqual_alim_code", code)
            if alias_code is not None and code == alias_code:
                object.__setattr__(ing, "match_source", "alias")
                match_sources.append("alias")
                alias_hits += 1
            else:
                object.__setattr__(ing, "match_source", "matcher")
                match_sources.append("matcher")
                matcher_hits += 1
            # Persist / refresh the alias so future runs converge.
            ciqual_loader.register_alias(ing.canonical_name, code)

    # 4. Build NutritionInfo from LLM's per-serving totals.
    nutrition = NutritionInfo(
        calories_kcal=output.per_serving.calories_kcal,
        protein_g=output.per_serving.protein_g,
        carbs_g=output.per_serving.carbs_g,
        fat_g=output.per_serving.fat_g,
        fiber_g=output.per_serving.fiber_g,
        sodium_mg=output.per_serving.sodium_mg,
        sugar_g=output.per_serving.sugar_g,
        source="llm_ciqual",
        confidence=confidence,
        missing_ingredients=missing_names,
    )

    # Telemetry attached on the draft so the orchestrator's StageLogEntry can surface it.
    object.__setattr__(draft, "_nutrition", nutrition)
    object.__setattr__(draft, "_nutrition_match_sources", match_sources)
    object.__setattr__(draft, "_nutrition_alias_hits", alias_hits)
    object.__setattr__(draft, "_nutrition_matcher_hits", matcher_hits)

    return nutrition, warnings
