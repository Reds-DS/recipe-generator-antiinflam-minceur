"""Tests for cooking validator and quantity checker — no LLM required."""
import pytest

from src.cooking.air_fryer_table import find_baseline
from src.cooking.quantity_checker import check_quantities
from src.cooking.validator import validate_air_fryer, validate_cooking, validate_step_order
from src.models.recipe import AirFryerSettings, Ingredient, RecipeDraft


def _make_ingredient(
    name: str,
    quantity_g: float,
    cut_type: str | None = None,
    canonical_name: str | None = None,
) -> Ingredient:
    return Ingredient(
        name=name,
        canonical_name=canonical_name or name,
        quantity_g=quantity_g,
        quantity_display=f"{quantity_g} g",
        nutrition_source="missing",
        cut_type=cut_type,  # type: ignore[arg-type]
    )


def _make_draft(
    ingredients: list[Ingredient],
    instructions: list[str],
    af: AirFryerSettings | None = None,
) -> RecipeDraft:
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


def _make_af(
    temp: int = 190,
    time: int = 20,
    preheat: bool = True,
    shake: int | None = None,
    basket_load: str | None = None,
) -> AirFryerSettings:
    return AirFryerSettings(
        temperature_c=temp,
        cooking_time_min=time,
        preheat_required=preheat,
        shake_interval_min=shake,
        basket_load=basket_load,  # type: ignore[arg-type]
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
        settings = _make_af(temp=190, time=20, preheat=True, shake=10)
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.validated
        assert len(corrections) == 0

    def test_temperature_too_low_corrected(self):
        settings = _make_af(temp=150, time=20, preheat=True)
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.temperature_c >= 180
        assert len(corrections) > 0

    def test_temperature_too_high_corrected(self):
        settings = _make_af(temp=230, time=20, preheat=True)
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.temperature_c <= 200
        assert len(corrections) > 0

    def test_unknown_ingredient_returns_warning(self):
        settings = _make_af(temp=180, time=15, preheat=True)
        corrected, warnings, corrections = validate_air_fryer(settings, "ingredient_inconnu_xyz", 200)
        assert len(warnings) > 0
        assert not corrected.validated

    def test_time_range_set_after_validation(self):
        """After validation with a known baseline, cooking_time_max_min must be set."""
        settings = _make_af(temp=190, time=20, preheat=True)
        corrected, warnings, corrections = validate_air_fryer(settings, "poulet_filet", 300)
        assert corrected.cooking_time_max_min is not None
        assert corrected.cooking_time_max_min >= corrected.cooking_time_min

    def test_thickness_modifier_epais_longer_than_cubes_petits(self):
        """cut_type='epais' should produce a longer time than cut_type='cubes_petits'."""
        settings_epais = _make_af(temp=190, time=20)
        settings_petits = _make_af(temp=190, time=20)
        corrected_epais, _, _ = validate_air_fryer(settings_epais, "poulet_filet", 300, cut_type="epais")
        corrected_petits, _, _ = validate_air_fryer(settings_petits, "poulet_filet", 300, cut_type="cubes_petits")
        assert corrected_epais.cooking_time_min >= corrected_petits.cooking_time_min

    def test_shake_guard_on_missing_interval(self):
        """
        When a baseline has shake=True but shake_interval_min=None,
        the validator must warn rather than silently set None.
        This is a regression guard — no current baseline triggers it, but
        the code path must be sound.
        """
        from src.cooking.air_fryer_table import AirFryerBaseline, get_baselines
        # Inject a synthetic baseline with shake=True, shake_interval_min=None
        baselines = get_baselines()
        synthetic = AirFryerBaseline(
            key="test_shake_no_interval",
            temp_c_min=180, temp_c_max=200,
            time_min_per_100g=5, time_max_per_100g=10,
            preheat=False, shake=True, shake_interval_min=None,
            notes=None, reference_weight_g=200,
            thickness_modifiers={}, basket_load_modifiers={},
        )
        baselines["test_shake_no_interval"] = synthetic
        try:
            settings = _make_af(temp=190, time=15, preheat=False)
            corrected, warnings, corrections = validate_air_fryer(
                settings, "test_shake_no_interval", 200
            )
            assert any("intervalle" in w for w in warnings)
            assert corrected.shake_interval_min is None  # must NOT silently set None
        finally:
            del baselines["test_shake_no_interval"]


class TestValidateCookingPerComponent:
    def test_ingredient_order_independence(self):
        """Baseline should be found even if ingredient[0] is a condiment."""
        draft = _make_draft(
            ingredients=[
                _make_ingredient("huile d'olive", 15, canonical_name="huile d'olive"),
                _make_ingredient("poulet filet", 300, cut_type="standard", canonical_name="poulet filet"),
            ],
            instructions=["Préparer.", "Préchauffer.", "Cuire.", "Servir."],
            af=_make_af(temp=190, time=25),
        )
        result = validate_cooking(draft)
        assert result.corrected_air_fryer is not None
        assert result.corrected_air_fryer.validated

    def test_slowest_component_wins(self):
        """
        Recipe: 200g chicken (8-12 min/100g) + 200g sweet potato (8-12 min/100g).
        Both at same rate — time should reflect at least one of them, not just first.
        Recipe with only vegetables should also produce a valid time.
        """
        draft = _make_draft(
            ingredients=[
                _make_ingredient("poulet filet", 200, cut_type="standard", canonical_name="poulet filet"),
                _make_ingredient("patate douce", 200, cut_type="cubes_petits", canonical_name="patate douce des"),
            ],
            instructions=["Préparer.", "Préchauffer.", "Cuire.", "Servir."],
            af=_make_af(temp=190, time=5),  # deliberately too short
        )
        result = validate_cooking(draft)
        assert result.corrected_air_fryer is not None
        # Time should have been corrected upward from 5 min
        assert result.corrected_air_fryer.cooking_time_min > 5

    def test_basket_load_crowded_increases_max_time(self):
        """crowded basket should produce a longer cooking_time_max_min than single_layer."""
        ingredients = [
            _make_ingredient("poulet filet", 300, cut_type="standard", canonical_name="poulet filet"),
        ]
        instructions = ["Préparer.", "Préchauffer.", "Cuire.", "Servir."]

        draft_single = _make_draft(ingredients, instructions, af=_make_af(temp=190, time=25, basket_load="single_layer"))
        draft_crowded = _make_draft(ingredients, instructions, af=_make_af(temp=190, time=25, basket_load="crowded"))

        result_single = validate_cooking(draft_single)
        result_crowded = validate_cooking(draft_crowded)

        assert result_single.corrected_air_fryer is not None
        assert result_crowded.corrected_air_fryer is not None
        assert (
            result_crowded.corrected_air_fryer.cooking_time_max_min
            >= result_single.corrected_air_fryer.cooking_time_max_min  # type: ignore[operator]
        )

    def test_incompatible_temperature_ranges_warns(self):
        """Egg (130-150°C) + chicken (180-200°C) should warn about incompatible ranges."""
        draft = _make_draft(
            ingredients=[
                _make_ingredient("oeuf", 120, cut_type="entier", canonical_name="oeuf"),
                _make_ingredient("poulet filet", 300, cut_type="standard", canonical_name="poulet filet"),
            ],
            instructions=["Préparer.", "Préchauffer.", "Cuire.", "Servir."],
            af=_make_af(temp=170, time=20),
        )
        result = validate_cooking(draft)
        assert any("incompatible" in w or "température" in w.lower() for w in result.warnings)

    def test_condiment_only_recipe_preserves_settings(self):
        """When all ingredients are condiments, LLM settings are preserved (no baseline found)."""
        draft = _make_draft(
            ingredients=[
                _make_ingredient("huile d'olive", 15, canonical_name="huile d'olive"),
                _make_ingredient("sel", 3, canonical_name="sel"),
            ],
            instructions=["Préparer.", "Cuire.", "Servir."],
            af=_make_af(temp=190, time=15),
        )
        result = validate_cooking(draft)
        # No components → corrected_af should equal original air_fryer (not validated)
        assert result.corrected_air_fryer is not None
        assert not result.corrected_air_fryer.validated

    def test_category_fallback_for_unknown_protein(self):
        """An unlisted protein (e.g. lapin) falls back to generique_proteine."""
        baseline, tier = find_baseline("lapin_cuisse", "lapin cuisse")
        assert tier == "category"
        assert baseline is not None
        assert baseline.key == "generique_proteine"

    def test_no_false_positive_sauce_poisson(self):
        """sauce_poisson must NOT match poisson_filet_fin."""
        baseline, tier = find_baseline("sauce_poisson", "sauce poisson")
        assert tier == "none"
        assert baseline is None

    def test_category_fallback_participates_in_temp_intersection(self):
        """Unknown protein (generique_proteine 180-200°C) + broccoli (180-195°C) → temp ≤ 195°C."""
        draft = _make_draft(
            ingredients=[
                _make_ingredient("lapin filet", 250, cut_type="standard", canonical_name="lapin filet"),
                _make_ingredient("brocoli", 200, cut_type="standard", canonical_name="brocoli chou fleur"),
            ],
            instructions=["Préparer.", "Préchauffer.", "Cuire.", "Servir."],
            af=_make_af(temp=210, time=20),  # too high for brocoli_chou_fleur max 195°C
        )
        result = validate_cooking(draft)
        assert result.corrected_air_fryer is not None
        assert result.corrected_air_fryer.temperature_c <= 195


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
