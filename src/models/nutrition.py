from typing import Literal

from pydantic import BaseModel, Field


class NutritionInfo(BaseModel):
    """Per-serving nutrition — calculated from CIQUAL/Open Food Facts or estimated by LLM."""
    calories_kcal: float = Field(ge=0)
    protein_g: float = Field(ge=0)
    carbs_g: float = Field(ge=0)
    fat_g: float = Field(ge=0)
    fiber_g: float = Field(ge=0)
    sodium_mg: float = Field(ge=0)
    sugar_g: float = Field(ge=0)
    source: Literal["ciqual", "open_food_facts", "mixed", "fallback", "llm", "llm_ciqual"] = "fallback"
    missing_ingredients: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "low"


class IngredientNutrition(BaseModel):
    """Nutrition contribution of a single ingredient (total for the recipe, before per-serving division)."""
    ingredient_name: str
    quantity_g: float
    calories_kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float
    sodium_mg: float
    sugar_g: float
    gi_value: int | None = None
    source: Literal["ciqual", "open_food_facts", "fallback", "missing"] = "missing"
