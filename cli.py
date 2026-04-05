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

MEAL_TYPE_FOLDERS = {
    "petit-dejeuner": "Petit-déjeuner",
    "dejeuner": "Déjeuner",
    "collation": "Collation",
    "diner": "Dîner",
}


def _parse_distribution(distribution: str) -> list[str]:
    """Parse a distribution string like '2 petit-dejeuner, 3 dejeuner, 3 collation, 2 diner'.

    Returns a flat list of meal types, e.g. ['petit-dejeuner', 'petit-dejeuner', 'dejeuner', ...].
    """
    meal_types: list[str] = []
    for part in distribution.split(","):
        part = part.strip()
        if not part:
            continue
        tokens = part.split()
        if len(tokens) != 2:
            raise typer.BadParameter(
                f"Format invalide : '{part}'. Attendu : 'N type' (ex: '2 dejeuner')."
            )
        count_str, mt = tokens
        try:
            count = int(count_str)
        except ValueError:
            raise typer.BadParameter(f"'{count_str}' n'est pas un nombre valide dans '{part}'.")
        if mt not in _VALID_MEAL_TYPES:
            raise typer.BadParameter(
                f"Type de repas '{mt}' invalide. "
                f"Valeurs acceptées : {', '.join(sorted(_VALID_MEAL_TYPES))}"
            )
        meal_types.extend([mt] * count)
    return meal_types


def _generate_one(
    *,
    main_ingredient: str | None,
    cuisine: str | None,
    appliance_key: str,
    exclusions: list[str],
    meal_type: str,
    output: str,
    save: bool,
    book_name: str = "default",
    recipe_num: int | None = None,
    total: int | None = None,
    generate_image: bool = True,
) -> bool:
    """Generate a single recipe. Returns True on success, False on failure."""
    from src.config import GENERATED_DIR
    from src.dedup import checker as dedup
    from src.output import formatter
    from src.pipeline import orchestrator

    label = f"[{recipe_num}/{total}] " if recipe_num and total else ""

    # Determine book-scoped dedup DB path
    book_dir = GENERATED_DIR / book_name
    book_dir.mkdir(parents=True, exist_ok=True)
    dedup_db_path = book_dir / "dedup.db"

    try:
        recipe, rlog, image_result = orchestrator.generate(
            main_ingredient=main_ingredient,
            cuisine_hint=cuisine,
            appliance=appliance_key,
            exclusions=exclusions,
            meal_type=meal_type,
            dedup_db_path=dedup_db_path,
            generate_image=generate_image,
        )
    except RuntimeError as e:
        console.print(f"[bold red]{label}Erreur :[/bold red] {e}")
        return False

    # Dedup check
    dedup_result = dedup.check(recipe, db_path=dedup_db_path)
    if dedup_result.is_duplicate:
        console.print(f"[bold red]{label}Doublon détecté :[/bold red] {dedup_result.reason}")
        return False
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
        filename = recipe.title.lower().replace(" ", "_").replace("/", "-")[:60]

        folder_name = MEAL_TYPE_FOLDERS[meal_type]

        # Save image if available
        if image_result and image_result.image_bytes:
            img_dir = book_dir / folder_name / "IMG"
            img_dir.mkdir(parents=True, exist_ok=True)
            img_path = img_dir / f"{filename}.png"
            img_path.write_bytes(image_result.image_bytes)
            recipe = recipe.model_copy(update={"image_path": str(img_path)})
            status = "[green]✓[/green]" if image_result.success else "[yellow]⚠[/yellow]"
            console.print(f"{status} Image sauvegardée : {img_path}")

        # Save to structured subfolders
        md_dir = book_dir / folder_name / "Md"
        json_dir = book_dir / folder_name / "JSON"
        log_dir = book_dir / folder_name / "LOG"
        md_dir.mkdir(parents=True, exist_ok=True)
        json_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)

        md_path = md_dir / f"{filename}.md"
        md_path.write_text(formatter.to_markdown(recipe), encoding="utf-8")
        json_path = json_dir / f"{filename}.json"
        json_path.write_text(formatter.to_json(recipe), encoding="utf-8")
        path = md_path
        console.print(f"[green]✓ Sauvegardé : {md_path}[/green]")
        console.print(f"[green]✓ Sauvegardé : {json_path}[/green]")
        log_path = formatter.write_log(recipe, rlog, path, log_dir=log_dir)

        if recipe.validation_warnings:
            gi_count = sum(1 for w in recipe.validation_warnings if "Ambiguïté IG" in w)
            suffix = f" dont {gi_count} ambiguïté(s) IG" if gi_count else ""
            console.print(
                f"[yellow]⚠ Log écrit : {log_path} "
                f"({len(recipe.validation_warnings)} avertissement(s){suffix})[/yellow]"
            )
        else:
            console.print(f"[dim]Log écrit : {log_path}[/dim]")
        # Extract ideation metadata for diversity tracking
        ideation_details = {}
        for stage in rlog.stages:
            if stage.stage == "ideation":
                ideation_details = stage.details
                break
        dedup.register(
            recipe,
            main_ingredient=ideation_details.get("main_ingredient", ""),
            cuisine_style=ideation_details.get("cuisine_style", ""),
            ingredients_sketch=ideation_details.get("ingredients_sketch", []),
            db_path=dedup_db_path,
        )

    return True


@app.command()
def generate(
    main_ingredient: Annotated[str | None, typer.Option("--main-ingredient", "-i", help="Ingrédient principal")] = None,
    cuisine: Annotated[str | None, typer.Option("--cuisine", "-c", help="Style culinaire souhaité")] = None,
    appliance: Annotated[str, typer.Option("--appliance", "-a", help="Appareil: air-fryer, oven, stovetop, any")] = "air-fryer",
    exclude: Annotated[str | None, typer.Option("--exclude", "-e", help="Ingrédients à exclure, séparés par des virgules")] = None,
    output: Annotated[str, typer.Option("--output", "-o", help="Format: markdown, json, text")] = "markdown",
    save: Annotated[bool, typer.Option("--save/--no-save", help="Sauvegarder dans data/generated_recipes/")] = True,
    meal_type: Annotated[str, typer.Option("--meal-type", "-m", help="Type de repas : petit-dejeuner, dejeuner, collation, diner")] = "diner",
    count: Annotated[int, typer.Option("--count", "-n", help="Nombre de recettes à générer")] = 1,
    distribution: Annotated[str | None, typer.Option(
        "--distribution", "-d",
        help="Distribution par type : '2 petit-dejeuner, 3 dejeuner, 3 collation, 2 diner'"
    )] = None,
    book: Annotated[str, typer.Option(
        "--book", "-b",
        help="Nom du livre (dossier dans data/generated_recipes/). Utilise une diversité scopée au livre."
    )] = "default",
    no_image: Annotated[bool, typer.Option(
        "--no-image",
        help="Désactiver la génération d'image pour la recette."
    )] = False,
) -> None:
    """Génère une ou plusieurs recettes low-GI & minceur pour 2 personnes.

    Exemples :
      generate                                    # 1 recette dîner
      generate --count 5                          # 5 recettes dîner
      generate --count 3 --meal-type dejeuner     # 3 recettes déjeuner
      generate -d "2 petit-dejeuner, 3 dejeuner, 3 collation, 2 diner"  # 10 recettes mixtes
    """
    appliance_key = appliance.replace("-", "_")
    exclusions = [e.strip() for e in exclude.split(",")] if exclude else []

    # Build the list of meal types to generate
    if distribution:
        meal_types = _parse_distribution(distribution)
    else:
        if meal_type not in _VALID_MEAL_TYPES:
            console.print(
                f"[bold red]Erreur :[/bold red] --meal-type '{meal_type}' invalide. "
                f"Valeurs acceptées : {', '.join(sorted(_VALID_MEAL_TYPES))}"
            )
            raise typer.Exit(1)
        meal_types = [meal_type] * count

    total = len(meal_types)

    if total > 1:
        # Show summary
        from collections import Counter
        dist = Counter(meal_types)
        summary = ", ".join(f"{v} {k}" for k, v in sorted(dist.items()))
        console.print(f"\n[bold cyan]Génération de {total} recettes : {summary}[/bold cyan]\n")

    success = 0
    failed = 0

    for i, mt in enumerate(meal_types, 1):
        if total > 1:
            console.print(f"\n[bold]{'═' * 60}[/bold]")
            console.print(f"[bold cyan]Recette {i}/{total} — {mt}[/bold cyan]")
            console.print(f"[bold]{'═' * 60}[/bold]")

        ok = _generate_one(
            main_ingredient=main_ingredient,
            cuisine=cuisine,
            appliance_key=appliance_key,
            exclusions=exclusions,
            meal_type=mt,
            output=output,
            save=save,
            book_name=book,
            recipe_num=i if total > 1 else None,
            total=total if total > 1 else None,
            generate_image=not no_image,
        )
        if ok:
            success += 1
        else:
            failed += 1

    if total > 1:
        console.print(f"\n[bold]{'═' * 60}[/bold]")
        console.print(
            f"[bold green]✓ {success} recette(s) générée(s)[/bold green]"
            + (f" [bold red]| {failed} échec(s)[/bold red]" if failed else "")
        )


@app.command("build-nutrition-db")
def build_nutrition_db() -> None:
    """Construit la base SQLite locale à partir des fichiers XML CIQUAL 2025."""
    from src.config import CIQUAL_XML_DIR
    from src.nutrition.ciqual_loader import build_db

    if not CIQUAL_XML_DIR.exists() or not list(CIQUAL_XML_DIR.glob("alim_*.xml")):
        console.print(
            "[bold red]Erreur :[/bold red] Fichiers XML CIQUAL introuvables dans "
            f"{CIQUAL_XML_DIR}.\n"
            "Téléchargez les fichiers XML CIQUAL 2025 depuis "
            "https://www.data.gouv.fr et placez-les dans data/ciqual/"
        )
        raise typer.Exit(1)

    console.print(f"[dim]Fichiers XML CIQUAL trouvés dans {CIQUAL_XML_DIR}[/dim]")

    with console.status("Construction de la base SQLite CIQUAL (XML)..."):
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


@app.command("create-book")
def create_book(
    name: Annotated[str, typer.Argument(help="Nom du livre (dossier à créer)")],
) -> None:
    """Crée la structure de dossiers pour un nouveau livre de recettes."""
    from src.config import GENERATED_DIR

    book_dir = GENERATED_DIR / name
    if book_dir.exists():
        console.print(f"[yellow]⚠ Le dossier '{name}' existe déjà.[/yellow]")
        raise typer.Exit(1)

    for folder in MEAL_TYPE_FOLDERS.values():
        for sub in ("JSON", "Md", "LOG", "IMG"):
            (book_dir / folder / sub).mkdir(parents=True, exist_ok=True)
    (book_dir / "Export").mkdir(parents=True, exist_ok=True)

    console.print(f"[green]✓ Livre créé : {book_dir}[/green]")
    for folder in MEAL_TYPE_FOLDERS.values():
        console.print(f"  📁 {folder}/  (JSON/, Md/, LOG/, IMG/)")
    console.print(f"  📁 Export/")


@app.command("export-book")
def export_book(
    name: Annotated[str, typer.Argument(help="Nom du livre à exporter")],
) -> None:
    """Exporte toutes les recettes d'un livre en fichier CSV (tab-delimited, UTF-16)."""
    from src.config import GENERATED_DIR
    from src.output.csv_export import build_indesign_txt

    book_dir = GENERATED_DIR / name
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] Dossier '{name}' introuvable dans {GENERATED_DIR}")
        raise typer.Exit(1)

    source_dirs = [book_dir / folder / "Md" for folder in MEAL_TYPE_FOLDERS.values()]
    output_path = book_dir / "Export" / "recipes_indesign.txt"

    count = build_indesign_txt(source_dirs, output_path)
    if count == 0:
        console.print("[yellow]Aucune recette .md trouvée dans le livre.[/yellow]")
    else:
        console.print(f"[green]✓ Export créé : {output_path} ({count} recettes)[/green]")


if __name__ == "__main__":
    app()
