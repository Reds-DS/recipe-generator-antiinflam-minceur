"""
Unit tests for minceur diet rules (meal-type-aware thresholds).
"""
import pytest

from src.diet_rules.rules_minceur import (
    MINCEUR_THRESHOLDS,
    MinceurCalorieRule,
    MinceurFatRule,
    MinceurFiberRule,
    MinceurProteinRule,
    make_minceur_rules,
)
from src.models.nutrition import NutritionInfo
from src.models.recipe import Ingredient, RecipeDraft


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_draft(meal_type: str = "diner") -> RecipeDraft:
    return RecipeDraft(
        title="Test",
        intro="Test intro",
        meal_type=meal_type,  # type: ignore[arg-type]
        prep_time_min=10,
        cook_time_min=20,
        ingredients=[
            Ingredient(
                name="poulet",
                canonical_name="poulet",
                quantity_g=200,
                quantity_display="200 g",
            )
        ],
        instructions=["Étape 1.", "Étape 2.", "Étape 3."],
    )


def _attach_nutrition(draft: RecipeDraft, **kwargs) -> RecipeDraft:
    """Attach a NutritionInfo to draft._nutrition with given field overrides."""
    defaults = dict(
        calories_kcal=300,
        protein_g=20,
        carbs_g=30,
        fat_g=10,
        fiber_g=5,
        sodium_mg=200,
        sugar_g=5,
        source="ciqual",
        confidence="high",
    )
    defaults.update(kwargs)
    nutrition = NutritionInfo(**defaults)
    object.__setattr__(draft, "_nutrition", nutrition)
    return draft


# ---------------------------------------------------------------------------
# make_minceur_rules
# ---------------------------------------------------------------------------

def test_make_minceur_rules_returns_four_rules():
    for meal_type in MINCEUR_THRESHOLDS:
        rules = make_minceur_rules(meal_type)
        assert len(rules) == 4


def test_make_minceur_rules_invalid_meal_type():
    with pytest.raises(ValueError, match="non reconnu"):
        make_minceur_rules("brunch")


# ---------------------------------------------------------------------------
# No nutrition available → pass with warning
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("meal_type", list(MINCEUR_THRESHOLDS))
def test_all_rules_pass_when_no_nutrition(meal_type):
    draft = _make_draft(meal_type)
    for rule in make_minceur_rules(meal_type):
        result = rule.evaluate(draft)
        assert result.passed, f"{rule.name} should pass when nutrition is absent"
        assert result.warnings, f"{rule.name} should emit a warning when nutrition is absent"


# ---------------------------------------------------------------------------
# MinceurCalorieRule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("meal_type,limit", [
    ("petit-dejeuner", 350),
    ("dejeuner", 550),
    ("collation", 200),
    ("diner", 500),
])
def test_calorie_rule_passes_at_limit(meal_type, limit):
    draft = _attach_nutrition(_make_draft(meal_type), calories_kcal=limit)
    result = MinceurCalorieRule(meal_type).evaluate(draft)
    assert result.passed


@pytest.mark.parametrize("meal_type,limit", [
    ("petit-dejeuner", 350),
    ("dejeuner", 550),
    ("collation", 200),
    ("diner", 500),
])
def test_calorie_rule_blocks_when_exceeded(meal_type, limit):
    draft = _attach_nutrition(_make_draft(meal_type), calories_kcal=limit + 1)
    result = MinceurCalorieRule(meal_type).evaluate(draft)
    assert not result.passed
    assert result.violations


def test_calorie_rule_has_constraint_text_with_meal_type():
    text = MinceurCalorieRule("collation").constraint_text()
    assert "200" in text
    assert "BLOQUANT" in text
    assert "MINCEUR" in text


# ---------------------------------------------------------------------------
# MinceurFatRule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("meal_type,limit", [
    ("petit-dejeuner", 12),
    ("dejeuner", 20),
    ("collation", 7),
    ("diner", 18),
])
def test_fat_rule_passes_at_limit(meal_type, limit):
    draft = _attach_nutrition(_make_draft(meal_type), fat_g=limit)
    result = MinceurFatRule(meal_type).evaluate(draft)
    assert result.passed


@pytest.mark.parametrize("meal_type,limit", [
    ("petit-dejeuner", 12),
    ("dejeuner", 20),
    ("collation", 7),
    ("diner", 18),
])
def test_fat_rule_blocks_when_exceeded(meal_type, limit):
    draft = _attach_nutrition(_make_draft(meal_type), fat_g=limit + 0.1)
    result = MinceurFatRule(meal_type).evaluate(draft)
    assert not result.passed
    assert result.violations


# ---------------------------------------------------------------------------
# MinceurProteinRule (warning only)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("meal_type,target", [
    ("petit-dejeuner", 10),
    ("dejeuner", 20),
    ("collation", 5),
    ("diner", 15),
])
def test_protein_rule_always_passes(meal_type, target):
    # Below target → passes with warning
    draft = _attach_nutrition(_make_draft(meal_type), protein_g=target - 1)
    result = MinceurProteinRule(meal_type).evaluate(draft)
    assert result.passed
    assert result.warnings

    # At target → passes, no warning
    draft2 = _attach_nutrition(_make_draft(meal_type), protein_g=target)
    result2 = MinceurProteinRule(meal_type).evaluate(draft2)
    assert result2.passed
    assert not result2.warnings


# ---------------------------------------------------------------------------
# MinceurFiberRule (warning only)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("meal_type,target", [
    ("petit-dejeuner", 3),
    ("dejeuner", 5),
    ("collation", 2),
    ("diner", 4),
])
def test_fiber_rule_always_passes(meal_type, target):
    # Below target → passes with warning
    draft = _attach_nutrition(_make_draft(meal_type), fiber_g=target - 1)
    result = MinceurFiberRule(meal_type).evaluate(draft)
    assert result.passed
    assert result.warnings

    # At target → passes, no warning
    draft2 = _attach_nutrition(_make_draft(meal_type), fiber_g=target)
    result2 = MinceurFiberRule(meal_type).evaluate(draft2)
    assert result2.passed
    assert not result2.warnings


# ---------------------------------------------------------------------------
# DietRuleEngine integration
# ---------------------------------------------------------------------------

def test_engine_low_gi_minceur_has_eight_rules():
    from src.diet_rules.engine import DietRuleEngine
    engine = DietRuleEngine("low-gi-minceur", meal_type="dejeuner")
    assert len(engine.rules) == 8


def test_engine_low_gi_still_has_four_rules():
    from src.diet_rules.engine import DietRuleEngine
    engine = DietRuleEngine("low-gi")
    assert len(engine.rules) == 4


def test_engine_constraint_text_includes_minceur_section():
    from src.diet_rules.engine import DietRuleEngine
    text = DietRuleEngine("low-gi-minceur", meal_type="collation").constraint_text()
    assert "MINCEUR" in text
    assert "200" in text  # collation calorie limit


def test_engine_invalid_diet_raises():
    from src.diet_rules.engine import DietRuleEngine
    with pytest.raises(ValueError):
        DietRuleEngine("keto")
