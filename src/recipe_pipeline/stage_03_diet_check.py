"""
Stage 3 — Diet Validation (deterministic, no LLM).
Runs Layer 1 (forbidden ingredients) before nutrition is available.
Layers 2-4 require nutrition data and are re-run after Stage 4.
"""
from src.diet_rules.engine import DietRuleEngine
from src.diet_rules.rules_low_gi import LowGIForbiddenIngredientRule
from src.models.diet import DietValidationReport
from src.models.recipe import RecipeDraft

MAX_CORRECTION_LOOPS = 2


def run_pre_nutrition(draft: RecipeDraft) -> DietValidationReport:
    """Layer 1 only — runs before CIQUAL lookup (Stage 4)."""
    rule = LowGIForbiddenIngredientRule()
    result = rule.evaluate(draft)
    return DietValidationReport.from_results("low-gi", [result])


def run_post_nutrition(draft: RecipeDraft, meal_type: str = "diner") -> DietValidationReport:
    """Layers 1-8 — full low-GI + minceur validation after nutrition data is attached."""
    engine = DietRuleEngine("low-gi-minceur", meal_type=meal_type)
    return engine.validate(draft)


def build_correction_prompt(report: DietValidationReport) -> str:
    """Convert blocking violations into a correction instruction for Stage 2."""
    lines = ["La recette ne respecte pas les règles LOW-GI & MINCEUR. Corrections requises :"]
    for i, v in enumerate(report.blocking_violations, 1):
        lines.append(f"{i}. {v}")
    lines.append(
        "\nModifie les ingrédients ou les quantités pour corriger ces violations. "
        "Respecte toutes les autres contraintes (2 personnes, friteuse à air, etc.)."
    )
    return "\n".join(lines)
