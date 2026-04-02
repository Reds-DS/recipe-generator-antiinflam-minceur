"""
Stage 6 — Final Formatting (LLM, tightly constrained).
Only rewrites intro and instructions prose. All numeric data is unchanged.
"""
import json

from pydantic import ValidationError

from src.llm import client as llm
from src.llm.output_schemas import FormattedRecipeOutput
from src.llm.prompts import format as format_prompts
from src.models.recipe import Recipe, RecipeDraft
from src.models.nutrition import NutritionInfo


def run(draft: RecipeDraft, nutrition: NutritionInfo) -> Recipe:
    schema_json = json.dumps(
        FormattedRecipeOutput.model_json_schema(), ensure_ascii=False, indent=2
    )
    user = format_prompts.build_user(draft.intro, draft.instructions, schema_json)
    message = llm.create_message(
        system=format_prompts.SYSTEM, user=user, max_tokens=2048, thinking_budget=2000
    )

    text = next(
        (b.text for b in message.content if hasattr(b, "text") and "{" in b.text),
        None,
    )

    intro = draft.intro
    instructions = draft.instructions

    if text is not None:
        start = text.find("{")
        end = text.rfind("}") + 1
        try:
            output = FormattedRecipeOutput.model_validate_json(text[start:end])
            # Only accept if same number of steps (no additions/removals)
            if len(output.instructions) == len(draft.instructions):
                intro = output.intro
                instructions = output.instructions
        except (ValidationError, ValueError):
            pass  # Fall back to original prose

    return Recipe(
        title=draft.title,
        intro=intro,
        diet_tags=draft.diet_tags,
        servings=2,
        prep_time_min=draft.prep_time_min,
        cook_time_min=draft.cook_time_min,
        ingredients=draft.ingredients,
        instructions=instructions,
        air_fryer=draft.air_fryer,
        nutrition_per_serving=nutrition,
        generation_id=draft.generation_id,
    )
