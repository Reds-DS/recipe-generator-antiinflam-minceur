"""Tests for cooking validator and quantity checker — no LLM required."""
import pytest

from src.cooking.quantity_checker import check_quantities
from src.cooking.validator import validate_air_fryer, validate_step_order
from src.models.recipe import AirFryerSettings, Ingredient, RecipeDraft


def _make_ingredient(name: str, quantity_g: float) -> Ingredient:
    return Ingredient(
        name=name,
        canonical_name=name,
        quantity_g=quantity_g,
        quantity_display=f"{quantity_g} g",
        nutrition_source="missing",
    )


def _make_draft(ingredients: list[Ingredient], instructions: list[str], af: AirFryerSettings | None = None) -> RecipeDraft:
    return RecipeDraft(
        title="Test",
        intro="Test",
        servings=2,
        prep_time_min=10,
        cook_time_min=20,
        ingredients=ingredients,
        instructions=instructions,
        air_fryer=af,
    )


class TestStepOrder:
    def test_correct_order_no_warnings(self):
        instructions = [
            "Couper le poulet en morceaux.",
            "Mélanger avec l'huile et les épices.",
            "Préchauffer la friteuse à 190°C.",
            "Cuire 20 minutes à 190°C.",
        ]
        warnings = validate_step_order(instructions)
        assert warnings == []

    def test_prep_after_cooking_produces_warning(self):
        instructions = [
            "Cuire le poulet à 190°C pendant 20 minutes.",
            "Couper les légumes en dés.",  # prep after cook
        ]
        warnings = validate_step_order(instructions)
        assert len(warnings) > 0


class TestAirFryerValidator:
    def test_valid_settings_pass(self):
        settings = AirFryerSettings(
            temperature_c=190,
            cooking_time_min=20,
            preheat_required=True,
            shake_interval_min=10,
        )
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.validated
        assert len(corrections) == 0

    def test_temperature_too_low_corrected(self):
        settings = AirFryerSettings(
            temperature_c=150,  # below min for poulet_filet (180)
            cooking_time_min=20,
            preheat_required=True,
        )
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.temperature_c >= 180
        assert len(corrections) > 0

    def test_temperature_too_high_corrected(self):
        settings = AirFryerSettings(
            temperature_c=230,  # above max for poulet_filet (200)
            cooking_time_min=20,
            preheat_required=True,
        )
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.temperature_c <= 200
        assert len(corrections) > 0

    def test_unknown_ingredient_returns_warning(self):
        settings = AirFryerSettings(temperature_c=180, cooking_time_min=15, preheat_required=True)
        corrected, warnings, corrections = validate_air_fryer(settings, "ingredient_inconnu", 200)
        assert len(warnings) > 0
        assert not corrected.validated


class TestQuantityChecker:
    def test_valid_2_person_recipe_passes(self):
        draft = _make_draft([
            _make_ingredient("poulet filet", 300),
            _make_ingredient("courgette", 200),
            _make_ingredient("huile d'olive", 20),
            _make_ingredient("sel", 3),
        ], instructions=["Préparer.", "Cuire.", "Servir."])
        result = check_quantities(draft)
        assert result.passed

    def test_suspiciously_large_protein_warns(self):
        # 700g chicken for 2 = 350g/person, above 250g max
        draft = _make_draft([
            _make_ingredient("poulet filet", 700),
        ], instructions=["Préparer.", "Cuire.", "Servir."])
        result = check_quantities(draft)
        assert not result.passed or len(result.warnings) > 0

    def test_total_weight_too_low_warns(self):
        # Only 100g total for 2 people = 50g/person, below 300g minimum
        draft = _make_draft([
            _make_ingredient("poulet filet", 100),
        ], instructions=["Préparer.", "Cuire.", "Servir."])
        result = check_quantities(draft)
        assert len(result.warnings) > 0
