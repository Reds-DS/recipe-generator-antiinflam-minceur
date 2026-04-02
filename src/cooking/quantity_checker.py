"""
Stage 5b — Per-person quantity plausibility checks.
All bounds are per person (total ÷ 2 since servings is always 2).
"""
from dataclasses import dataclass

from src.models.recipe import Ingredient, RecipeDraft

SERVINGS = 2

# Per-person bounds (grams or ml)
_BOUNDS = {
    "sel": (0, 5),
    "sauce soja": (0, 30),
    "huile": (0, 30),
    "beurre": (0, 30),
    "protein": (80, 250),
    "total_raw": (300, 800),
}

_PROTEIN_KEYWORDS = [
    "poulet", "poisson", "boeuf", "veau", "agneau", "porc", "crevette",
    "saumon", "thon", "cabillaud", "tofu", "oeuf", "lentilles", "pois chiches",
]
_OIL_KEYWORDS = ["huile", "beurre", "margarine"]
_SALT_KEYWORDS = ["sel", "sauce soja", "tamari", "miso"]


@dataclass
class QuantityCheckResult:
    passed: bool
    warnings: list[str]


def _classify(ingredient: Ingredient) -> str | None:
    name = ingredient.canonical_name.lower()
    if any(k in name for k in _PROTEIN_KEYWORDS):
        return "protein"
    if any(k in name for k in _OIL_KEYWORDS):
        return "oil"
    if any(k in name for k in _SALT_KEYWORDS):
        return "salt"
    return None


def check_quantities(draft: RecipeDraft) -> QuantityCheckResult:
    warnings: list[str] = []

    total_raw_g = sum(i.quantity_g for i in draft.ingredients)
    total_protein_g = sum(
        i.quantity_g for i in draft.ingredients if _classify(i) == "protein"
    )
    total_oil_g = sum(
        i.quantity_g for i in draft.ingredients if _classify(i) == "oil"
    )
    total_salt_g = sum(
        i.quantity_g for i in draft.ingredients if _classify(i) == "salt"
    )

    per_person_raw = total_raw_g / SERVINGS
    per_person_protein = total_protein_g / SERVINGS
    per_person_oil = total_oil_g / SERVINGS
    per_person_salt = total_salt_g / SERVINGS

    lo, hi = _BOUNDS["total_raw"]
    if per_person_raw < lo:
        warnings.append(
            f"Poids brut total trop faible : {total_raw_g:.0f}g pour 2 personnes "
            f"({per_person_raw:.0f}g/pers, minimum attendu {lo}g/pers)."
        )
    if per_person_raw > hi * 2:
        warnings.append(
            f"Poids brut total suspect : {total_raw_g:.0f}g pour 2 personnes "
            f"({per_person_raw:.0f}g/pers). La recette a peut-être été écrite pour 4 personnes."
        )

    if total_protein_g > 0:
        lo, hi = _BOUNDS["protein"]
        if per_person_protein < lo:
            warnings.append(
                f"Quantité de protéine faible : {per_person_protein:.0f}g/pers "
                f"(minimum attendu {lo}g/pers)."
            )
        if per_person_protein > hi * 2:
            warnings.append(
                f"Quantité de protéine suspecte : {per_person_protein:.0f}g/pers "
                f"(maximum attendu {hi}g/pers). Vérifier si la recette est pour 4 personnes."
            )

    if per_person_oil > _BOUNDS["huile"][1]:
        warnings.append(
            f"Quantité d'huile/matière grasse élevée : {per_person_oil:.0f}g/pers "
            f"(maximum recommandé {_BOUNDS['huile'][1]}g/pers)."
        )

    if per_person_salt > _BOUNDS["sel"][1]:
        warnings.append(
            f"Quantité de sel/sauce salée élevée : {per_person_salt:.1f}g/pers "
            f"(maximum recommandé {_BOUNDS['sel'][1]}g/pers)."
        )

    return QuantityCheckResult(passed=len(warnings) == 0, warnings=warnings)


def build_correction_prompt(result: QuantityCheckResult) -> str:
    """Convert a failed quantity check into a correction instruction for Stage 2."""
    lines = [
        "Les quantités de la recette semblent incorrectes pour 2 personnes. "
        "Corrections requises :"
    ]
    for i, w in enumerate(result.warnings, 1):
        lines.append(f"{i}. {w}")
    lines.append(
        "\nRévise les quantités pour qu'elles correspondent exactement à 2 portions. "
        "Ne rédige pas une recette pour 4 personnes."
    )
    return "\n".join(lines)
