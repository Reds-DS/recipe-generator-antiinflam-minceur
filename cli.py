"""
Recipe Generator v2 — CLI entry point
Usage: docker compose run app [COMMAND] [OPTIONS]
"""
import json
import os
import tempfile
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from src.constants import MEAL_TYPE_FOLDERS, VALID_MEAL_TYPES as _VALID_MEAL_TYPES

app = typer.Typer(help="Générateur de recettes low-GI pour livre de cuisine.")
console = Console()


def atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    """Écrit `content` dans `path` de manière atomique : tmp file + os.replace."""
    tmp_fd, tmp_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding=encoding) as f:
            f.write(content)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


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
        technique=ideation_details.get("technique", ""),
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
    from src.recipe_pipeline import orchestrator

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
    meal_type: Annotated[str, typer.Option("--meal-type", "-m", help="Type de repas : petit-dejeuner, dejeuner, collation, diner, dessert")] = "diner",
    count: Annotated[int, typer.Option("--count", "-n", help="Nombre de recettes à générer")] = 1,
    distribution: Annotated[str | None, typer.Option(
        "--distribution", "-d",
        help="Distribution par type : '2 petit-dejeuner, 3 dejeuner, 2 dessert, 3 diner'"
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
      generate -d "2 petit-dejeuner, 3 dejeuner, 2 dessert, 3 diner"   # 10 recettes mixtes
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
        from src.recipe_pipeline import orchestrator, review as review_mod
        from src.recipe_pipeline.batch_state import BatchRunState, RecipeSlot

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
    from src.recipe_pipeline import stage_03_diet_check, stage_04_nutrition, stage_05_cooking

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
    from src.recipe_pipeline import stage_04_nutrition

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


@app.command("export-recipes-pdf")
def export_recipes_pdf(
    book: Annotated[str, typer.Option("--book", "-b", help="Nom du livre")],
    meal_type: Annotated[str | None, typer.Option("--meal-type", "-m", help="Type de repas à exporter (ex: dessert). Omis = tous.")] = None,
    title: Annotated[str | None, typer.Option("--title", "-t", help="Nom affiché du livre (défaut : nom du dossier).")] = None,
) -> None:
    """Exporte les recettes d'un livre (ou d'un type de repas) en PDF professionnel."""
    from src.config import GENERATED_DIR
    from src.constants import MEAL_TYPE_LABELS_FR
    from src.planning import recipe_loader

    book_dir = GENERATED_DIR / book
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] livre introuvable : {book_dir}")
        raise typer.Exit(1)

    console.print(f"[cyan]Chargement des recettes depuis {book_dir}...[/cyan]")
    recipes_by_meal = recipe_loader.load_cookbook(book_dir)

    if meal_type:
        if meal_type not in _VALID_MEAL_TYPES:
            console.print(
                f"[bold red]Erreur :[/bold red] --meal-type '{meal_type}' invalide. "
                f"Valeurs acceptées : {', '.join(sorted(_VALID_MEAL_TYPES))}"
            )
            raise typer.Exit(1)
        recipes = sorted(recipes_by_meal.get(meal_type, []), key=lambda r: r.title)
        section_title = MEAL_TYPE_LABELS_FR.get(meal_type, meal_type).title() + "s"
        filename = f"{meal_type}_recipes.pdf"
    else:
        recipes = sorted(
            [r for lst in recipes_by_meal.values() for r in lst],
            key=lambda r: r.title,
        )
        section_title = "Toutes les recettes"
        filename = "all_recipes.pdf"

    if not recipes:
        console.print("[yellow]Aucune recette trouvée.[/yellow]")
        raise typer.Exit(1)

    console.print(f"[cyan]{len(recipes)} recettes à exporter...[/cyan]")

    try:
        from src.output.pdf import render_recipe_book_pdf
    except ImportError as e:
        console.print(
            f"[bold red]Erreur :[/bold red] WeasyPrint n'est pas installé ({e}). "
            f"Reconstruis l'image Docker pour activer la sortie PDF."
        )
        raise typer.Exit(1)

    with console.status("[bold cyan]Génération du PDF..."):
        pdf_bytes = render_recipe_book_pdf(
            recipes=recipes,
            book_dir=book_dir,
            section_title=section_title,
            book_name=title or book,
        )

    out_dir = book_dir / "Export"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / filename
    out_path.write_bytes(pdf_bytes)
    console.print(f"[green]✓ PDF exporté : {out_path} ({len(recipes)} recettes)[/green]")


@app.command("batch-status")
def batch_status(
    run_id: Annotated[str | None, typer.Argument(help="ID du batch (optionnel, liste tous si omis)")] = None,
) -> None:
    """Affiche le statut d'un batch ou liste tous les batchs."""
    from src.config import BATCH_STATE_DIR
    from src.recipe_pipeline.batch_state import BatchRunState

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
    from src.recipe_pipeline import orchestrator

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
    from src.recipe_pipeline import review as review_mod
    from src.recipe_pipeline.batch_state import BatchRunState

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


@app.command("init-manifest")
def init_manifest(
    book: Annotated[str, typer.Option("--book", "-b", help="Nom du livre (dossier dans data/generated_recipes/)")],
    objective: Annotated[str | None, typer.Option("--objective", help="Objectif du livre (texte libre)")] = None,
    daily_kcal: Annotated[int | None, typer.Option("--daily-kcal", help="Cible kcal/jour pour le plan")] = None,
    force: Annotated[bool, typer.Option("--force/--no-force", help="Écrase un manifeste existant")] = False,
) -> None:
    """Crée le fichier cookbook.json dans le dossier du livre."""
    from src.config import GENERATED_DIR
    from src.planning import manifest as manifest_mod

    book_dir = GENERATED_DIR / book
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] livre introuvable : {book_dir}")
        raise typer.Exit(1)

    path = manifest_mod.manifest_path(book_dir)
    if path.exists() and not force:
        console.print(
            f"[yellow]⚠ Manifeste existant : {path}. "
            f"Utilise --force pour écraser.[/yellow]"
        )
        raise typer.Exit(1)

    manifest = manifest_mod.default_for(
        cookbook_name=book,
        objective=objective,
        daily_kcal=daily_kcal,
    )
    written = manifest_mod.save(manifest, book_dir)
    console.print(f"[green]✓ Manifeste écrit : {written}[/green]")
    console.print(f"  Objectif : {manifest.objective}")
    console.print(f"  Cible kcal/jour : {manifest.target_daily_kcal}")


@app.command("meal-plan")
def meal_plan(
    book: Annotated[str, typer.Option("--book", "-b", help="Nom du livre")],
    days: Annotated[int, typer.Option("--days", help="Nombre de jours du plan")] = 30,
    seed: Annotated[int, typer.Option("--seed", help="Graine aléatoire pour reproductibilité")] = 42,
    output: Annotated[str, typer.Option("--output", "-o", help="Format de sortie : md, json, csv, pdf, all")] = "all",
    use_llm_aliases: Annotated[bool, typer.Option(
        "--use-llm-aliases/--no-llm-aliases",
        help="Utilise un LLM pour fusionner les ingrédients similaires (cache persistant)"
    )] = True,
    reset_aliases: Annotated[bool, typer.Option(
        "--reset-aliases",
        help="Vide le cache d'alias avant de générer (force un re-calcul LLM)"
    )] = False,
) -> None:
    """Construit un plan de N jours + liste de courses pour un livre."""
    from datetime import datetime as _dt

    from src.config import GENERATED_DIR
    from src.output import meal_plan_formatter
    from src.planning import manifest as manifest_mod
    from src.planning import meal_planner, recipe_loader

    book_dir = GENERATED_DIR / book
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] livre introuvable : {book_dir}")
        raise typer.Exit(1)

    try:
        manifest = manifest_mod.load(book_dir)
    except FileNotFoundError as e:
        console.print(f"[bold red]Erreur :[/bold red] {e}")
        raise typer.Exit(1)

    console.print(f"[cyan]Chargement des recettes depuis {book_dir}...[/cyan]")
    recipes_by_meal = recipe_loader.load_cookbook(book_dir)
    totals = {mt: len(lst) for mt, lst in recipes_by_meal.items()}
    summary = ", ".join(f"{v} {k}" for k, v in totals.items())
    console.print(f"[dim]{summary}[/dim]")

    console.print(f"[cyan]Construction du plan sur {days} jours (seed={seed})...[/cyan]")
    try:
        plan = meal_planner.build_plan(
            recipes_by_meal=recipes_by_meal,
            manifest=manifest,
            days=days,
            seed=seed,
        )
    except ValueError as e:
        console.print(f"[bold red]Erreur :[/bold red] {e}")
        raise typer.Exit(1)

    if reset_aliases:
        from src.planning.alias_cache import AliasCache
        AliasCache(book_dir).reset()
        console.print(f"[yellow]Cache d'alias vide : {book_dir / 'aliases.db'}[/yellow]")

    recipes_by_id = recipe_loader.flat_index(recipes_by_meal)
    from src.planning import week_slicer

    if use_llm_aliases:
        console.print("[cyan]Resolution des alias d'ingredients (LLM)...[/cyan]")
    weeks = week_slicer.build_weeks(
        plan, recipes_by_id,
        book_dir=book_dir,
        use_llm_aliases=use_llm_aliases,
    )
    plan = plan.model_copy(update={"weeks": weeks})
    for w in weeks:
        n_items = sum(len(v) for v in w.course_list.items_by_category.values())
        console.print(f"[dim]  semaine {w.week_number}: {n_items} articles[/dim]")

    out_dir = book_dir / "MealPlan"
    out_dir.mkdir(parents=True, exist_ok=True)
    date_tag = _dt.now().strftime("%Y-%m-%d")
    stem = f"meal_plan_{date_tag}_seed{seed}"

    wrote: list[Path] = []
    if output in ("md", "all"):
        p = out_dir / f"{stem}.md"
        p.write_text(meal_plan_formatter.to_markdown(plan), encoding="utf-8")
        wrote.append(p)
    if output in ("json", "all"):
        p = out_dir / f"{stem}.json"
        p.write_text(meal_plan_formatter.to_json(plan), encoding="utf-8")
        wrote.append(p)
    if output in ("csv", "all"):
        p = out_dir / f"{stem}.csv"
        p.write_text(meal_plan_formatter.to_csv(plan), encoding="utf-8")
        wrote.append(p)
    if output in ("pdf", "all"):
        try:
            from src.output.pdf import render_to_pdf
        except ImportError as e:
            console.print(
                f"[bold red]Erreur :[/bold red] WeasyPrint n'est pas installe ({e}). "
                f"Reconstruis l'image Docker pour activer la sortie PDF."
            )
            raise typer.Exit(1)
        p = out_dir / f"{stem}.pdf"
        p.write_bytes(render_to_pdf(plan, book_dir, recipes_by_id))
        wrote.append(p)

    for p in wrote:
        console.print(f"[green]OK : {p}[/green]")

    avg_kcal = plan.avg_daily_nutrition.calories_kcal
    week_counts = [
        sum(len(v) for v in w.course_list.items_by_category.values())
        for w in weeks
    ]
    console.print(
        f"\n[bold cyan]Plan :[/bold cyan] {len(plan.days)} jours, "
        f"{avg_kcal:.0f} kcal/jour en moyenne "
        f"(cible : {manifest.target_daily_kcal}), {len(weeks)} semaines"
    )
    console.print(
        f"[bold cyan]Listes de courses :[/bold cyan] "
        f"par semaine : {', '.join(str(c) for c in week_counts)}"
    )


@app.command("regenerate-missing-images")
def regenerate_missing_images(
    book: Annotated[str, typer.Option("--book", "-b", help="Nom du livre")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Liste seulement, ne génère rien")] = False,
) -> None:
    """Génère uniquement les images manquantes (Stage 7) pour les recettes d'un livre."""
    import json as _json

    from src.config import GENERATED_DIR
    from src.models.recipe import Recipe
    from src.recipe_pipeline import stage_07_image

    book_dir = GENERATED_DIR / book
    if not book_dir.exists():
        console.print(f"[bold red]Erreur :[/bold red] livre introuvable : {book_dir}")
        raise typer.Exit(1)

    # Find recipes whose image_path is None or whose target file is missing.
    targets: list[tuple[Recipe, Path, Path]] = []  # (recipe, json_path, expected_image_path)
    for meal_key, folder_name in MEAL_TYPE_FOLDERS.items():
        json_dir = book_dir / folder_name / "JSON"
        img_dir = book_dir / folder_name / "IMG"
        if not json_dir.exists():
            continue
        from src.planning.recipe_loader import _normalise_legacy_fields
        for jp in sorted(json_dir.glob("*.json")):
            try:
                raw = _json.loads(jp.read_text(encoding="utf-8"))
                _normalise_legacy_fields(raw)
                recipe = Recipe.model_validate(raw)
            except Exception as e:  # noqa: BLE001
                console.print(f"[yellow]Recette invalide ignorée : {jp.name} ({e})[/yellow]")
                continue
            existing = Path(recipe.image_path) if recipe.image_path else None
            if existing and existing.is_file():
                continue
            slug = recipe.title.lower().replace(" ", "_").replace("/", "-")[:60]
            targets.append((recipe, jp, img_dir / f"{slug}.png"))

    if not targets:
        console.print("[green]Toutes les recettes ont déjà une image. Rien à faire.[/green]")
        return

    console.print(f"[cyan]{len(targets)} recette(s) sans image :[/cyan]")
    for r, _, p in targets:
        console.print(f"  - {r.title}  ->  {p.name}")

    if dry_run:
        console.print("[dim](--dry-run : aucune image générée)[/dim]")
        return

    successes = failures = 0
    for i, (recipe, json_path, img_path) in enumerate(targets, start=1):
        console.print(f"\n[bold cyan][{i}/{len(targets)}] {recipe.title}[/bold cyan]")
        try:
            result = stage_07_image.run(recipe)
        except Exception as e:  # noqa: BLE001
            console.print(f"[red]Échec : {e}[/red]")
            failures += 1
            continue

        if not result.image_bytes:
            console.print(f"[red]Aucune image renvoyée : {result.failure_reason}[/red]")
            failures += 1
            continue

        img_path.parent.mkdir(parents=True, exist_ok=True)
        img_path.write_bytes(result.image_bytes)

        # Update the JSON in place with the new image_path.
        raw = _json.loads(json_path.read_text(encoding="utf-8"))
        raw["image_path"] = str(img_path)
        json_path.write_text(_json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        status = "OK" if result.success else "OK (critique non-passé)"
        console.print(f"[green]{status} : {img_path}[/green]")
        successes += 1

    console.print(
        f"\n[bold cyan]Terminé :[/bold cyan] {successes} générée(s), {failures} échec(s)"
    )


if __name__ == "__main__":
    app()
