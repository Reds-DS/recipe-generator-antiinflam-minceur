"""
Batch orchestrator — wave-based recipe generation using Gemini Batch API.
Submits all N recipes per stage as a single batch job, polls for results,
runs local stages, then submits the next wave.
"""
import time
from dataclasses import asdict
from pathlib import Path

from rich.console import Console
from rich.table import Table

from src.config import BATCH_STATE_DIR, settings
from src.cooking.quantity_checker import build_correction_prompt as build_quantity_correction
from src.cooking.quantity_checker import check_quantities
from src.dedup.checker import check_cross_meal_diversity, check_diversity, get_existing_summary
from src.llm import client as llm
from src.models.nutrition import NutritionInfo
from src.models.recipe import RecipeBrief, RecipeDraft, RecipeLog, StageLogEntry
from src.pipeline import (
    stage_01_ideation,
    stage_02_draft,
    stage_03_diet_check,
    stage_05_cooking,
    stage_05b_critic,
    stage_06_format,
    stage_07_image,
)
from src.pipeline.batch_state import BatchRunState, RecipeSlot

console = Console()

MAX_DIVERSITY_RETRIES = 3
MAX_CORRECTION_LOOPS = 2
MAX_CRITIC_LOOPS = 1
MAX_IMAGE_RETRIES = 2


# ── Wave helpers ───────────────────────────────────────────


def _submit_wave(
    state: BatchRunState,
    wave_name: str,
    requests: list[dict],
    model: str,
) -> str:
    """Submit a batch job and record the job name in state. Returns job name."""
    display_name = f"{state.run_id}_{wave_name}"
    job = llm.create_batch_job(model=model, requests=requests, display_name=display_name)
    job_name = job.name
    state.batch_job_names[wave_name] = job_name
    state.current_wave = wave_name
    state.save(BATCH_STATE_DIR)
    console.print(f"[cyan]⏳ Batch soumis : {wave_name} ({len(requests)} requêtes) → {job_name}[/cyan]")
    return job_name


def _poll_until_complete(
    job_name: str,
    state: BatchRunState,
    wave_name: str,
) -> list:
    """Poll until batch job completes. Returns inlined_responses list."""
    start = time.time()
    while True:
        job = llm.poll_batch_job(job_name)
        elapsed_min = (time.time() - start) / 60
        status_name = job.state.name if hasattr(job.state, "name") else str(job.state)
        console.print(f"  [{wave_name}] {status_name} ({elapsed_min:.0f}m écoulées)")

        if status_name == "JOB_STATE_SUCCEEDED":
            return list(job.dest.inlined_responses)

        if status_name == "JOB_STATE_FAILED":
            error_msg = getattr(job, "error", "Unknown error")
            raise RuntimeError(f"Batch job {job_name} failed: {error_msg}")

        if elapsed_min > settings.batch_max_wait_h * 60:
            raise RuntimeError(f"Batch job timed out after {settings.batch_max_wait_h}h")

        state.save(BATCH_STATE_DIR)
        time.sleep(settings.batch_poll_interval_s)


def _get_response_text(resp) -> str | None:
    """Extract text from a batch response, or None on error."""
    if resp.error:
        return None
    if resp.response and resp.response.text:
        return resp.response.text
    return None


def _get_response_image_bytes(resp) -> bytes | None:
    """Extract PNG bytes from a batch image response, or None on error."""
    if resp.error or not resp.response:
        return None
    for candidate in resp.response.candidates:
        for part in candidate.content.parts:
            if part.inline_data is not None:
                return part.inline_data.data
    return None


# ── Wave 1: Ideation ──────────────────────────────────────


def _run_wave_stage1(
    state: BatchRunState,
    dedup_db_path: Path | None,
) -> None:
    """Submit Stage 1 ideation for all active slots, with diversity retries."""
    # Cache summaries per meal_type to avoid redundant DB queries
    summary_cache: dict = {}

    def _get_summary(meal_type: str):
        if meal_type not in summary_cache:
            summary_cache[meal_type] = get_existing_summary(db_path=dedup_db_path, meal_type=meal_type)
        return summary_cache[meal_type]

    # In-memory set for intra-batch dedup
    accepted_keys: set[str] = set()

    for diversity_round in range(MAX_DIVERSITY_RETRIES):
        slots_to_submit = [s for s in state.active_slots() if s.status == "pending" or (s.status == "stage1" and s.brief_json is None)]
        if not slots_to_submit:
            break

        wave_name = "stage1" if diversity_round == 0 else f"stage1_retry{diversity_round}"
        requests = []
        for slot in slots_to_submit:
            existing_summary = _get_summary(slot.meal_type)
            diversity_context = existing_summary.to_prompt_block() + existing_summary.to_cross_meal_block()
            if slot.feedback:
                diversity_context += f"\n\nTENTATIVE PRÉCÉDENTE REJETÉE : {slot.feedback}"
            system, user, max_tokens, thinking_budget = stage_01_ideation.build_request(
                main_ingredient=slot.main_ingredient,
                cuisine_hint=slot.cuisine_hint,
                appliance=state.appliance,
                exclusions=state.exclusions,
                meal_type=slot.meal_type,
                diversity_context=diversity_context,
            )
            requests.append(llm.build_batch_request(system, user, max_tokens, thinking_budget))
            slot.status = "stage1"

        job_name = _submit_wave(state, wave_name, requests, settings.llm_model)
        responses = _poll_until_complete(job_name, state, wave_name)

        # Parse results and check diversity
        all_diverse = True
        for slot, resp in zip(slots_to_submit, responses):
            text = _get_response_text(resp)
            if text is None:
                slot.error = f"Batch error in Stage 1: {getattr(resp, 'error', 'no response')}"
                slot.status = "failed"
                continue

            try:
                brief = stage_01_ideation.parse_response(text, state.appliance, slot.meal_type)
            except (ValueError, Exception) as e:
                slot.diversity_attempts += 1
                if slot.diversity_attempts >= MAX_DIVERSITY_RETRIES:
                    slot.error = f"Stage 1 parse failed after {MAX_DIVERSITY_RETRIES} attempts: {e}"
                    slot.status = "failed"
                else:
                    slot.feedback = str(e)
                    all_diverse = False
                continue

            # Check diversity against DB + in-memory set
            div_result = check_diversity(brief.main_ingredient, brief.ingredients_sketch, db_path=dedup_db_path)
            key = f"{brief.main_ingredient}|{brief.title_candidate}"
            # Cross-meal gate: stricter check between dejeuner <-> diner
            if div_result.is_diverse:
                cross_result = check_cross_meal_diversity(
                    brief.main_ingredient, brief.ingredients_sketch, slot.meal_type, db_path=dedup_db_path,
                )
                if not cross_result.is_diverse:
                    div_result = cross_result
            if div_result.is_diverse and key not in accepted_keys:
                slot.brief_json = brief.model_dump_json()
                slot.status = "stage2"  # ready for next wave
                accepted_keys.add(key)
                console.print(f"  [green]✓[/green] [{slot.index}] {brief.title_candidate}")
            else:
                slot.diversity_attempts += 1
                reason = div_result.reason if not div_result.is_diverse else "Doublon intra-batch"
                if slot.diversity_attempts >= MAX_DIVERSITY_RETRIES:
                    # Accept it anyway after max retries
                    slot.brief_json = brief.model_dump_json()
                    slot.status = "stage2"
                    accepted_keys.add(key)
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] {brief.title_candidate} (diversité non atteinte, accepté)")
                else:
                    slot.feedback = reason
                    all_diverse = False
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Diversité insuffisante : {reason}")

        if all_diverse:
            break

    state.save(BATCH_STATE_DIR)


# ── Wave 2: Draft ─────────────────────────────────────────


def _run_wave_stage2(state: BatchRunState) -> None:
    """Submit Stage 2 draft for all slots at status 'stage2', with correction retries."""
    for correction_round in range(MAX_CORRECTION_LOOPS + 1):
        slots_to_submit = [s for s in state.active_slots() if s.status == "stage2"]
        if not slots_to_submit:
            break

        wave_name = "stage2" if correction_round == 0 else f"stage2_retry{correction_round}"
        requests = []
        for slot in slots_to_submit:
            brief = RecipeBrief.model_validate_json(slot.brief_json)  # type: ignore[arg-type]
            system, user, max_tokens, thinking_budget = stage_02_draft.build_request(
                brief, correction_feedback=slot.feedback,
            )
            requests.append(llm.build_batch_request(system, user, max_tokens, thinking_budget))

        job_name = _submit_wave(state, wave_name, requests, settings.llm_model)
        responses = _poll_until_complete(job_name, state, wave_name)

        all_valid = True
        for slot, resp in zip(slots_to_submit, responses):
            text = _get_response_text(resp)
            if text is None:
                slot.correction_attempts += 1
                if slot.correction_attempts > MAX_CORRECTION_LOOPS:
                    slot.error = f"Batch error in Stage 2: {getattr(resp, 'error', 'no response')}"
                    slot.status = "failed"
                else:
                    slot.feedback = "Erreur de réponse du modèle. Réessaye."
                    all_valid = False
                continue

            brief = RecipeBrief.model_validate_json(slot.brief_json)  # type: ignore[arg-type]
            try:
                draft = stage_02_draft.parse_response(text, brief)
            except (Exception,) as e:
                slot.correction_attempts += 1
                if slot.correction_attempts > MAX_CORRECTION_LOOPS:
                    slot.error = f"Stage 2 parse failed: {e}"
                    slot.status = "failed"
                else:
                    slot.feedback = f"Tentative échouée. Erreur de validation : {e}\nCorrige le JSON."
                    all_valid = False
                continue

            # Local validation: quantity check + pre-diet check
            qty_result = check_quantities(draft, meal_type=slot.meal_type)
            pre_report = stage_03_diet_check.run_pre_nutrition(draft)

            if qty_result.passed and pre_report.overall_passed:
                slot.draft_json = draft.model_dump_json()
                slot.status = "local"  # ready for local stages
                console.print(f"  [green]✓[/green] [{slot.index}] Brouillon validé")
            else:
                slot.correction_attempts += 1
                feedback_parts: list[str] = []
                if not qty_result.passed:
                    feedback_parts.append(build_quantity_correction(qty_result))
                if not pre_report.overall_passed:
                    feedback_parts.append(stage_03_diet_check.build_correction_prompt(pre_report))
                slot.feedback = "\n\n".join(feedback_parts)

                if slot.correction_attempts > MAX_CORRECTION_LOOPS:
                    # Accept with warnings
                    slot.draft_json = draft.model_dump_json()
                    slot.status = "local"
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Brouillon accepté malgré les erreurs")
                else:
                    all_valid = False
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Correction requise (tentative {slot.correction_attempts})")

        if all_valid:
            break

    state.save(BATCH_STATE_DIR)


# ── Local stages (3b, 4, 5) ───────────────────────────────


def _run_local_stages(state: BatchRunState) -> None:
    """Run Stages 3b (post-diet), 4 (nutrition), 5 (cooking) locally for all 'local' slots."""
    for slot in state.active_slots():
        if slot.status != "local":
            continue

        brief = RecipeBrief.model_validate_json(slot.brief_json)  # type: ignore[arg-type]
        draft = RecipeDraft.model_validate_json(slot.draft_json)  # type: ignore[arg-type]

        # Stage 4 — Nutrition (LLM-estimated from draft)
        nutrition = draft.llm_nutrition
        if nutrition is None:
            slot.error = "LLM nutrition missing from draft"
            slot.status = "failed"
            continue
        slot.nutrition_json = nutrition.model_dump_json()

        # Stage 3b — Full diet validation
        post_report = stage_03_diet_check.run_post_nutrition(draft, meal_type=brief.meal_type)

        # Stage 5 — Cooking validation
        draft, cooking_warnings, corrections = stage_05_cooking.run(draft, meal_type=slot.meal_type)
        slot.draft_json = draft.model_dump_json()  # update with cooking corrections

        if corrections:
            for c in corrections:
                console.print(f"  [yellow]⚠ [{slot.index}] Correction cuisson : {c}[/yellow]")

        slot.feedback = ""  # clear feedback for critic stage
        slot.status = "stage5b"

    state.save(BATCH_STATE_DIR)


# ── Wave 3: Critic ─────────────────────────────────────────


def _run_wave_stage5b(state: BatchRunState) -> None:
    """Submit Stage 5b critic for all 'stage5b' slots."""
    for critic_round in range(MAX_CRITIC_LOOPS + 1):
        slots_to_submit = [s for s in state.active_slots() if s.status == "stage5b"]
        if not slots_to_submit:
            break

        wave_name = "stage5b" if critic_round == 0 else f"stage5b_retry{critic_round}"
        requests = []
        for slot in slots_to_submit:
            brief = RecipeBrief.model_validate_json(slot.brief_json)  # type: ignore[arg-type]
            draft = RecipeDraft.model_validate_json(slot.draft_json)  # type: ignore[arg-type]
            nutrition = NutritionInfo.model_validate_json(slot.nutrition_json)  # type: ignore[arg-type]
            system, user, max_tokens, thinking_budget = stage_05b_critic.build_request(draft, nutrition, brief)
            requests.append(llm.build_batch_request(system, user, max_tokens, thinking_budget))

        job_name = _submit_wave(state, wave_name, requests, settings.llm_model)
        responses = _poll_until_complete(job_name, state, wave_name)

        needs_redraft: list[RecipeSlot] = []
        for slot, resp in zip(slots_to_submit, responses):
            text = _get_response_text(resp)
            if text is None:
                # Treat as pass (same as real-time: parse failure = pass)
                slot.status = "stage6"
                continue

            critic_result = stage_05b_critic.parse_response(text)

            if critic_result.passed:
                slot.status = "stage6"
                console.print(f"  [green]✓[/green] [{slot.index}] Critique validée")
            else:
                slot.critic_attempts += 1
                if slot.critic_attempts > MAX_CRITIC_LOOPS:
                    # Accept with warnings
                    slot.status = "stage6"
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Critique non résolue, accepté avec avertissements")
                else:
                    # Need to redraft: go back to stage2
                    correction_prompt = stage_05b_critic.build_correction_prompt(critic_result)
                    slot.feedback = correction_prompt
                    slot.status = "stage2"
                    needs_redraft.append(slot)
                    console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Critique rejetée, régénération...")

        if needs_redraft:
            # Re-run stage 2 → local → 5b for rejected slots
            _run_wave_stage2(state)
            _run_local_stages(state)
            # Loop will re-submit stage5b for remaining slots
        else:
            break

    state.save(BATCH_STATE_DIR)


# ── Wave 4: Format ─────────────────────────────────────────


def _run_wave_stage6(state: BatchRunState) -> None:
    """Submit Stage 6 format for all 'stage6' slots."""
    slots_to_submit = [s for s in state.active_slots() if s.status == "stage6"]
    if not slots_to_submit:
        return

    requests = []
    for slot in slots_to_submit:
        draft = RecipeDraft.model_validate_json(slot.draft_json)  # type: ignore[arg-type]
        system, user, max_tokens, thinking_budget = stage_06_format.build_request(draft)
        requests.append(llm.build_batch_request(system, user, max_tokens, thinking_budget))

    job_name = _submit_wave(state, "stage6", requests, settings.llm_model)
    responses = _poll_until_complete(job_name, state, "stage6")

    for slot, resp in zip(slots_to_submit, responses):
        draft = RecipeDraft.model_validate_json(slot.draft_json)  # type: ignore[arg-type]
        nutrition = NutritionInfo.model_validate_json(slot.nutrition_json)  # type: ignore[arg-type]

        text = _get_response_text(resp)
        if text is None:
            # Fallback: use draft prose directly
            recipe = stage_06_format.parse_response("", draft, nutrition)
        else:
            recipe = stage_06_format.parse_response(text, draft, nutrition)

        slot.recipe_json = recipe.model_dump_json()
        slot.status = "image" if state.generate_image else "done"
        console.print(f"  [green]✓[/green] [{slot.index}] {recipe.title}")

    state.save(BATCH_STATE_DIR)


# ── Wave 5: Image pipeline ────────────────────────────────


def _run_wave_image(state: BatchRunState) -> None:
    """Run image pipeline: 7a (batch) → 7b (batch) → 7c (sequential per recipe for retries)."""
    slots_to_submit = [s for s in state.active_slots() if s.status == "image"]
    if not slots_to_submit:
        return

    # Wave 5a — Image prompt generation (batch)
    console.print("[cyan]--- Image pipeline ---[/cyan]")
    requests_7a = []
    for slot in slots_to_submit:
        from src.models.recipe import Recipe
        recipe = Recipe.model_validate_json(slot.recipe_json)  # type: ignore[arg-type]
        system, user, model, max_tokens, thinking_budget = stage_07_image.build_prompt_request(recipe)
        requests_7a.append(llm.build_batch_request(system, user, max_tokens, thinking_budget))

    job_name_7a = _submit_wave(state, "image_prompt", requests_7a, settings.image_prompt_model)
    responses_7a = _poll_until_complete(job_name_7a, state, "image_prompt")

    for slot, resp in zip(slots_to_submit, responses_7a):
        text = _get_response_text(resp)
        if text:
            slot.image_prompt = stage_07_image.parse_prompt_response(text)
        else:
            slot.image_prompt = None

    # Wave 5b — Image generation (batch)
    slots_with_prompt = [s for s in slots_to_submit if s.image_prompt]
    if slots_with_prompt:
        requests_7b = []
        for slot in slots_with_prompt:
            requests_7b.append(llm.build_batch_image_request(slot.image_prompt, settings.image_size))

        job_name_7b = _submit_wave(state, "image_gen", requests_7b, settings.image_generation_model)
        responses_7b = _poll_until_complete(job_name_7b, state, "image_gen")

        for slot, resp in zip(slots_with_prompt, responses_7b):
            image_bytes = _get_response_image_bytes(resp)
            if image_bytes:
                # Save image bytes to temp file
                img_dir = BATCH_STATE_DIR / state.run_id / "images"
                img_dir.mkdir(parents=True, exist_ok=True)
                img_path = img_dir / f"recipe_{slot.index}.png"
                img_path.write_bytes(image_bytes)
                slot.image_bytes_path = str(img_path)
                slot.image_attempts += 1
                console.print(f"  [green]✓[/green] [{slot.index}] Image générée")
            else:
                console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Image generation failed in batch")
                slot.image_attempts += 1

    # For any images that failed or need critic retry, fall back to real-time per-recipe
    for slot in slots_to_submit:
        if not slot.image_bytes_path and slot.image_prompt:
            # Fallback: try real-time generation
            try:
                from src.models.recipe import Recipe
                recipe = Recipe.model_validate_json(slot.recipe_json)  # type: ignore[arg-type]
                image_result = stage_07_image.run(recipe)
                if image_result.success and image_result.image_bytes:
                    img_dir = BATCH_STATE_DIR / state.run_id / "images"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    img_path = img_dir / f"recipe_{slot.index}.png"
                    img_path.write_bytes(image_result.image_bytes)
                    slot.image_bytes_path = str(img_path)
                    console.print(f"  [green]✓[/green] [{slot.index}] Image générée (fallback temps réel)")
            except Exception as e:
                console.print(f"  [yellow]⚠[/yellow] [{slot.index}] Image fallback failed: {e}")

    # Mark all as done
    for slot in slots_to_submit:
        slot.status = "done"

    state.save(BATCH_STATE_DIR)


# ── Main entry point ───────────────────────────────────────


def run_batch(
    meal_types: list[str],
    main_ingredient: str | None = None,
    cuisine_hint: str | None = None,
    appliance: str = "air_fryer",
    exclusions: list[str] | None = None,
    book_name: str = "default",
    generate_image: bool = True,
    dedup_db_path: Path | None = None,
    resume_run_id: str | None = None,
    pause_after_ideation: bool = False,
) -> BatchRunState:
    """Run the full batch pipeline for N recipes."""

    if resume_run_id:
        state = BatchRunState.load(BATCH_STATE_DIR, resume_run_id)
        console.print(f"[cyan]Reprise du batch {resume_run_id} (vague : {state.current_wave})[/cyan]")
    else:
        slots = [
            RecipeSlot(
                index=i,
                meal_type=mt,
                main_ingredient=main_ingredient,
                cuisine_hint=cuisine_hint,
            )
            for i, mt in enumerate(meal_types)
        ]
        state = BatchRunState(
            book_name=book_name,
            appliance=appliance,
            exclusions=exclusions or [],
            generate_image=generate_image and settings.image_generation_enabled,
            mode="batch",
            pause_after_ideation=pause_after_ideation,
            slots=slots,
        )
        state.save(BATCH_STATE_DIR)
        console.print(f"[bold cyan]Batch {state.run_id} — {len(slots)} recettes[/bold cyan]")

    # Run waves in sequence, skipping already-completed ones
    try:
        # Wave 1: Ideation
        if any(s.status in ("pending", "stage1") for s in state.active_slots()):
            console.print("\n[bold]═══ Vague 1 : Idéation ═══[/bold]")
            _run_wave_stage1(state, dedup_db_path)

        # Pause for review if requested (--review flag)
        if state.pause_after_ideation and not state.review_applied:
            state.current_wave = "review_pending"
            state.save(BATCH_STATE_DIR)
            console.print(
                f"\n[bold yellow]⏸ Pause pour revue. "
                f"État sauvegardé : {state.run_id}[/bold yellow]"
            )
            return state

        # Wave 2: Draft
        if any(s.status == "stage2" for s in state.active_slots()):
            console.print("\n[bold]═══ Vague 2 : Brouillon ═══[/bold]")
            _run_wave_stage2(state)

        # Local stages (3b, 4, 5)
        if any(s.status == "local" for s in state.active_slots()):
            console.print("\n[bold]═══ Étapes locales (3b, 4, 5) ═══[/bold]")
            _run_local_stages(state)

        # Wave 3: Critic
        if any(s.status == "stage5b" for s in state.active_slots()):
            console.print("\n[bold]═══ Vague 3 : Critique ═══[/bold]")
            _run_wave_stage5b(state)

        # Wave 4: Format
        if any(s.status == "stage6" for s in state.active_slots()):
            console.print("\n[bold]═══ Vague 4 : Mise en forme ═══[/bold]")
            _run_wave_stage6(state)

        # Wave 5: Image
        if any(s.status == "image" for s in state.active_slots()):
            console.print("\n[bold]═══ Vague 5 : Images ═══[/bold]")
            _run_wave_image(state)

    except Exception as e:
        state.current_wave = f"error: {e}"
        state.save(BATCH_STATE_DIR)
        console.print(f"\n[red]✗ Erreur batch : {e}[/red]")
        console.print(f"[yellow]État sauvegardé. Reprenez avec : batch-resume {state.run_id}[/yellow]")
        raise

    state.current_wave = "completed"
    state.save(BATCH_STATE_DIR)

    # Print summary
    _print_summary(state)
    return state


def _print_summary(state: BatchRunState) -> None:
    """Print a summary table of batch results."""
    done = [s for s in state.slots if s.status == "done"]
    failed = [s for s in state.slots if s.status == "failed"]

    console.print(f"\n[bold green]═══ Batch terminé ═══[/bold green]")

    table = Table(title=f"Résultats — {state.run_id}")
    table.add_column("#", style="dim")
    table.add_column("Repas")
    table.add_column("Statut")
    table.add_column("Titre")

    for slot in state.slots:
        from src.models.recipe import Recipe
        title = ""
        if slot.recipe_json:
            try:
                recipe = Recipe.model_validate_json(slot.recipe_json)
                title = recipe.title
            except Exception:
                title = "(parse error)"
        elif slot.brief_json:
            try:
                brief = RecipeBrief.model_validate_json(slot.brief_json)
                title = brief.title_candidate
            except Exception:
                pass

        status_str = "[green]✓[/green]" if slot.status == "done" else "[red]✗[/red]"
        error_info = f" — {slot.error}" if slot.error else ""
        table.add_row(str(slot.index), slot.meal_type, status_str, f"{title}{error_info}")

    console.print(table)
    console.print(f"  Réussies : [green]{len(done)}[/green]  |  Échouées : [red]{len(failed)}[/red]  |  Total : {len(state.slots)}")
