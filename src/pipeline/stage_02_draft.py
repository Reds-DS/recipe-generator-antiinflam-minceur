"""
Stage 2 — Draft Generation
LLM expands the brief into a full RecipeDraft with exact quantities and instructions.
No nutrition values are generated here.
"""
import json

from pydantic import ValidationError

from src.diet_rules.engine import DietRuleEngine
from src.llm import client as llm
from src.llm.output_schemas import RecipeDraftOutput
from src.llm.prompts import draft as draft_prompts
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
            basket_load=af.basket_load,
            preheat_required=af.preheat_required,
            shake_interval_min=af.shake_interval_min,
            notes=af.notes,
        )
    return RecipeDraft(
        title=output.title,
        intro=output.intro,
        meal_type=meal_type,  # type: ignore[arg-type]
        servings=2,
        prep_time_min=output.prep_time_min,
        cook_time_min=output.cook_time_min,
        ingredients=ingredients,
        instructions=output.instructions,
        air_fryer=air_fryer,
        llm_model=model,
    )


def run(brief: RecipeBrief, correction_feedback: str = "") -> RecipeDraft:
    engine = DietRuleEngine("low-gi-minceur", meal_type=brief.meal_type)
    is_air_fryer = brief.appliance == "air_fryer"
    system = draft_prompts.build_system(engine.constraint_text(), is_air_fryer=is_air_fryer)
    schema_json = json.dumps(
        RecipeDraftOutput.model_json_schema(), ensure_ascii=False, indent=2
    )
    user = draft_prompts.build_user(brief, schema_json)

    if correction_feedback:
        user += f"\n\nCORRECTION REQUISE :\n{correction_feedback}"

    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        message = llm.create_message(
            system=system, user=user, max_tokens=4096, thinking_budget=8000
        )
        text = next(
            (b.text for b in message.content if hasattr(b, "text") and "{" in b.text),
            None,
        )
        if text is None:
            last_error = ValueError(f"Stage 2 (attempt {attempt}): No JSON in LLM response.")
            continue

        # Extract JSON object from possible surrounding text
        start = text.find("{")
        end = text.rfind("}") + 1
        json_str = text[start:end]

        try:
            output = RecipeDraftOutput.model_validate_json(json_str)
            from src.config import settings
            return _parse_draft(output, brief, settings.llm_model, meal_type=brief.meal_type)
        except (ValidationError, ValueError) as e:
            last_error = e
            user += f"\n\nTentative {attempt} échouée. Erreur de validation : {e}\nCorrige le JSON."

    raise RuntimeError(
        f"Stage 2: Impossible de générer un brouillon valide après {MAX_RETRIES + 1} tentatives. "
        f"Dernière erreur : {last_error}"
    )
