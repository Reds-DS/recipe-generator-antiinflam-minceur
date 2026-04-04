"""
Stage 1 — Ideation
LLM generates a constrained RecipeBrief. No quantities, no nutrition.
"""
import json
import re

from src.diet_rules.engine import DietRuleEngine
from src.llm import client as llm
from src.llm.output_schemas import RecipeBriefOutput
from src.llm.prompts import ideation as ideation_prompts
from src.models.recipe import RecipeBrief


def run(
    main_ingredient: str | None = None,
    cuisine_hint: str | None = None,
    appliance: str = "air_fryer",
    exclusions: list[str] | None = None,
    meal_type: str = "diner",
) -> RecipeBrief:
    engine = DietRuleEngine("low-gi-minceur", meal_type=meal_type)
    system = ideation_prompts.build_system(engine.constraint_text())
    user = ideation_prompts.build_user(
        main_ingredient=main_ingredient,
        cuisine_hint=cuisine_hint,
        appliance=appliance,
        exclusions=exclusions or [],
    )
    schema_json = RecipeBriefOutput.model_json_schema()
    user += f"\n\nSCHÉMA JSON :\n{json.dumps(schema_json, ensure_ascii=False, indent=2)}"

    message = llm.create_message(system=system, user=user, max_tokens=2048, thinking_budget=4000)

    # Extract JSON from the text block (handles raw JSON or markdown-wrapped)
    text = None
    for b in message.content:
        if not hasattr(b, "text"):
            continue
        raw = b.text.strip()
        if raw.startswith("{"):
            text = raw
            break
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
        if m:
            text = m.group(1)
            break
    if text is None:
        raise ValueError("Stage 1: LLM did not return a valid JSON object.")

    output = RecipeBriefOutput.model_validate_json(text)

    return RecipeBrief(
        title_candidate=output.title_candidate,
        main_ingredient=output.main_ingredient,
        cuisine_style=output.cuisine_style,
        technique=output.technique,
        flavour_profile=output.flavour_profile,
        ingredients_sketch=output.ingredients_sketch,
        unique_angle=output.unique_angle,
        forbidden_items=output.forbidden_items,
        appliance=appliance,  # type: ignore[arg-type]
        meal_type=meal_type,  # type: ignore[arg-type]
    )
