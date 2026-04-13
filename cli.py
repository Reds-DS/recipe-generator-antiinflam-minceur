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


def _save_realtime_output(
    *,
    recipe,
    rlog,
    image_result,
    meal_type: str,
    book_dir: Path,
    dedup_db_path: Path,
    output: str,
    save: bool,
    label: str = "",
) -> bool:
    """Run dedup check, render, save files, and register. Returns False if duplicate."""
    from src.dedup import checker as dedup
    from src.output import formatter

    dedup_result = dedup.check(recipe, db_path=dedup_db_path)
    if dedup_result.is_duplicate:
        console.print(f"[bold red]{label}Doublon détecté :[/bold red] {dedup_result.reason}")
        return False
    if dedup_result.reason:
        console.print(f"[yellow]⚠ {dedup_result.reason}[/yellow]")

    rendered = formatter.to_json(recipe) if output == "json" else formatter.to_markdown(recipe)
    console.print("\n" + rendered)

    if not save:
        return True

    filename = recipe.title.lower().replace(" ", "_").replace("/", "-")[:60]
    folder_name = MEAL_TYPE_FOLDERS[meal_type]

    if image_result and image_result.image_bytes:
        img_dir = book_dir / folder_name / "IMG"
        img_dir.mkdir(parents=True, exist_ok=True)
        img_path = img_dir / f"{filename}.png"
        img_path.write_bytes(image_result.image_bytes)
        recipe = recipe.model_copy(update={"image_path": str(img_path)})
        status = "[green]✓[/green]" if image_result.success else "[yellow]⚠[/yellow]"
        console.print(f"{status} Image sauvegardée : {img_path}")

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
    console.print(f"[green]✓ Sauvegardé : {md_path}[/green]")
    console.print(f"[green]✓ Sauvegardé : {json_path}[/green]")
    log_path = formatter.write_log(recipe, rlog, md_path, log_dir=log_dir)

    if recipe.validation_warnings:
        gi_count = sum(1 for w in recipe.validation_warnings if "Ambiguïté IG" in w)
        suffix = f" dont {gi_count} ambiguïté(s) IG" if gi_count else ""
        console.print(
            f"[yellow]⚠ Log écrit : {log_path} "
            f"({len(recipe.validation_warnings)} avertissement(s){suffix})[/yellow]"
        )
    else:
        console.print(f"[dim]Log écrit : {log_path}[/dim]")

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
        meal_type=rlog.meal_type,
        db_path=dedup_db_path,
    )
    return True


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
    from src.pipeline import orchestrator

    label = f"[{recipe_num}/{total}] " if recipe_num and total else ""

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

    return _save_realtime_output(
        recipe=recipe,
        rlog=rlog,
        image_result=image_result,
        meal_type=meal_type,
        book_dir=book_dir,
        dedup_db_path=dedup_db_path,
        output=output,
        save=save,
        label=label,
    )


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
    review: Annotated[bool, typer.Option(
        "--review",
        help="Pause après l'idéation : écrit un fichier de revue, puis quitte. "
             "Reprendre avec : generate-resume <run_id>."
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

    # ── Real-time + review : run only ideation, then pause ──
    if review:
        from src.config import BATCH_STATE_DIR, GENERATED_DIR
        from src.pipeline import orchestrator, review as review_mod
        from src.pipeline.batch_state import BatchRunState, RecipeSlot

        book_dir = GENERATED_DIR / book
        book_dir.mkdir(parents=True, exist_ok=True)
        dedup_db_path = book_dir / "dedup.db"

        slots: list[RecipeSlot] = []
        for i, mt in enumerate(meal_types):
            console.print(f"\n[bold cyan]Idéation {i+1}/{len(meal_types)} — {mt}[/bold cyan]")
            try:
                brief, attempts = orchestrator.ideate_only(
                    main_ingredient=main_ingredient,
                    cuisine_hint=cuisine,
                    appliance=appliance_key,
                    exclusions=exclusions,
                    meal_type=mt,
                    dedup_db_path=dedup_db_path,
                )
                slots.append(RecipeSlot(
                    index=i,
                    meal_type=mt,
                    main_ingredient=main_ingredient,
                    cuisine_hint=cuisine,
                    brief_json=brief.model_dump_json(),
                    status="stage2",
                    diversity_attempts=attempts,
                ))
            except Exception as e:  # noqa: BLE001
                console.print(f"[red]✗ Idéation échouée pour {mt} : {e}[/red]")
                slots.append(RecipeSlot(
                    index=i, meal_type=mt,
                    main_ingredient=main_ingredient, cuisine_hint=cuisine,
                    status="failed", error=str(e),
                ))

        state = BatchRunState(
            book_name=book,
            appliance=appliance_key,
            exclusions=exclusions,
            generate_image=not no_image,
            pause_after_ideation=True,
            current_wave="review_pending",
            slots=slots,
        )
        state.save(BATCH_STATE_DIR)
        review_path = review_mod.write_review_file(state, BATCH_STATE_DIR)
        console.print(f"\n[bold cyan]Fichier de revue : {review_path}[/bold cyan]")
        console.print(
            f"[dim]Décochez les recettes à rejeter puis :[/dim] "
            f"docker compose run app generate-resume {state.run_id}"
        )
        return

    # ── Real-time mode (default) ──────────────────────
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


@app.command("ciqual-lookup")
def ciqual_lookup(
    ingredient: Annotated[str, typer.Argument(help="Nom/ingredient canonique à chercher dans CIQUAL")],
    technique: Annotated[str, typer.Option("--technique", "-t", help="Technique de cuisson : air_fryer, oven, grill, pan_fry, steamed, boiled")] = "air_fryer",
    limit: Annotated[int, typer.Option("--limit", "-n", help="Nombre maximum de candidats à afficher")] = 8,
) -> None:
    """Inspecte la tokenisation et les candidats CIQUAL pour un ingrédient.

    Outil de debug pour le matcher : affiche les mots normalisés (après accents
    et stemming), puis la liste des rows CIQUAL retournés par lookup_candidates.
    """
    from src.nutrition import ciqual_loader

    words = ciqual_loader._normalize_words(ingredient)
    console.print(f"[dim]Entrée :[/dim] {ingredient}")
    console.print(f"[dim]Mots normalisés :[/dim] {words}")
    console.print(f"[dim]Technique :[/dim] {technique}\n")

    candidates = ciqual_loader.lookup_candidates(ingredient, technique=technique, limit=limit)
    if not candidates:
        console.print("[red]Aucun candidat.[/red]")
        return

    t = Table(title=f"Candidats CIQUAL ({len(candidates)})")
    t.add_column("alim_code", style="cyan")
    t.add_column("Nom FR")
    t.add_column("kcal", justify="right")
    t.add_column("P", justify="right")
    t.add_column("G", justify="right")
    t.add_column("L", justify="right")
    t.add_column("F", justify="right")
    for c in candidates:
        t.add_row(
            str(c.alim_code), c.name_fr,
            f"{c.calories_kcal:.0f}", f"{c.protein_g:.1f}",
            f"{c.carbs_g:.1f}", f"{c.fat_g:.1f}",
            f"{c.fiber_g:.1f}",
        )
    console.print(t)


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


@app.command("recompute-nutrition")
def recompute_nutrition(
    source: Annotated[str, typer.Argument(help="Livre source (dossier dans data/generated_recipes/)")],
    dest: Annotated[str, typer.Argument(help="Livre destination (sera créé, ou écrasé avec --force)")],
    force: Annotated[bool, typer.Option("--force", help="Écraser le livre destination s'il existe.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Calculer sans écrire de fichiers.")] = False,
    technique: Annotated[str, typer.Option("--technique", "-t", help="Technique de cuisson CIQUAL.")] = "air_fryer",
) -> None:
    """Recopie un livre et recalcule ses valeurs nutritionnelles via le nouveau Stage 4.

    Remplace uniquement `nutrition_per_serving` et `validation_warnings` dans chaque
    JSON, réécrit `image_path` pour pointer vers V2, régénère le .md. Les images,
    logs, dedup.db et tous les autres champs sont conservés tels quels.
    """
    import shutil
    from collections import Counter

    from src.config import GENERATED_DIR
    from src.models.recipe import Recipe, RecipeDraft
    from src.output import formatter
    from src.pipeline import stage_04_nutrition

    src_dir = GENERATED_DIR / source
    dst_dir = GENERATED_DIR / dest

    if not src_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] Livre source '{source}' introuvable.")
        raise typer.Exit(1)

    if dst_dir.exists() and not force and not dry_run:
        console.print(
            f"[bold red]Erreur :[/bold red] '{dest}' existe déjà. "
            "Utilisez --force pour écraser, ou --dry-run pour simuler."
        )
        raise typer.Exit(1)

    # 1. Copie récursive. Si la destination existe déjà (reprise avec --force),
    # on NE recopie PAS depuis la source, sinon on écraserait les JSON déjà
    # recalculés avec les valeurs d'origine. On opère en place.
    if dry_run:
        console.print(f"[dim]-- dry-run : pas de copie --[/dim]")
    elif dst_dir.exists():
        console.print(f"[cyan]📁 Reprise en place : {dst_dir}[/cyan]")
    else:
        shutil.copytree(src_dir, dst_dir)
        console.print(f"[cyan]📁 Copié : {src_dir} → {dst_dir}[/cyan]")

    # 2. Collecte des JSON à traiter.
    target_dir = dst_dir if not dry_run else src_dir
    json_files: list[tuple[str, Path]] = []  # (meal_folder, json_path)
    for meal_folder in MEAL_TYPE_FOLDERS.values():
        json_dir = target_dir / meal_folder / "JSON"
        if not json_dir.exists():
            continue
        for p in sorted(json_dir.glob("*.json")):
            json_files.append((meal_folder, p))

    total = len(json_files)
    if total == 0:
        console.print("[yellow]Aucune recette à traiter.[/yellow]")
        return

    console.print(f"[bold cyan]{total} recettes à recalculer[/bold cyan]\n")

    # 3. Boucle principale.
    failures: list[tuple[Path, str]] = []
    confidence_counts: Counter = Counter()
    total_ingredients = 0
    total_ciqual_hits = 0
    total_alias_hits = 0
    total_matcher_hits = 0

    skipped_already_done = 0
    for idx, (meal_folder, json_path) in enumerate(json_files, 1):
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
            draft = RecipeDraft.model_validate(raw)
        except Exception as e:  # noqa: BLE001
            console.print(f"[red][{idx}/{total}] ✗ {json_path.name} — parse failed: {e}[/red]")
            failures.append((json_path, f"parse: {e}"))
            continue

        # Idempotence : si la recette est déjà en "llm_ciqual", on la saute.
        existing_source = (raw.get("nutrition_per_serving") or {}).get("source")
        if existing_source == "llm_ciqual":
            skipped_already_done += 1
            console.print(f"[dim][{idx}/{total}] ⊘ {draft.title} — déjà recalculée[/dim]")
            continue

        try:
            nutrition, warnings = stage_04_nutrition.run(draft, technique=technique)
        except Exception as e:  # noqa: BLE001
            console.print(f"[red][{idx}/{total}] ✗ {draft.title} — Stage 4 failed: {e}[/red]")
            failures.append((json_path, f"stage4: {e}"))
            continue

        alias_hits = getattr(draft, "_nutrition_alias_hits", 0)
        matcher_hits = getattr(draft, "_nutrition_matcher_hits", 0)
        ciqual_hits = alias_hits + matcher_hits
        ing_count = len(draft.ingredients) or 1
        confidence_counts[nutrition.confidence] += 1
        total_ingredients += ing_count
        total_ciqual_hits += ciqual_hits
        total_alias_hits += alias_hits
        total_matcher_hits += matcher_hits

        console.print(
            f"[{idx}/{total}] [green]✓[/green] {draft.title} — "
            f"{nutrition.confidence} ({ciqual_hits}/{ing_count} CIQUAL, "
            f"{alias_hits} alias)"
        )

        if dry_run:
            continue

        # 4. Mise à jour du JSON.
        raw["nutrition_per_serving"] = nutrition.model_dump()
        raw["validation_warnings"] = list(warnings)  # remplace par les warnings Stage 4
        if raw.get("image_path") and source in raw["image_path"]:
            raw["image_path"] = raw["image_path"].replace(source, dest, 1)
        json_path.write_text(
            json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 5. Re-rendu du markdown.
        try:
            recipe = Recipe.model_validate(raw)
            md_dir = target_dir / meal_folder / "Md"
            md_dir.mkdir(parents=True, exist_ok=True)
            md_path = md_dir / f"{json_path.stem}.md"
            md_path.write_text(formatter.to_markdown(recipe), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            console.print(f"[yellow]  ⚠ re-render markdown échoué : {e}[/yellow]")

    # 6. Récapitulatif.
    console.print(f"\n[bold]{'═' * 60}[/bold]")
    processed = total - len(failures) - skipped_already_done
    console.print(
        f"[bold]Terminé — {processed} recalculées, "
        f"{skipped_already_done} déjà faites, {len(failures)} échecs (sur {total})[/bold]"
    )
    console.print(
        f"  Confiance : "
        f"[green]high {confidence_counts['high']}[/green]  "
        f"[yellow]medium {confidence_counts['medium']}[/yellow]  "
        f"[red]low {confidence_counts['low']}[/red]"
    )
    if total_ingredients:
        console.print(
            f"  Hits CIQUAL : {total_ciqual_hits}/{total_ingredients} "
            f"({100 * total_ciqual_hits / total_ingredients:.1f} %) — "
            f"dont {total_alias_hits} via alias, {total_matcher_hits} via matcher"
        )
    if failures:
        console.print(f"\n[red]Échecs ({len(failures)}) :[/red]")
        for p, reason in failures:
            console.print(f"  • {p.name} — {reason}")


@app.command("export-book")
def export_book(
    name: Annotated[str, typer.Argument(help="Nom du livre à exporter")],
    host_data_path: Annotated[str, typer.Option("--host-data-path", help="Chemin Windows vers le dossier data/ (pour les chemins d'images)")] = "",
) -> None:
    """Exporte toutes les recettes d'un livre en fichier CSV (tab-delimited, UTF-16)."""
    from src.config import GENERATED_DIR
    from src.output.csv_export import build_indesign_txt

    book_dir = GENERATED_DIR / name
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] Dossier '{name}' introuvable dans {GENERATED_DIR}")
        raise typer.Exit(1)

    source_dirs = [book_dir / folder / "Md" for folder in MEAL_TYPE_FOLDERS.values()]
    output_dir = book_dir / "Export"

    count = build_indesign_txt(source_dirs, output_dir, host_base_path=host_data_path)
    if count == 0:
        console.print("[yellow]Aucune recette .md trouvée dans le livre.[/yellow]")
    else:
        console.print(f"[green]✓ Export créé dans {output_dir}/ ({count} recettes)[/green]")


@app.command("batch-status")
def batch_status(
    run_id: Annotated[str | None, typer.Argument(help="ID du batch (optionnel, liste tous si omis)")] = None,
) -> None:
    """Affiche le statut d'un batch ou liste tous les batchs."""
    from src.config import BATCH_STATE_DIR
    from src.pipeline.batch_state import BatchRunState

    if run_id is None:
        runs = BatchRunState.list_runs(BATCH_STATE_DIR)
        if not runs:
            console.print("[dim]Aucun batch trouvé.[/dim]")
            return
        t = Table(title="Batchs de génération")
        t.add_column("Run ID", style="cyan")
        t.add_column("Livre")
        t.add_column("Vague")
        t.add_column("Total", justify="right")
        t.add_column("Terminées", justify="right", style="green")
        t.add_column("Échouées", justify="right", style="red")
        t.add_column("Ignorées", justify="right", style="dim")
        t.add_column("En cours", justify="right", style="yellow")
        for r in runs:
            t.add_row(
                r["run_id"][:12] + "...",
                r["book_name"],
                r["current_wave"],
                str(r["total"]),
                str(r["done"]),
                str(r["failed"]),
                str(r.get("skipped", 0)),
                str(r["in_progress"]),
            )
        console.print(t)
        return

    try:
        state = BatchRunState.load(BATCH_STATE_DIR, run_id)
    except FileNotFoundError:
        console.print(f"[red]Batch {run_id} introuvable.[/red]")
        raise typer.Exit(1)

    t = Table(title=f"Batch {state.run_id}")
    t.add_column("#", style="dim")
    t.add_column("Repas")
    t.add_column("Statut")
    t.add_column("Tentatives D/C/I")
    t.add_column("Erreur")

    for slot in state.slots:
        status_icon = {
            "done": "[green]✓[/green]",
            "failed": "[red]✗[/red]",
            "skipped": "[dim]⊘ ignorée[/dim]",
        }.get(slot.status, f"[yellow]{slot.status}[/yellow]")
        t.add_row(
            str(slot.index),
            slot.meal_type,
            status_icon,
            f"{slot.diversity_attempts}/{slot.correction_attempts}/{slot.image_attempts}",
            slot.error or "",
        )
    console.print(t)
    console.print(f"Vague courante : [cyan]{state.current_wave}[/cyan]")


def _resume_realtime(state, book_dir: Path, dedup_db_path: Path, output: str, save: bool) -> None:
    """Resume a real-time run after review: draft + save kept slots."""
    from src.config import BATCH_STATE_DIR
    from src.models.recipe import RecipeBrief
    from src.pipeline import orchestrator

    pending = [s for s in state.slots if s.status == "stage2" and s.brief_json]
    total = len(pending)
    success = 0
    failed = 0

    for i, slot in enumerate(pending, 1):
        console.print(f"\n[bold]{'═' * 60}[/bold]")
        console.print(f"[bold cyan]Recette {i}/{total} — {slot.meal_type}[/bold cyan]")
        console.print(f"[bold]{'═' * 60}[/bold]")

        brief = RecipeBrief.model_validate_json(slot.brief_json)
        try:
            recipe, rlog, image_result = orchestrator.generate_from_brief(
                brief,
                appliance=state.appliance,
                exclusions=state.exclusions,
                meal_type=slot.meal_type,
                main_ingredient=slot.main_ingredient,
                generate_image=state.generate_image,
                diversity_attempts=slot.diversity_attempts,
                ideation_source="reviewed",
            )
        except RuntimeError as e:
            console.print(f"[bold red]Erreur :[/bold red] {e}")
            slot.status = "failed"
            slot.error = str(e)
            state.save(BATCH_STATE_DIR)
            failed += 1
            continue

        ok = _save_realtime_output(
            recipe=recipe,
            rlog=rlog,
            image_result=image_result,
            meal_type=slot.meal_type,
            book_dir=book_dir,
            dedup_db_path=dedup_db_path,
            output=output,
            save=save,
            label=f"[{i}/{total}] ",
        )
        if ok:
            slot.status = "done"
            success += 1
        else:
            slot.status = "failed"
            failed += 1
        state.save(BATCH_STATE_DIR)

    state.current_wave = "completed"
    state.save(BATCH_STATE_DIR)

    console.print(f"\n[bold]{'═' * 60}[/bold]")
    console.print(
        f"[bold green]✓ {success} recette(s) générée(s)[/bold green]"
        + (f" [bold red]| {failed} échec(s)[/bold red]" if failed else "")
    )


@app.command("generate-resume")
def generate_resume(
    run_id: Annotated[str, typer.Argument(help="ID de la run à reprendre")],
    output: Annotated[str, typer.Option("--output", "-o", help="Format: markdown, json")] = "markdown",
    save: Annotated[bool, typer.Option("--save/--no-save", help="Sauvegarder dans data/generated_recipes/")] = True,
) -> None:
    """Reprend une run après revue des idéations (--review).

    Lit `data/batch_state/{run_id}_review.md`, applique les choix (lignes décochées →
    recettes ignorées), puis génère les recettes gardées.
    """
    from src.config import BATCH_STATE_DIR, GENERATED_DIR
    from src.pipeline import review as review_mod
    from src.pipeline.batch_state import BatchRunState

    try:
        state = BatchRunState.load(BATCH_STATE_DIR, run_id)
    except FileNotFoundError:
        console.print(f"[red]Run {run_id} introuvable.[/red]")
        raise typer.Exit(1)

    book_dir = GENERATED_DIR / state.book_name
    book_dir.mkdir(parents=True, exist_ok=True)
    dedup_db_path = book_dir / "dedup.db"

    if state.pause_after_ideation and not state.review_applied:
        review_path = BATCH_STATE_DIR / f"{run_id}_review.md"
        if not review_path.exists():
            console.print(f"[red]Fichier de revue introuvable : {review_path}[/red]")
            raise typer.Exit(1)
        decisions = review_mod.parse_review_file(review_path)
        kept, skipped = review_mod.apply_review_decisions(state, decisions)
        state.save(BATCH_STATE_DIR)
        console.print(f"[cyan]Revue appliquée : {kept} gardée(s), {skipped} rejetée(s)[/cyan]")
        if kept == 0:
            console.print("[yellow]Aucune recette gardée. Arrêt.[/yellow]")
            return

    _resume_realtime(state, book_dir, dedup_db_path, output, save)


if __name__ == "__main__":
    app()
