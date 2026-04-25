"""Slice a 30-day plan into weeks; build a course list per week.

The 30-day program is shopped one week at a time, so each output (PDF, MD,
JSON, CSV) is organised by week. Days 29-30 are folded into Week 4 to
avoid a stub mini-week at the end.
"""
from __future__ import annotations

from pathlib import Path

from src.models.meal_plan import MealPlan, WeekSlice
from src.models.recipe import Recipe
from src.planning import course_list as course_mod
from src.planning.meal_planner import average_nutrition

# (start_day_inclusive, end_day_inclusive). Single source of truth.
WEEK_SPANS: list[tuple[int, int]] = [
    (1, 7),    # Semaine 1
    (8, 14),   # Semaine 2
    (15, 21),  # Semaine 3
    (22, 30),  # Semaine 4 (9 jours — absorbe les jours 29-30)
]


def build_weeks(
    plan: MealPlan,
    recipes_by_id: dict[str, Recipe],
    *,
    book_dir: Path | None = None,
    use_llm_aliases: bool = False,
) -> list[WeekSlice]:
    """Split the plan into weeks and build a CourseList per week.

    The LLM alias cache is shared across weeks (it lives at <book>/aliases.db),
    so only Week 1 incurs new LLM cost; Weeks 2-4 hit cached mappings.
    """
    days_by_number = {d.day_number: d for d in plan.days}

    weeks: list[WeekSlice] = []
    for week_number, (start, end) in enumerate(WEEK_SPANS, start=1):
        day_numbers = [n for n in range(start, end + 1) if n in days_by_number]
        if not day_numbers:
            continue
        days = [days_by_number[n] for n in day_numbers]

        sub_plan = plan.model_copy(update={"days": days, "weeks": None})
        course = course_mod.build_course_list(
            sub_plan,
            recipes_by_id,
            book_dir=book_dir,
            use_llm_aliases=use_llm_aliases,
        )
        course = course.model_copy(update={
            "label": f"Liste de courses — Semaine {week_number}",
        })

        weeks.append(WeekSlice(
            week_number=week_number,
            label=f"Semaine {week_number} — jours {day_numbers[0]}-{day_numbers[-1]}",
            day_numbers=day_numbers,
            days=days,
            avg_daily_nutrition=average_nutrition([d.daily_totals for d in days]),
            course_list=course,
        ))

    return weeks
