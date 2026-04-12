"""
Stage 2 — Draft Generation
LLM expands the brief into a full RecipeDraft with exact quantities, instructions,
and estimated nutritional values.
"""
import json

from pydantic import ValidationError

from src.diet_rules.engine import DietRuleEngine
from src.llm import client as llm
from src.llm.output_schemas import RecipeDraftOutput
from src.llm.prompts import draft as draft_prompts
from src.models.nutrition import NutritionInfo
from src.models.recipe import AirFryerSettings, Ingredient, RecipeBrief, RecipeDraft

MAX_RETRIES = 2


def _parse_draft(output: RecipeDraftOutput, brief: RecipeBrief, model: str, meal_type: str) -> RecipeDraft:
    ingredients = [
        Ingredient(
            name=i.name,
            canonical_name=i.canonical_name,
            quantity_g=i.quantity_g,
            quantity_display=i.quantity_display,
            preparation=i.preparation,
            cut_type=i.cut_type,
        )
        for i in output.ingredients
    ]
    air_fryer = None
    if output.air_fryer:
        af = output.air_fryer
        air_fryer = AirFryerSettings(
            temperature_c=af.temperature_c,
            cooking_time_min=af.cooking_time_min,
            cooking_time_max_min=af.cooking_time_max_min,
            basket_load=af.basket_load,
            preheat_required=af.preheat_required,
            shake_interval_min=af.shake_interval_min,
            notes=af.notes,
        )

    # Build NutritionInfo from LLM estimates
    n = output.nutrition_per_serving
    llm_nutrition = NutritionInfo(
        calories_kcal=n.calories_kcal,
        protein_g=n.protein_g,
        carbs_g=n.carbs_g,
        fat_g=n.fat_g,
        fiber_g=n.fiber_g,
        sodium_mg=n.sodium_mg,
        sugar_g=n.sugar_g,
        source="llm",
        confidence="medium",
    )

    draft = RecipeDraft(
        title=output.title,
        intro=output.intro,
        meal_type=meal_type,  # type: ignore[arg-type]
        servings=2,
        prep_time_min=output.prep_time_min,
        cook_time_min=output.cook_time_min,
        cook_time_max_min=output.cook_time_max_min,
        ingredients=ingredients,
        instructions=output.instructions,
        variation=output.variation,
        conservation=output.conservation,
        air_fryer=air_fryer,
        llm_nutrition=llm_nutrition,
        llm_model=model,
    )

    # Set transient attributes for diet rules (same attrs Stage 4 normally sets)
    object.__setattr__(draft, "_nutrition", llm_nutrition)
    object.__setattr__(draft, "_total_carbs_per_serving_g", llm_nutrition.carbs_g)
    for ing, out_ing in zip(draft.ingredients, output.ingredients):
        carbs_per_serving = (out_ing.carbs_per_100g * ing.quantity_g / 100.0) / 2
        object.__setattr__(ing, "_carbs_per_serving_g", carbs_per_serving)

    return draft


def build_request(brief: RecipeBrief, correction_feedback: str = "") -> tuple[str, str, int, int]:
    """Return (system, user, max_tokens, thinking_budget) without calling LLM."""
    engine = DietRuleEngine("low-gi-minceur", meal_type=brief.meal_type)
    is_air_fryer = brief.appliance == "air_fryer"
    system = draft_prompts.build_system(engine.constraint_text(), is_air_fryer=is_air_fryer)
    schema_json = json.dumps(
        RecipeDraftOutput.model_json_schema(), ensure_ascii=False, indent=2
    )
    _style_name, style_instruction = draft_prompts.pick_intro_style()
    user = draft_prompts.build_user(brief, schema_json, intro_style_instruction=style_instruction)

    if correction_feedback:
        user += f"\n\nCORRECTION REQUISE :\n{correction_feedback}"

    return system, user, 4096, 8000


def parse_response(raw: str, brief: RecipeBrief) -> RecipeDraft:
    """Parse raw LLM text into RecipeDraft. Raises on parse failure."""
    if "{" not in raw:
        raise ValueError("Stage 2: No JSON in LLM response.")

    start = raw.find("{")
    end = raw.rfind("}") + 1
    json_str = raw[start:end]

    output = RecipeDraftOutput.model_validate_json(json_str)
    from src.config import settings
    return _parse_draft(output, brief, settings.llm_model, meal_type=brief.meal_type)


def run(brief: RecipeBrief, correction_feedback: str = "") -> RecipeDraft:
    system, user, max_tokens, thinking_budget = build_request(brief, correction_feedback)

    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        text = llm.create_message(
            system=system, user=user, max_tokens=max_tokens, thinking_budget=thinking_budget
        )
        try:
            return parse_response(text, brief)
        except (ValidationError, ValueError) as e:
            last_error = e
            user += f"\n\nTentative {attempt} échouée. Erreur de validation : {e}\nCorrige le JSON."

    raise RuntimeError(
        f"Stage 2: Impossible de générer un brouillon valide après {MAX_RETRIES + 1} tentatives. "
        f"Dernière erreur : {last_error}"
    )
