"""
Renders a validated Recipe to Markdown, JSON, or plain text.
"""
import json
from datetime import datetime
from pathlib import Path

from src.models.recipe import Recipe


def to_json(recipe: Recipe) -> str:
    return recipe.model_dump_json(indent=2, exclude_none=False)


def to_markdown(recipe: Recipe) -> str:
    lines: list[str] = []
    af = recipe.air_fryer
    n = recipe.nutrition_per_serving

    lines.append(f"# {recipe.title}")
    lines.append("")
    lines.append(recipe.intro)
    lines.append("")

    lines.append("## Informations")
    lines.append(f"- **Portions :** {recipe.servings} personnes")
    lines.append(f"- **Préparation :** {recipe.prep_time_min} min")
    lines.append(f"- **Cuisson :** {recipe.cook_time_min} min")
    lines.append(f"- **Régime :** {', '.join(recipe.diet_tags)}")
    lines.append("")

    if af:
        lines.append("## Réglages friteuse à air")
        lines.append(f"- **Température :** {af.temperature_c}°C / {af.temperature_f}°F")
        if af.cooking_time_max_min is not None:
            lines.append(
                f"- **Durée :** {af.cooking_time_min}–{af.cooking_time_max_min} min "
                f"(vérifier à {af.cooking_time_min} min)"
            )
        else:
            lines.append(f"- **Durée :** {af.cooking_time_min} min")
        lines.append(f"- **Préchauffage :** {'Oui' if af.preheat_required else 'Non'}")
        if af.basket_load:
            label = "Couche unique" if af.basket_load == "single_layer" else "Panier chargé"
            lines.append(f"- **Charge panier :** {label}")
        if af.shake_interval_min:
            lines.append(f"- **Secouer :** toutes les {af.shake_interval_min} min")
        if af.notes:
            lines.append(f"- **Notes :** {af.notes}")
        lines.append(
            "\n> *Temps et températures indicatifs — vérifier la cuisson à mi-parcours.*"
        )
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


def to_log(recipe: Recipe) -> str:
    """
    Produces a structured log entry for a generated recipe.
    Includes all validation warnings, GI ambiguity notices, and nutrition confidence.
    """
    lines: list[str] = []
    lines.append(f"=== LOG RECETTE : {recipe.title} ===")
    lines.append(f"ID            : {recipe.id}")
    lines.append(f"Généré le     : {recipe.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Validation    : {'VALIDE' if recipe.validation_passed else 'INVALIDE'}")

    n = recipe.nutrition_per_serving
    if n:
        lines.append(f"Nutrition     : source={n.source}, confiance={n.confidence}")
        if n.missing_ingredients:
            lines.append(
                f"Ingrédients sans données : {', '.join(n.missing_ingredients)}"
            )

    # Separate GI ambiguity warnings from other warnings
    gi_ambiguity = [w for w in recipe.validation_warnings if "Ambiguïté IG" in w]
    other_warnings = [w for w in recipe.validation_warnings if "Ambiguïté IG" not in w]

    if gi_ambiguity:
        lines.append("")
        lines.append(f"--- Ambiguïtés IG ({len(gi_ambiguity)}) ---")
        for w in gi_ambiguity:
            lines.append(f"  [AMBIGUÏTÉ IG] {w}")

    if other_warnings:
        lines.append("")
        lines.append(f"--- Autres avertissements ({len(other_warnings)}) ---")
        for w in other_warnings:
            lines.append(f"  [AVERT.] {w}")

    if not gi_ambiguity and not other_warnings:
        lines.append("Aucun avertissement.")

    lines.append("")
    return "\n".join(lines)


def write_log(recipe: Recipe, recipe_path: Path) -> Path:
    """
    Writes a .log file alongside the recipe output file.
    Always written when a recipe is saved, even if there are no warnings.
    """
    log_path = recipe_path.with_suffix(".log")
    log_path.write_text(to_log(recipe), encoding="utf-8")
    return log_path
