"""
Recipe Generator v2 — CLI entry point
Usage: docker compose run app [COMMAND] [OPTIONS]
"""
import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(help="Générateur de recettes low-GI pour livre de cuisine.")
console = Console()


_VALID_MEAL_TYPES = {"petit-dejeuner", "dejeuner", "collation", "diner"}


@app.command()
def generate(
    main_ingredient: Annotated[str | None, typer.Option("--main-ingredient", "-i", help="Ingrédient principal")] = None,
    cuisine: Annotated[str | None, typer.Option("--cuisine", "-c", help="Style culinaire souhaité")] = None,
    appliance: Annotated[str, typer.Option("--appliance", "-a", help="Appareil: air-fryer, oven, stovetop, any")] = "air-fryer",
    exclude: Annotated[str | None, typer.Option("--exclude", "-e", help="Ingrédients à exclure, séparés par des virgules")] = None,
    output: Annotated[str, typer.Option("--output", "-o", help="Format: markdown, json, text")] = "markdown",
    save: Annotated[bool, typer.Option("--save/--no-save", help="Sauvegarder dans data/generated_recipes/")] = False,
    meal_type: Annotated[str, typer.Option("--meal-type", "-m", help="Type de repas : petit-dejeuner, dejeuner, collation, diner")] = "diner",
) -> None:
    """Génère une recette low-GI & minceur pour 2 personnes."""
    from src.config import GENERATED_DIR
    from src.dedup import checker as dedup
    from src.output import formatter
    from src.pipeline import orchestrator

    if meal_type not in _VALID_MEAL_TYPES:
        console.print(
            f"[bold red]Erreur :[/bold red] --meal-type '{meal_type}' invalide. "
            f"Valeurs acceptées : {', '.join(sorted(_VALID_MEAL_TYPES))}"
        )
        raise typer.Exit(1)

    appliance_key = appliance.replace("-", "_")
    exclusions = [e.strip() for e in exclude.split(",")] if exclude else []

    try:
        recipe = orchestrator.generate(
            main_ingredient=main_ingredient,
            cuisine_hint=cuisine,
            appliance=appliance_key,
            exclusions=exclusions,
            meal_type=meal_type,
        )
    except RuntimeError as e:
        console.print(f"[bold red]Erreur :[/bold red] {e}")
        raise typer.Exit(1)

    # Dedup check
    dedup_result = dedup.check(recipe)
    if dedup_result.is_duplicate:
        console.print(f"[bold red]Doublon détecté :[/bold red] {dedup_result.reason}")
        raise typer.Exit(1)
    if dedup_result.reason:
        console.print(f"[yellow]⚠ {dedup_result.reason}[/yellow]")

    # Output
    if output == "json":
        rendered = formatter.to_json(recipe)
    else:
        rendered = formatter.to_markdown(recipe)

    console.print("\n" + rendered)

    # Save
    if save:
        GENERATED_DIR.mkdir(parents=True, exist_ok=True)
        filename = recipe.title.lower().replace(" ", "_").replace("/", "-")[:60]
        if output == "json":
            path = GENERATED_DIR / f"{filename}.json"
            path.write_text(formatter.to_json(recipe), encoding="utf-8")
        else:
            path = GENERATED_DIR / f"{filename}.md"
            path.write_text(formatter.to_markdown(recipe), encoding="utf-8")
        console.print(f"[green]✓ Sauvegardé : {path}[/green]")
        log_path = formatter.write_log(recipe, path)
        if recipe.validation_warnings:
            gi_count = sum(1 for w in recipe.validation_warnings if "Ambiguïté IG" in w)
            suffix = f" dont {gi_count} ambiguïté(s) IG" if gi_count else ""
            console.print(
                f"[yellow]⚠ Log écrit : {log_path} "
                f"({len(recipe.validation_warnings)} avertissement(s){suffix})[/yellow]"
            )
        else:
            console.print(f"[dim]Log écrit : {log_path}[/dim]")
        dedup.register(recipe)


@app.command("build-nutrition-db")
def build_nutrition_db() -> None:
    """Télécharge le CSV CIQUAL 2025 et construit la base SQLite locale."""
    import httpx
    from src.config import CIQUAL_CSV, DATA_DIR
    from src.nutrition.ciqual_loader import build_db

    DATA_DIR.mkdir(exist_ok=True)

    if not CIQUAL_CSV.exists():
        console.print("[cyan]Téléchargement de CIQUAL 2025...[/cyan]")
        from src.config import CIQUAL_DOWNLOAD_URL
        try:
            with httpx.stream("GET", CIQUAL_DOWNLOAD_URL, follow_redirects=True, timeout=60) as r:
                r.raise_for_status()
                CIQUAL_CSV.write_bytes(r.read())
            console.print(f"[green]✓ CIQUAL téléchargé : {CIQUAL_CSV}[/green]")
        except Exception as e:
            console.print(f"[red]Erreur de téléchargement : {e}[/red]")
            console.print(
                "Téléchargez manuellement le fichier CSV depuis "
                "https://www.data.gouv.fr et placez-le dans data/ciqual_2025.csv"
            )
            raise typer.Exit(1)
    else:
        console.print(f"[dim]CIQUAL CSV déjà présent : {CIQUAL_CSV}[/dim]")

    with console.status("Construction de la base SQLite CIQUAL..."):
        build_db()
    console.print("[green]✓ Base nutritionnelle CIQUAL prête.[/green]")


@app.command("nutrition-lookup")
def nutrition_lookup(
    ingredient: Annotated[str, typer.Argument(help="Nom de l'ingrédient en français")],
    technique: Annotated[str, typer.Option(help="Technique: air_fryer, oven, grill, pan_fry, steamed, boiled")] = "air_fryer",
) -> None:
    """Recherche les valeurs nutritionnelles d'un ingrédient (CIQUAL puis Open Food Facts)."""
    from src.nutrition import ciqual_loader, fallback

    entry, source = ciqual_loader.lookup(ingredient, technique)
    nutrients, final_source, warning = fallback.resolve(ingredient, technique, source, entry)

    if warning:
        console.print(f"[yellow]⚠ {warning}[/yellow]")

    if nutrients is None:
        console.print(f"[red]Aucune donnée trouvée pour '{ingredient}'.[/red]")
        return

    t = Table(title=f"Nutrition pour '{ingredient}' (source: {final_source}, 100g)")
    t.add_column("Nutriment")
    t.add_column("Valeur", justify="right")
    t.add_row("Énergie", f"{nutrients['calories_kcal']:.1f} kcal")
    t.add_row("Protéines", f"{nutrients['protein_g']:.1f} g")
    t.add_row("Glucides", f"{nutrients['carbs_g']:.1f} g")
    t.add_row("Lipides", f"{nutrients['fat_g']:.1f} g")
    t.add_row("Fibres", f"{nutrients['fiber_g']:.1f} g")
    t.add_row("Sodium", f"{nutrients['sodium_mg']:.1f} mg")
    t.add_row("Sucres", f"{nutrients['sugar_g']:.1f} g")
    console.print(t)
    if entry:
        console.print(f"[dim]Entrée CIQUAL : '{entry.name_fr}' (code {entry.alim_code})[/dim]")


@app.command("validate-recipe")
def validate_recipe(
    file: Annotated[Path, typer.Argument(help="Chemin vers un fichier JSON de recette")]
) -> None:
    """Valide une recette existante (fichier JSON) sans la régénérer."""
    from src.models.recipe import RecipeDraft
    from src.pipeline import stage_03_diet_check, stage_04_nutrition, stage_05_cooking

    if not file.exists():
        console.print(f"[red]Fichier introuvable : {file}[/red]")
        raise typer.Exit(1)

    draft = RecipeDraft.model_validate_json(file.read_text(encoding="utf-8"))

    with console.status("Calcul nutritionnel..."):
        nutrition, warnings = stage_04_nutrition.run(draft)
    for w in warnings:
        console.print(f"[yellow]⚠ {w}[/yellow]")

    report = stage_03_diet_check.run_post_nutrition(draft)
    draft, cooking_warnings, corrections = stage_05_cooking.run(draft)

    console.print(f"\n[bold]Résultat diététique :[/bold] {'✓ VALIDE' if report.overall_passed else '✗ INVALIDE'}")
    for v in report.blocking_violations:
        console.print(f"  [red]✗[/red] {v}")
    for w in report.warnings + cooking_warnings:
        console.print(f"  [yellow]⚠[/yellow] {w}")
    for c in corrections:
        console.print(f"  [cyan]→[/cyan] {c}")

    console.print(f"\n[bold]Nutrition par portion :[/bold]")
    console.print(
        f"  {nutrition.calories_kcal} kcal | P: {nutrition.protein_g}g | "
        f"G: {nutrition.carbs_g}g | L: {nutrition.fat_g}g | "
        f"Fibres: {nutrition.fiber_g}g | Sel: {nutrition.sodium_mg}mg"
    )
    console.print(f"  Source : {nutrition.source} (confiance : {nutrition.confidence})")


@app.command("show-air-fryer-table")
def show_air_fryer_table() -> None:
    """Affiche le tableau de référence des réglages friteuse à air."""
    from src.cooking.air_fryer_table import get_baselines

    baselines = get_baselines()
    t = Table(title="Réglages friteuse à air — valeurs de référence")
    t.add_column("Ingrédient")
    t.add_column("Temp. (°C)", justify="center")
    t.add_column("Durée (min/100g)", justify="center")
    t.add_column("Préchauffage", justify="center")
    t.add_column("Secouer", justify="center")

    for key, b in baselines.items():
        t.add_row(
            key,
            f"{b.temp_c_min}–{b.temp_c_max}",
            f"{b.time_min_per_100g}–{b.time_max_per_100g}",
            "Oui" if b.preheat else "Non",
            f"/{b.shake_interval_min} min" if b.shake else "Non",
        )
    console.print(t)


if __name__ == "__main__":
    app()
