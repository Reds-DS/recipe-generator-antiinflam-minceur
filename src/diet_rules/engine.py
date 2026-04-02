from src.diet_rules.base_rule import BaseDietRule
from src.diet_rules.rules_low_gi import (
    LowGIForbiddenIngredientRule,
    LowGIGlycemicIndexRule,
    LowGIGlycemicLoadRule,
    LowGITotalCarbRule,
)
from src.diet_rules.rules_minceur import make_minceur_rules
from src.models.diet import DietValidationReport
from src.models.recipe import RecipeDraft

DIET_RULES: dict[str, list[BaseDietRule]] = {
    "low-gi": [
        LowGIForbiddenIngredientRule(),
        LowGIGlycemicIndexRule(),
        LowGIGlycemicLoadRule(),
        LowGITotalCarbRule(),
    ]
}

_SUPPORTED_DIETS = set(DIET_RULES) | {"low-gi-minceur"}


class DietRuleEngine:
    def __init__(self, diet: str = "low-gi-minceur", meal_type: str = "diner") -> None:
        if diet not in _SUPPORTED_DIETS:
            raise ValueError(f"Diet '{diet}' not supported. Available: {sorted(_SUPPORTED_DIETS)}")
        self.diet = diet
        if diet == "low-gi-minceur":
            self.rules: list[BaseDietRule] = [
                LowGIForbiddenIngredientRule(),
                LowGIGlycemicIndexRule(),
                LowGIGlycemicLoadRule(),
                LowGITotalCarbRule(),
                *make_minceur_rules(meal_type),
            ]
        else:
            self.rules = list(DIET_RULES[diet])

    def validate(self, draft: RecipeDraft) -> DietValidationReport:
        results = [rule.evaluate(draft) for rule in self.rules]
        return DietValidationReport.from_results(self.diet, results)

    def constraint_text(self) -> str:
        """Returns constraint text for injection into the LLM system prompt."""
        parts: list[str] = []
        for rule in self.rules:
            if hasattr(rule, "constraint_text"):
                parts.append(rule.constraint_text())  # type: ignore[attr-defined]
        return "\n".join(parts)

    def list_rules(self) -> list[str]:
        return [r.name for r in self.rules]
