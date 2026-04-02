"""Tests for nutrition calculator — uses mock CIQUAL data, no API calls."""
import pytest
from unittest.mock import patch, MagicMock

from src.models.recipe import Ingredient, RecipeDraft
from src.nutrition.ciqual_loader import CiqualEntry


def _make_ingredient(name: str, quantity_g: float) -> Ingredient:
    return Ingredient(
        name=name,
        canonical_name=name,
        quantity_g=quantity_g,
        quantity_display=f"{quantity_g} g",
        nutrition_source="missing",
    )


def _make_draft(ingredients: list[Ingredient]) -> RecipeDraft:
    return RecipeDraft(
        title="Test",
        intro="Test",
        servings=2,
        prep_time_min=10,
        cook_time_min=20,
        ingredients=ingredients,
        instructions=["Préparer.", "Cuire.", "Servir."],
    )


MOCK_CIQUAL_ENTRY = CiqualEntry(
    alim_code=1234,
    name_fr="Poulet rôti",
    calories_kcal=165.0,
    protein_g=31.0,
    carbs_g=0.0,
    fat_g=3.6,
    fiber_g=0.0,
    sodium_mg=74.0,
    sugar_g=0.0,
)


class TestNutritionCalculator:
    @patch("src.nutrition.calculator.ciqual_loader.lookup")
    @patch("src.nutrition.calculator.fallback.resolve")
    def test_calculation_divides_by_2(self, mock_resolve, mock_lookup):
        """Verify nutrition is correctly divided by 2 servings."""
        mock_lookup.return_value = (MOCK_CIQUAL_ENTRY, "ciqual:rôti")
        mock_resolve.return_value = (
            {
                "calories_kcal": 165.0,
                "protein_g": 31.0,
                "carbs_g": 0.0,
                "fat_g": 3.6,
                "fiber_g": 0.0,
                "sodium_mg": 74.0,
                "sugar_g": 0.0,
            },
            "ciqual",
            "",
        )

        from src.nutrition.calculator import calculate
        draft = _make_draft([_make_ingredient("poulet rôti", 200)])
        nutrition, warnings = calculate(draft)

        # 200g * (165/100) / 2 servings = 165.0 kcal per serving
        assert nutrition.calories_kcal == pytest.approx(165.0, rel=0.01)
        assert nutrition.protein_g == pytest.approx(31.0, rel=0.01)
        assert nutrition.source == "ciqual"
        assert nutrition.confidence == "high"
        assert nutrition.missing_ingredients == []

    @patch("src.nutrition.calculator.ciqual_loader.lookup")
    @patch("src.nutrition.calculator.fallback.resolve")
    def test_missing_ingredient_flagged(self, mock_resolve, mock_lookup):
        mock_lookup.return_value = (None, "not_found")
        mock_resolve.return_value = (None, "missing", "Ingrédient introuvable.")

        from src.nutrition.calculator import calculate
        draft = _make_draft([_make_ingredient("ingrédient_inconnu", 100)])
        nutrition, warnings = calculate(draft)

        assert "ingrédient_inconnu" in nutrition.missing_ingredients
        assert nutrition.confidence == "low"
        assert len(warnings) > 0

    @patch("src.nutrition.calculator.ciqual_loader.lookup")
    @patch("src.nutrition.calculator.fallback.resolve")
    def test_carbs_attached_to_ingredient(self, mock_resolve, mock_lookup):
        """Verify _carbs_per_serving_g is set on ingredient for diet rule use."""
        mock_lookup.return_value = (MOCK_CIQUAL_ENTRY, "ciqual:rôti")
        mock_resolve.return_value = (
            {"calories_kcal": 165.0, "protein_g": 31.0, "carbs_g": 10.0,
             "fat_g": 3.6, "fiber_g": 0.0, "sodium_mg": 74.0, "sugar_g": 0.0},
            "ciqual",
            "",
        )

        from src.nutrition.calculator import calculate
        ing = _make_ingredient("test", 200)
        draft = _make_draft([ing])
        calculate(draft)

        # 200g * (10/100) / 2 = 10.0g carbs per serving
        assert hasattr(ing, "_carbs_per_serving_g")
        assert getattr(ing, "_carbs_per_serving_g") == pytest.approx(10.0, rel=0.01)
