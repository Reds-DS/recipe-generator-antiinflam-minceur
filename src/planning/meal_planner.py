"""Deterministic, seedable 30-day meal-plan assembler.

Variety + kcal-balance scoring, no LLM.
"""
import random

from src.models.meal_plan import (
    CookbookManifest,
    DayPlan,
    MealPlan,
    MealSlot,
    MealTypeKey,
)
from src.models.nutrition import NutritionInfo
from src.models.recipe import Recipe


def build_plan(
    recipes_by_meal: dict[str, list[Recipe]],
    manifest: CookbookManifest,
    days: int = 30,
    seed: int = 42,
) -> MealPlan:
    """Assemble `days` days × `len(manifest.meal_structure)` slots."""
    meal_structure: list[MealTypeKey] = manifest.meal_structure

    for mt in meal_structure:
        if not recipes_by_meal.get(mt):
            raise ValueError(
                f"Aucune recette disponible pour le type '{mt}' — "
                f"impossible de construire le plan."
            )

    target_daily_kcal = manifest.target_daily_kcal
    window = manifest.max_repeat_window_days

    usage_count: dict[str, int] = {}
    last_used_day: dict[str, int] = {}

    day_plans: list[DayPlan] = []

    for day in range(1, days + 1):
        slots: list[MealSlot] = []
        kcal_so_far = 0.0
        meals_total = len(meal_structure)

        for meal_idx, meal_type in enumerate(meal_structure):
            bucket = recipes_by_meal[meal_type]

            meals_done = meal_idx
            meals_remaining = meals_total - meals_done
            # Per-meal kcal target keeps the day's running total on pace.
            per_meal_budget = (target_daily_kcal - kcal_so_far) / max(meals_remaining, 1)

            candidates = _eligible_candidates(bucket, last_used_day, day, window)

            rng = random.Random(seed * 1_000_003 + day * 997 + meal_idx)
            scored = [
                (
                    _score(r, per_meal_budget, usage_count),
                    rng.random(),  # deterministic tie-break among equal scores
                    r,
                )
                for r in candidates
            ]
            scored.sort(key=lambda t: (t[0], t[1]))
            chosen = scored[0][2]

            nutrition = chosen.nutrition_per_serving or _zero_nutrition()
            slots.append(MealSlot(
                day=day,
                meal_type=meal_type,
                recipe_id=chosen.id,
                recipe_title=chosen.title,
                nutrition_per_serving=nutrition,
            ))

            kcal_so_far += nutrition.calories_kcal
            usage_count[chosen.id] = usage_count.get(chosen.id, 0) + 1
            last_used_day[chosen.id] = day

        day_plans.append(DayPlan(
            day_number=day,
            slots=slots,
            daily_totals=_sum_nutrition([s.nutrition_per_serving for s in slots]),
        ))

    avg = average_nutrition([d.daily_totals for d in day_plans])

    return MealPlan(
        cookbook_name=manifest.name,
        manifest=manifest,
        seed=seed,
        days=day_plans,
        avg_daily_nutrition=avg,
    )


def _eligible_candidates(
    bucket: list[Recipe],
    last_used_day: dict[str, int],
    current_day: int,
    window: int,
) -> list[Recipe]:
    """Recipes not seen within `window` days; relax until non-empty."""
    w = window
    while w >= 0:
        pool = [
            r for r in bucket
            if current_day - last_used_day.get(r.id, -10_000) > w
        ]
        if pool:
            return pool
        w -= 1
    # Safety net — should never happen because w=-1 means "no restriction".
    return list(bucket)


def _score(
    recipe: Recipe,
    per_meal_budget_kcal: float,
    usage_count: dict[str, int],
) -> tuple[int, float, str]:
    """Lower is better. Least-used first ensures full rotation through the
    bucket before any recipe repeats; kcal distance tie-breaks."""
    kcal = (recipe.nutrition_per_serving.calories_kcal
            if recipe.nutrition_per_serving else 0.0)
    kcal_distance = abs(kcal - per_meal_budget_kcal)
    return (usage_count.get(recipe.id, 0), kcal_distance, recipe.id)


def _zero_nutrition() -> NutritionInfo:
    return NutritionInfo(
        calories_kcal=0, protein_g=0, carbs_g=0, fat_g=0,
        fiber_g=0, sodium_mg=0, sugar_g=0,
        source="fallback", confidence="low",
    )


def _sum_nutrition(items: list[NutritionInfo]) -> NutritionInfo:
    if not items:
        return _zero_nutrition()
    return NutritionInfo(
        calories_kcal=sum(n.calories_kcal for n in items),
        protein_g=sum(n.protein_g for n in items),
        carbs_g=sum(n.carbs_g for n in items),
        fat_g=sum(n.fat_g for n in items),
        fiber_g=sum(n.fiber_g for n in items),
        sodium_mg=sum(n.sodium_mg for n in items),
        sugar_g=sum(n.sugar_g for n in items),
        source="mixed",
        confidence="medium",
    )


def average_nutrition(items: list[NutritionInfo]) -> NutritionInfo:
    if not items:
        return _zero_nutrition()
    n = len(items)
    return NutritionInfo(
        calories_kcal=sum(x.calories_kcal for x in items) / n,
        protein_g=sum(x.protein_g for x in items) / n,
        carbs_g=sum(x.carbs_g for x in items) / n,
        fat_g=sum(x.fat_g for x in items) / n,
        fiber_g=sum(x.fiber_g for x in items) / n,
        sodium_mg=sum(x.sodium_mg for x in items) / n,
        sugar_g=sum(x.sugar_g for x in items) / n,
        source="mixed",
        confidence="medium",
    )
