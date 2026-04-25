"""One-off: run the new Stage 4 nutrition on an existing recipe JSON."""
import json
import sys
from pathlib import Path

from src.models.recipe import RecipeDraft
from src.recipe_pipeline import stage_04_nutrition


def main() -> None:
    path = Path(sys.argv[1])
    raw = json.loads(path.read_text(encoding="utf-8"))

    # The file was saved as a `Recipe`, which is a superset of `RecipeDraft` fields
    # minus a few (no llm_model for example). Use model_construct-style validation
    # via model_validate to tolerate extras.
    draft = RecipeDraft.model_validate(raw)

    print(f"Recipe : {draft.title}")
    print(f"Ingredients : {len(draft.ingredients)}")
    print()

    technique = "air_fryer"
    nutrition, warnings = stage_04_nutrition.run(draft, technique=technique)

    print("── Résultat Stage 4 (nouveau pipeline CIQUAL + LLM) ──")
    print(f"  Source     : {nutrition.source}")
    print(f"  Confiance  : {nutrition.confidence}")
    print()
    print("  Par portion :")
    print(f"    Calories  : {nutrition.calories_kcal:.1f} kcal")
    print(f"    Protéines : {nutrition.protein_g:.1f} g")
    print(f"    Glucides  : {nutrition.carbs_g:.1f} g")
    print(f"    - dont sucres : {nutrition.sugar_g:.1f} g")
    print(f"    Lipides   : {nutrition.fat_g:.1f} g")
    print(f"    Fibres    : {nutrition.fiber_g:.1f} g")
    print(f"    Sodium    : {nutrition.sodium_mg:.1f} mg")
    print()
    print(f"  Ingrédients sans candidat CIQUAL : {nutrition.missing_ingredients}")
    print()
    print("  Avertissements :")
    for w in warnings:
        print(f"    - {w}")

    # Per-ingredient provenance (attached by Stage 4)
    print()
    print("  Provenance par ingrédient :")
    for ing in draft.ingredients:
        src = getattr(ing, "nutrition_source", "—")
        code = getattr(ing, "ciqual_alim_code", None)
        print(f"    {ing.name:55s} → {src} (alim_code={code})")


if __name__ == "__main__":
    main()
