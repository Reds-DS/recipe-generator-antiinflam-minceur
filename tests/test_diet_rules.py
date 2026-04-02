"""Tests for low-GI diet rules — no LLM, no CIQUAL required."""
import json
from pathlib import Path

import pytest

from src.diet_rules.rules_low_gi import (
    LowGIForbiddenIngredientRule,
    LowGIGlycemicIndexRule,
    LowGITotalCarbRule,
)
from src.models.recipe import Ingredient, RecipeDraft

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "sample_recipes.json").read_text(encoding="utf-8")
)


def _make_ingredient(name: str, quantity_g: float, carbs_per_serving: float | None = None) -> Ingredient:
    ing = Ingredient(
        name=name,
        canonical_name=name,
        quantity_g=quantity_g,
        quantity_display=f"{quantity_g} g",
        nutrition_source="missing",
    )
    if carbs_per_serving is not None:
        object.__setattr__(ing, "_carbs_per_serving_g", carbs_per_serving)
    return ing


def _make_draft(ingredients: list[Ingredient], instructions: list[str] | None = None) -> RecipeDraft:
    return RecipeDraft(
        title="Test",
        intro="Test",
        servings=2,
        prep_time_min=10,
        cook_time_min=20,
        ingredients=ingredients,
        instructions=instructions or ["Préparer.", "Cuire.", "Servir."],
    )


class TestForbiddenIngredientRule:
    rule = LowGIForbiddenIngredientRule()

    def test_passes_with_valid_ingredients(self):
        draft = _make_draft([
            _make_ingredient("poulet filet", 300),
            _make_ingredient("courgette", 200),
        ])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_blocks_riz_blanc(self):
        draft = _make_draft([_make_ingredient("riz blanc", 200)])
        result = self.rule.evaluate(draft)
        assert not result.passed
        assert any("riz blanc" in v for v in result.violations)

    def test_blocks_pain_blanc(self):
        draft = _make_draft([_make_ingredient("pain blanc", 100)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_blocks_sucre(self):
        draft = _make_draft([_make_ingredient("sucre blanc", 50)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    # Leading-phrase matching — false positive prevention
    def test_passes_sirop_agave_sans_sucre(self):
        draft = _make_draft([_make_ingredient("sirop d'agave sans sucre", 10)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_passes_vinaigre_de_riz_blanc(self):
        draft = _make_draft([_make_ingredient("vinaigre de riz blanc", 15)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_passes_chocolat_sans_sucre(self):
        draft = _make_draft([_make_ingredient("chocolat noir sans sucre ajouté", 20)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_blocks_pates_blanches(self):
        draft = _make_draft([_make_ingredient("pâtes blanches", 150)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_blocks_sucre_with_comma(self):
        # Edge case: "sucre blanc, fin" — comma after forbidden term
        draft = _make_draft([_make_ingredient("sucre blanc, fin", 30)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_potato_within_limit_passes(self):
        # 80g per person = 160g total for 2 — exactly at the limit
        draft = _make_draft([_make_ingredient("pomme de terre", 160)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_potato_over_limit_fails(self):
        # 90g per person = 180g total
        draft = _make_draft([_make_ingredient("pomme de terre", 180)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_constraint_text_not_empty(self):
        assert len(self.rule.constraint_text()) > 50


class TestGlycemicIndexRule:
    rule = LowGIGlycemicIndexRule()

    def test_zero_gi_ingredient_passes(self):
        draft = _make_draft([_make_ingredient("poulet rôti", 300, carbs_per_serving=0)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_low_gi_ingredient_passes(self):
        draft = _make_draft([_make_ingredient("lentilles cuites", 150, carbs_per_serving=10)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_high_gi_ingredient_blocked(self):
        # pastèque GI=72, carbs contribute significant GL
        draft = _make_draft([_make_ingredient("pastèque", 300, carbs_per_serving=15)])
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_medium_gi_low_gl_passes(self):
        # banana peu mûre GI=42 — well within low GI
        draft = _make_draft([_make_ingredient("banane peu mûre", 60, carbs_per_serving=8)])
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_unknown_ingredient_produces_warning(self):
        draft = _make_draft([_make_ingredient("ingrédient_inconnu_xyz", 100, carbs_per_serving=5)])
        result = self.rule.evaluate(draft)
        assert result.passed  # unknown → warning only
        assert any("inconnu" in w for w in result.warnings)


class TestTotalCarbRule:
    rule = LowGITotalCarbRule()

    def test_within_limit_passes(self):
        draft = _make_draft([_make_ingredient("test", 100)])
        object.__setattr__(draft, "_total_carbs_per_serving_g", 40.0)
        result = self.rule.evaluate(draft)
        assert result.passed

    def test_over_limit_fails(self):
        draft = _make_draft([_make_ingredient("test", 100)])
        object.__setattr__(draft, "_total_carbs_per_serving_g", 50.0)
        result = self.rule.evaluate(draft)
        assert not result.passed

    def test_missing_data_passes_with_warning(self):
        draft = _make_draft([_make_ingredient("test", 100)])
        # No _total_carbs_per_serving_g attached
        result = self.rule.evaluate(draft)
        assert result.passed
        assert result.warnings
