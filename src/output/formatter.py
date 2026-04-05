"""
Renders a validated Recipe to Markdown, JSON, or plain text.
"""
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from src.models.recipe import Recipe, RecipeLog, StageLogEntry
from src.output.cooking_time_parser import extract_total_cooking_time


def to_json(recipe: Recipe) -> str:
    return recipe.model_dump_json(indent=2, exclude_none=False)


def to_markdown(recipe: Recipe) -> str:
    lines: list[str] = []
    af = recipe.air_fryer
    n = recipe.nutrition_per_serving

    lines.append(f"# {recipe.title}")
    lines.append("")
    if recipe.image_path:
        lines.append(f"![{recipe.title}]({recipe.image_path})")
        lines.append("")
    lines.append(recipe.intro)
    lines.append("")

    # Display time range when available
    if recipe.cook_time_max_min and recipe.cook_time_max_min != recipe.cook_time_min:
        cook_time_display = f"{recipe.cook_time_min}–{recipe.cook_time_max_min} min"
    else:
        cook_time_display = f"{recipe.cook_time_min} min"

    lines.append("## Informations")
    lines.append(f"- **Cuisson :** {cook_time_display}")
    lines.append(f"- **Préparation :** {recipe.prep_time_min} min")
    lines.append(f"- **Portions :** {recipe.servings} personnes")
    lines.append("")

    lines.append("## Ingrédients")
    for ing in recipe.ingredients:
        prep = f", {ing.preparation}" if ing.preparation else ""
        optional = " *(facultatif)*" if ing.is_optional else ""
        lines.append(f"- {ing.quantity_display} **{ing.name}**{prep}{optional}")
    lines.append("")

    lines.append("## Préparation")
    for i, step in enumerate(recipe.instructions, 1):
        lines.append(f"{i}. {step}")
    lines.append("")

    if recipe.variation:
        lines.append("## Variante")
        lines.append(recipe.variation)
        lines.append("")

    if recipe.conservation:
        lines.append("## Conservation")
        lines.append(recipe.conservation)
        lines.append("")

    if n:
        confidence_note = "" if n.confidence == "high" else f" *(confiance : {n.confidence})*"
        lines.append(f"## Valeurs nutritionnelles (par portion){confidence_note}")
        lines.append(f"| Énergie | Protéines | Glucides | Lipides | Fibres | Sodium | Sucres |")
        lines.append(f"|---------|-----------|----------|---------|--------|--------|--------|")
        lines.append(
            f"| {n.calories_kcal} kcal | {n.protein_g} g | {n.carbs_g} g | "
            f"{n.fat_g} g | {n.fiber_g} g | {n.sodium_mg} mg | {n.sugar_g} g |"
        )
        if n.missing_ingredients:
            lines.append(
                f"\n> *Ingrédients sans données nutritionnelles : "
                f"{', '.join(n.missing_ingredients)}.*"
            )
        lines.append("")

    if recipe.validation_warnings:
        lines.append("## Avertissements")
        for w in recipe.validation_warnings:
            lines.append(f"- {w}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Structured per-recipe log
# ---------------------------------------------------------------------------

def _render_stage(entry: StageLogEntry) -> list[str]:
    """Render a single stage log entry as human-readable lines."""
    lines: list[str] = []
    details = entry.details

    if entry.stage == "ideation":
        lines.append("--- Idéation ---")
        lines.append(f"Titre candidat  : {details.get('title_candidate', '?')}")
        lines.append(f"Technique       : {details.get('technique', '?')}")
        lines.append(f"Style cuisine   : {details.get('cuisine_style', '?')}")
        lines.append(f"Profil saveur   : {details.get('flavour_profile', '?')}")
        sketch = details.get("ingredients_sketch", [])
        if sketch:
            lines.append(f"Esquisse        : {', '.join(sketch)}")

    elif entry.stage.startswith("draft_attempt_"):
        attempt_num = entry.stage.split("_")[-1]
        status_label = "Accepté" if entry.status == "ok" else "Rejeté"
        lines.append(f"  [Tentative {attempt_num}] {status_label}")
        feedback = details.get("correction_feedback")
        if feedback:
            # Truncate long feedback
            preview = feedback[:200] + "..." if len(feedback) > 200 else feedback
            lines.append(f"    Feedback: {preview}")
        if entry.warnings:
            for w in entry.warnings:
                lines.append(f"    [AVERT.] {w}")

    elif entry.stage == "nutrition":
        lines.append("--- Calcul nutritionnel ---")
        lines.append(f"Source    : {details.get('source', '?')} (confiance {details.get('confidence', '?')})")
        missing = details.get("missing_ingredients", [])
        lines.append(f"Manquants : {', '.join(missing) if missing else 'aucun'}")
        per_ing = details.get("per_ingredient_source", [])
        if per_ing:
            lines.append("Sources par ingrédient :")
            for item in per_ing:
                lines.append(f"  - {item['name']} : {item['source']}")
        for w in entry.warnings:
            lines.append(f"  [AVERT.] {w}")

    elif entry.stage == "diet_post_nutrition":
        lines.append("--- Validation diététique post-nutrition ---")
        lines.append(f"Statut global : {'VALIDE' if details.get('overall_passed') else 'INVALIDE'}")
        for rule in details.get("rules", []):
            status_icon = "OK" if rule["passed"] else "ECHEC"
            lines.append(f"  [{rule['rule_name']}] {status_icon}")
            for v in rule.get("violations", []):
                lines.append(f"    [VIOLATION] {v}")
            for w in rule.get("warnings", []):
                lines.append(f"    [AVERT.] {w}")

    elif entry.stage == "cooking":
        lines.append("--- Validation cuisson ---")
        if not entry.corrections and not entry.warnings:
            lines.append("Statut : OK — aucune correction nécessaire")
        for c in entry.corrections:
            lines.append(f"  [CORRECT.] {c}")
        for w in entry.warnings:
            lines.append(f"  [AVERT.] {w}")

    elif entry.stage == "formatting":
        lines.append("--- Mise en forme ---")
        rewritten = details.get("prose_rewritten", False)
        lines.append(f"Réécriture prose : {'OK' if rewritten else 'Fallback (texte original conservé)'}")

    elif entry.stage == "image_generation":
        lines.append("--- Génération d'image ---")
        lines.append(f"Statut    : {'OK' if entry.status == 'ok' else 'ÉCHEC'}")
        lines.append(f"Tentatives: {details.get('attempts', '?')}")
        if details.get("failure_reason"):
            lines.append(f"Raison    : {details['failure_reason']}")
        prompt = details.get("image_prompt", "")
        if prompt:
            preview = prompt[:200] + "..." if len(prompt) > 200 else prompt
            lines.append(f"Prompt    : {preview}")

    else:
        lines.append(f"--- {entry.stage} ---")
        lines.append(f"Statut : {entry.status}")

    return lines


def to_log(recipe: Recipe, rlog: RecipeLog) -> str:
    """Produces a structured human-readable log for a generated recipe."""
    lines: list[str] = []

    lines.append(f"=== LOG RECETTE : {recipe.title} ===")
    lines.append(f"ID            : {recipe.id}")
    lines.append(f"Generation ID : {rlog.generation_id}")
    lines.append(f"Généré le     : {recipe.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Modèle LLM    : {rlog.llm_model or '?'}")
    lines.append(f"Validation    : {'VALIDE' if recipe.validation_passed else 'INVALIDE'}")
    lines.append(f"Avertissements: {rlog.total_warnings}")
    lines.append(f"Corrections   : {rlog.total_corrections}")
    lines.append("")

    # Input parameters
    lines.append("--- Paramètres ---")
    lines.append(f"Ingrédient    : {rlog.main_ingredient or 'aléatoire'}")
    lines.append(f"Appareil      : {rlog.appliance}")
    lines.append(f"Repas         : {rlog.meal_type}")
    lines.append(f"Exclusions    : {', '.join(rlog.exclusions) if rlog.exclusions else 'aucune'}")
    lines.append("")

    # Per-stage details
    draft_entries = [e for e in rlog.stages if e.stage.startswith("draft_attempt_")]
    other_entries = [e for e in rlog.stages if not e.stage.startswith("draft_attempt_")]

    for entry in other_entries:
        if entry.stage == "ideation":
            lines.extend(_render_stage(entry))
            lines.append("")

            # Insert draft attempts right after ideation
            if draft_entries:
                lines.append(f"--- Brouillon ({len(draft_entries)} tentative(s)) ---")
                for de in draft_entries:
                    lines.extend(_render_stage(de))
                lines.append("")
        else:
            lines.extend(_render_stage(entry))
            lines.append("")

    return "\n".join(lines)


def to_log_json(rlog: RecipeLog) -> str:
    """Produces a machine-readable JSON log."""
    data = asdict(rlog)
    # Convert datetime to ISO string
    if isinstance(data.get("created_at"), datetime):
        data["created_at"] = data["created_at"].isoformat()
    return json.dumps(data, ensure_ascii=False, indent=2)


def write_log(recipe: Recipe, rlog: RecipeLog, recipe_path: Path, log_dir: Path | None = None) -> Path:
    """
    Writes both a .log (human-readable) and .log.json (machine-readable)
    file. If log_dir is provided, writes there; otherwise alongside the recipe file.
    """
    filename = recipe_path.stem
    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{filename}.log"
        json_log_path = log_dir / f"{filename}.log.json"
    else:
        log_path = recipe_path.with_suffix(".log")
        json_log_path = recipe_path.with_suffix(".log.json")

    log_path.write_text(to_log(recipe, rlog), encoding="utf-8")
    json_log_path.write_text(to_log_json(rlog), encoding="utf-8")

    return log_path
