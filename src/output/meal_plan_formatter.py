"""Render a MealPlan (with per-week slices) to Markdown, JSON, or CSV."""
import csv
import io
import json

from src.constants import MEAL_TYPE_LABELS_FR
from src.models.meal_plan import CourseList, DayPlan, MealPlan, WeekSlice


def to_markdown(plan: MealPlan) -> str:
    """Human-readable plan + course list, organised per week."""
    m = plan.manifest
    weeks = plan.weeks or []
    book_title = m.display_name or plan.cookbook_name

    lines: list[str] = []
    lines.append(f"# Plan {len(plan.days)} jours — {book_title}")
    lines.append("")
    lines.append(f"**Objectif** : {m.objective}")
    lines.append(
        f"**Moyenne réelle** : "
        f"{plan.avg_daily_nutrition.calories_kcal:.0f} kcal/jour"
    )
    lines.append("")

    for week in weeks:
        lines.append(f"## {week.label}")
        lines.append("")
        lines.append(
            f"_Moyenne : {week.avg_daily_nutrition.calories_kcal:.0f} kcal/jour_"
        )
        lines.append("")

        # ── Per-week table ─────────────────────────────────────
        lines.append("### Programme")
        lines.append("")
        lines.extend(_render_md_table(m.meal_structure, week.days))
        lines.append("")

        # ── Per-week course list ──────────────────────────────
        lines.append(f"### Liste de courses (Semaine {week.week_number})")
        lines.append("")
        lines.extend(_render_md_course_list(week.course_list))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def to_json(plan: MealPlan) -> str:
    """Machine-readable serialization of the full plan including all weeks."""
    return json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, indent=2)


def to_csv(plan: MealPlan) -> str:
    """Combined CSV of every week's course list. First column is the week."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["week", "category", "item", "quantity_g", "quantity_display", "is_optional"])

    for week in plan.weeks or []:
        cl = week.course_list
        for category, items in cl.items_by_category.items():
            for item in items:
                writer.writerow([
                    week.week_number,
                    category,
                    item.display_name,
                    f"{item.total_quantity_g:.1f}",
                    item.total_quantity_display,
                    "false",
                ])
        for item in cl.optional_items:
            writer.writerow([
                week.week_number,
                item.category,
                item.display_name,
                f"{item.total_quantity_g:.1f}",
                item.total_quantity_display,
                "true",
            ])

    return buf.getvalue()


# ── Internal helpers ──────────────────────────────────────────

def _render_md_table(meal_structure: list[str], days: list[DayPlan]) -> list[str]:
    header_cols = ["Jour"] + [MEAL_TYPE_LABELS_FR[mt] for mt in meal_structure] + ["Total"]
    out = [
        "| " + " | ".join(header_cols) + " |",
        "| " + " | ".join("---" for _ in header_cols) + " |",
    ]
    for day in days:
        cells = [str(day.day_number)]
        slots_by_type = {s.meal_type: s for s in day.slots}
        for mt in meal_structure:
            slot = slots_by_type.get(mt)
            if slot is None:
                cells.append("—")
            else:
                kcal = int(round(slot.nutrition_per_serving.calories_kcal))
                cells.append(f"{slot.recipe_title} ({kcal} kcal)")
        total = int(round(day.daily_totals.calories_kcal))
        cells.append(f"**{total} kcal**")
        out.append("| " + " | ".join(cells) + " |")
    return out


def _render_md_course_list(course_list: CourseList) -> list[str]:
    out: list[str] = []
    for category, items in course_list.items_by_category.items():
        out.append(f"#### {category}")
        out.append("")
        for item in items:
            out.append(f"- {item.display_name} — **{item.total_quantity_display}**")
        out.append("")
    if course_list.optional_items:
        out.append("#### Condiments et ingrédients facultatifs")
        out.append("")
        for item in course_list.optional_items:
            out.append(
                f"- {item.display_name} — {item.total_quantity_display} _(facultatif)_"
            )
        out.append("")
    return out
