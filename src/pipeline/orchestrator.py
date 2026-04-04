"""
Pipeline orchestrator — wires all 6 stages together.
"""
from rich.console import Console

from src.cooking.quantity_checker import build_correction_prompt as build_quantity_correction
from src.cooking.quantity_checker import check_quantities
from src.dedup.checker import check_diversity, get_existing_summary
from src.models.recipe import Recipe, RecipeLog, StageLogEntry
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
) -> tuple[Recipe, RecipeLog]:
    technique = appliance  # maps directly to CIQUAL technique keys

    rlog = RecipeLog(
        main_ingredient=main_ingredient,
        appliance=appliance,
        meal_type=meal_type,
        exclusions=exclusions or [],
    )

    # Approach A — Build diversity context from existing recipes
    existing_summary = get_existing_summary()
    diversity_context = existing_summary.to_prompt_block()

    # Stage 1 — Ideation (with diversity-aware retry loop — Approach C)
    MAX_DIVERSITY_RETRIES = 3
    brief = None
    for diversity_attempt in range(1, MAX_DIVERSITY_RETRIES + 1):
        with console.status(f"[bold cyan]Étape 1/6 — Idéation (tentative {diversity_attempt})..."):
            brief = stage_01_ideation.run(
                main_ingredient=main_ingredient,
                cuisine_hint=cuisine_hint,
                appliance=appliance,
                exclusions=exclusions,
                meal_type=meal_type,
                diversity_context=diversity_context,
            )

        # Approach C — Post-ideation diversity gate
        div_result = check_diversity(brief.main_ingredient, brief.ingredients_sketch)
        if div_result.is_diverse:
            break
        console.print(f"[yellow]⚠ Diversité insuffisante (tentative {diversity_attempt}) : {div_result.reason}[/yellow]")
        if diversity_attempt < MAX_DIVERSITY_RETRIES:
            # Reinforce diversity in next attempt by adding the rejection reason
            diversity_context = existing_summary.to_prompt_block() + (
                f"\n\nTENTATIVE PRÉCÉDENTE REJETÉE : {div_result.reason}"
            )

    assert brief is not None
    console.print(f"[green]✓[/green] Idée : [bold]{brief.title_candidate}[/bold]")
    rlog.stages.append(StageLogEntry(
        stage="ideation",
        status="ok",
        details={
            "title_candidate": brief.title_candidate,
            "main_ingredient": brief.main_ingredient,
            "technique": brief.technique,
            "flavour_profile": brief.flavour_profile,
            "cuisine_style": brief.cuisine_style,
            "ingredients_sketch": brief.ingredients_sketch,
            "diversity_attempts": diversity_attempt,
        },
    ))

    # Stage 2 + 3 loop (quantity check + pre-nutrition diet check)
    correction_feedback = ""
    draft = None
    draft_log_entries: list[StageLogEntry] = []

    for loop in range(MAX_CORRECTION_LOOPS + 1):
        # Stage 2 — Draft generation
        with console.status(f"[bold cyan]Étape 2/6 — Rédaction du brouillon (tentative {loop+1})..."):
            draft = stage_02_draft.run(brief, correction_feedback=correction_feedback)

        # Stage 2b — Quantity plausibility check (blocking, before expensive stages)
        qty_result = check_quantities(draft, meal_type=meal_type)

        # Stage 3a — Diet validation (Layer 1 only, pre-nutrition)
        pre_report = stage_03_diet_check.run_pre_nutrition(draft)

        attempt_entry = StageLogEntry(
            stage=f"draft_attempt_{loop+1}",
            status="ok",
            details={
                "correction_feedback": correction_feedback or None,
                "quantity_check_passed": qty_result.passed,
                "pre_diet_check_passed": pre_report.overall_passed,
            },
        )

        if not qty_result.passed:
            attempt_entry.status = "failed"
            attempt_entry.warnings.extend(qty_result.warnings)
        if not pre_report.overall_passed:
            attempt_entry.status = "failed"
            attempt_entry.warnings.extend(pre_report.blocking_violations)

        draft_log_entries.append(attempt_entry)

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
    rlog.draft_attempts = len(draft_log_entries)
    rlog.stages.extend(draft_log_entries)

    # Stage 4 — Nutrition calculation
    with console.status("[bold cyan]Étape 4/6 — Calcul nutritionnel (CIQUAL)..."):
        nutrition, nutrition_warnings = stage_04_nutrition.run(draft, technique=technique)

    if nutrition_warnings:
        for w in nutrition_warnings:
            console.print(f"[yellow]  ⚠ {w}[/yellow]")

    ingredient_sources = [
        {"name": ing.name, "source": ing.nutrition_source}
        for ing in draft.ingredients
    ]
    rlog.stages.append(StageLogEntry(
        stage="nutrition",
        status="warning" if nutrition_warnings else "ok",
        warnings=list(nutrition_warnings),
        details={
            "source": nutrition.source,
            "confidence": nutrition.confidence,
            "missing_ingredients": nutrition.missing_ingredients,
            "per_ingredient_source": ingredient_sources,
        },
    ))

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

    diet_details: dict = {
        "overall_passed": post_report.overall_passed,
        "rules": [],
    }
    for rr in post_report.rule_results:
        diet_details["rules"].append({
            "rule_name": rr.rule_name,
            "passed": rr.passed,
            "violations": rr.violations,
            "warnings": rr.warnings,
        })
    rlog.stages.append(StageLogEntry(
        stage="diet_post_nutrition",
        status="ok" if post_report.overall_passed else "warning",
        warnings=post_report.warnings + post_report.blocking_violations,
        details=diet_details,
    ))

    # Stage 5 — Cooking validation
    with console.status("[bold cyan]Étape 5/6 — Validation de la cuisson..."):
        draft, cooking_warnings, corrections = stage_05_cooking.run(draft, meal_type=meal_type)

    all_warnings.extend(cooking_warnings)
    for c in corrections:
        console.print(f"[yellow]  ⚠ Correction : {c}[/yellow]")

    cooking_status = "ok"
    if corrections:
        cooking_status = "corrected"
    elif cooking_warnings:
        cooking_status = "warning"
    rlog.stages.append(StageLogEntry(
        stage="cooking",
        status=cooking_status,
        warnings=list(cooking_warnings),
        corrections=list(corrections),
    ))

    # Stage 6 — Final formatting
    with console.status("[bold cyan]Étape 6/6 — Mise en forme finale..."):
        recipe = stage_06_format.run(draft, nutrition)

    # Detect if prose rewrite was applied (intro changed from draft)
    prose_rewritten = recipe.intro != draft.intro
    rlog.stages.append(StageLogEntry(
        stage="formatting",
        status="ok",
        details={"prose_rewritten": prose_rewritten},
    ))

    recipe = recipe.model_copy(
        update={
            "validation_passed": post_report.overall_passed,
            "validation_warnings": all_warnings,
        }
    )

    # Finalize log
    rlog.recipe_title = recipe.title
    rlog.recipe_id = recipe.id
    rlog.generation_id = recipe.generation_id
    rlog.llm_model = draft.llm_model
    rlog.created_at = recipe.created_at
    rlog.validation_passed = recipe.validation_passed
    rlog.total_warnings = len(all_warnings)
    rlog.total_corrections = len(corrections)

    console.print(f"\n[bold green]✓ Recette générée : {recipe.title}[/bold green]")
    return recipe, rlog
