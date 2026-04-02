"""
Pipeline orchestrator — wires all 6 stages together.
"""
from rich.console import Console

from src.cooking.quantity_checker import build_correction_prompt as build_quantity_correction
from src.cooking.quantity_checker import check_quantities
from src.models.recipe import Recipe
from src.pipeline import (
    stage_01_ideation,
    stage_02_draft,
    stage_03_diet_check,
    stage_04_nutrition,
    stage_05_cooking,
    stage_06_format,
)

console = Console()
MAX_CORRECTION_LOOPS = 2


def generate(
    main_ingredient: str | None = None,
    cuisine_hint: str | None = None,
    appliance: str = "air_fryer",
    exclusions: list[str] | None = None,
    meal_type: str = "diner",
) -> Recipe:
    technique = appliance  # maps directly to CIQUAL technique keys

    # Stage 1 — Ideation
    with console.status("[bold cyan]Étape 1/6 — Idéation..."):
        brief = stage_01_ideation.run(
            main_ingredient=main_ingredient,
            cuisine_hint=cuisine_hint,
            appliance=appliance,
            exclusions=exclusions,
            meal_type=meal_type,
        )
    console.print(f"[green]✓[/green] Idée : [bold]{brief.title_candidate}[/bold]")

    # Stage 2 + 3 loop (quantity check + pre-nutrition diet check)
    correction_feedback = ""
    draft = None
    for loop in range(MAX_CORRECTION_LOOPS + 1):
        # Stage 2 — Draft generation
        with console.status(f"[bold cyan]Étape 2/6 — Rédaction du brouillon (tentative {loop+1})..."):
            draft = stage_02_draft.run(brief, correction_feedback=correction_feedback)

        # Stage 2b — Quantity plausibility check (blocking, before expensive stages)
        qty_result = check_quantities(draft)

        # Stage 3a — Diet validation (Layer 1 only, pre-nutrition)
        pre_report = stage_03_diet_check.run_pre_nutrition(draft)

        if qty_result.passed and pre_report.overall_passed:
            break
        if loop == MAX_CORRECTION_LOOPS:
            failure_lines: list[str] = []
            if not qty_result.passed:
                failure_lines.append("Quantités invalides :")
                failure_lines.extend(qty_result.warnings)
            if not pre_report.overall_passed:
                failure_lines.append("Violations low-GI & minceur :")
                failure_lines.extend(pre_report.blocking_violations)
            raise RuntimeError(
                f"Échec : la recette ne respecte pas les contraintes après "
                f"{MAX_CORRECTION_LOOPS + 1} tentatives.\n"
                + "\n".join(failure_lines)
            )

        feedback_parts: list[str] = []
        if not qty_result.passed:
            console.print(
                f"[yellow]⚠[/yellow] Quantités incorrectes (tentative {loop+1}). Correction..."
            )
            feedback_parts.append(build_quantity_correction(qty_result))
        if not pre_report.overall_passed:
            console.print(
                f"[yellow]⚠[/yellow] Violations low-GI & minceur détectées (tentative {loop+1}). Correction..."
            )
            feedback_parts.append(stage_03_diet_check.build_correction_prompt(pre_report))
        correction_feedback = "\n\n".join(feedback_parts)

    assert draft is not None

    # Stage 4 — Nutrition calculation
    with console.status("[bold cyan]Étape 4/6 — Calcul nutritionnel (CIQUAL)..."):
        nutrition, nutrition_warnings = stage_04_nutrition.run(draft, technique=technique)

    if nutrition_warnings:
        for w in nutrition_warnings:
            console.print(f"[yellow]  ⚠ {w}[/yellow]")

    # Stage 3b — Full diet validation (Layers 1-4, post-nutrition)
    with console.status("[bold cyan]Étape 3/6 — Validation diététique complète..."):
        post_report = stage_03_diet_check.run_post_nutrition(draft, meal_type=brief.meal_type)

    all_warnings = list(nutrition_warnings)
    all_warnings.extend(post_report.warnings)

    if not post_report.overall_passed:
        console.print("[yellow]⚠ Violations low-GI & minceur post-nutrition :[/yellow]")
        for v in post_report.blocking_violations:
            console.print(f"  [red]✗[/red] {v}")
        # Non-fatal at this stage — logged as warnings
        all_warnings.extend(post_report.blocking_violations)

    # Stage 5 — Cooking validation
    with console.status("[bold cyan]Étape 5/6 — Validation de la cuisson..."):
        draft, cooking_warnings, corrections = stage_05_cooking.run(draft)

    all_warnings.extend(cooking_warnings)
    for c in corrections:
        console.print(f"[yellow]  ⚠ Correction : {c}[/yellow]")

    # Stage 6 — Final formatting
    with console.status("[bold cyan]Étape 6/6 — Mise en forme finale..."):
        recipe = stage_06_format.run(draft, nutrition)

    recipe = recipe.model_copy(
        update={
            "validation_passed": post_report.overall_passed,
            "validation_warnings": all_warnings,
        }
    )

    console.print(f"\n[bold green]✓ Recette générée : {recipe.title}[/bold green]")
    return recipe
