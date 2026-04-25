"""Integration-style tests for pipeline stages — no LLM or API calls."""
import json
from pathlib import Path

import pytest

from src.models.recipe import AirFryerSettings, Ingredient, RecipeDraft
from src.recipe_pipeline import stage_03_diet_check

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "sample_recipes.json").read_text(encoding="utf-8")
)


def _load_draft(key: str) -> RecipeDraft:
    return RecipeDraft.model_validate(FIXTURES[key])


class TestDietCheckStage:
    def test_valid_recipe_passes_pre_nutrition(self):
        draft = _load_draft("valid_low_gi_draft")
        report = stage_03_diet_check.run_pre_nutrition(draft)
        assert report.overall_passed
        assert report.blocking_violations == []

    def test_high_gi_recipe_fails_pre_nutrition(self):
        draft = _load_draft("invalid_high_gi_draft")
        report = stage_03_diet_check.run_pre_nutrition(draft)
        assert not report.overall_passed
        assert len(report.blocking_violations) > 0

    def test_correction_prompt_is_actionable(self):
        draft = _load_draft("invalid_high_gi_draft")
        report = stage_03_diet_check.run_pre_nutrition(draft)
        prompt = stage_03_diet_check.build_correction_prompt(report)
        assert "Corrections requises" in prompt
        assert len(prompt) > 50


class TestServingsConstraint:
    def test_servings_always_2(self):
        draft = _load_draft("valid_low_gi_draft")
        assert draft.servings == 2

    def test_cannot_set_servings_to_4(self):
        """The Literal[2] type prevents setting servings to any other value."""
        with pytest.raises(Exception):
            RecipeDraft(
                title="Test",
                intro="Test",
                servings=4,  # type: ignore[arg-type]
                prep_time_min=10,
                cook_time_min=20,
                ingredients=[
                    Ingredient(
                        name="test", canonical_name="test",
                        quantity_g=100, quantity_display="100 g",
                        nutrition_source="missing",
                    )
                ],
                instructions=["Préparer.", "Cuire.", "Servir."],
            )


class TestAirFryerTemperatureConstraint:
    def test_valid_temperature_accepted(self):
        af = AirFryerSettings(temperature_c=190, cooking_time_min=20, preheat_required=True)
        assert af.temperature_c == 190
        assert af.temperature_f == 374  # 190 * 9/5 + 32

    def test_temperature_below_100_rejected(self):
        with pytest.raises(Exception):
            AirFryerSettings(temperature_c=90, cooking_time_min=20, preheat_required=True)

    def test_temperature_above_250_rejected(self):
        with pytest.raises(Exception):
            AirFryerSettings(temperature_c=260, cooking_time_min=20, preheat_required=True)
