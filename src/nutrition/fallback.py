"""
Fallback strategy when CIQUAL returns no match.
Logs severity based on ingredient type (protein vs vegetable).
"""
from src.nutrition import off_client
from src.nutrition.ciqual_loader import CiqualEntry

# Protein-type ingredients where falling back to raw is a high-severity warning
_PROTEIN_KEYWORDS = [
    "poulet", "dinde", "canard", "boeuf", "veau", "agneau", "porc",
    "saumon", "cabillaud", "thon", "lieu", "daurade", "bar",
    "crevette", "moule", "calmar",
]


def is_protein(canonical_name: str) -> bool:
    name = canonical_name.lower()
    return any(k in name for k in _PROTEIN_KEYWORDS)


def resolve(
    canonical_name: str,
    technique: str,
    ciqual_source: str,
    ciqual_entry: CiqualEntry | None,
) -> tuple[dict | None, str, str]:
    """
    Given results from the CIQUAL lookup chain, decide on the final nutrition source.

    Returns:
        (nutrients_dict | None, source_label, warning_message)
        nutrients_dict keys match NutritionInfo fields (per 100g)
    """
    if ciqual_entry is not None and ciqual_source != "not_found":
        severity_note = ""
        if "raw" in ciqual_source and is_protein(canonical_name):
            severity_note = (
                f"AVERTISSEMENT : '{canonical_name}' utilise les valeurs crues (CIQUAL). "
                "Les protéines cuites ont une densité nutritionnelle plus élevée (~20-30%). "
                "Vérifier manuellement."
            )
        elif "raw" in ciqual_source:
            severity_note = (
                f"Info : '{canonical_name}' utilise les valeurs crues (CIQUAL). "
                "Différence estimée < 15% pour les légumes."
            )

        return (
            {
                "calories_kcal": ciqual_entry.calories_kcal,
                "protein_g": ciqual_entry.protein_g,
                "carbs_g": ciqual_entry.carbs_g,
                "fat_g": ciqual_entry.fat_g,
                "fiber_g": ciqual_entry.fiber_g,
                "sodium_mg": ciqual_entry.sodium_mg,
                "sugar_g": ciqual_entry.sugar_g,
            },
            "ciqual",
            severity_note,
        )

    # Step 5: Try Open Food Facts
    off_result = off_client.lookup(canonical_name)
    if off_result is not None:
        return (
            {
                "calories_kcal": off_result.calories_kcal,
                "protein_g": off_result.protein_g,
                "carbs_g": off_result.carbs_g,
                "fat_g": off_result.fat_g,
                "fiber_g": off_result.fiber_g,
                "sodium_mg": off_result.sodium_mg,
                "sugar_g": off_result.sugar_g,
            },
            "open_food_facts",
            "",
        )

    # Step 6: Nothing found
    return (
        None,
        "missing",
        f"AVERTISSEMENT : '{canonical_name}' introuvable dans CIQUAL et Open Food Facts. "
        "Valeurs nutritionnelles non calculées pour cet ingrédient.",
    )
