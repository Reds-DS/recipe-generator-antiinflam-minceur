"""
Stage 4 — nutrition. LLM picks the best CIQUAL candidate per ingredient
and computes per-serving totals.
"""
from src.nutrition.ciqual_loader import CiqualEntry

SYSTEM = """Tu es un expert en nutrition. Tu reçois les ingrédients d'une recette
(quantités en grammes pour 2 portions) et, pour chaque ingrédient, une liste de
candidats issus de la table CIQUAL 2025 (valeurs pour 100 g).

Pour chaque ingrédient :
  1. Choisis le candidat CIQUAL qui correspond le mieux à l'ingrédient réel
     ET au mode de cuisson indiqué. Si aucun candidat ne convient (mauvaise
     catégorie, incohérent), mets ciqual_alim_code à null et estime les
     valeurs en t'appuyant sur tes connaissances nutritionnelles.
  2. Calcule les apports de cet ingrédient pour la recette entière (2 portions) :
         valeur_ingredient = valeur_pour_100g × quantité_g / 100
  3. Remplis per_ingredient avec le code CIQUAL choisi (ou null), son nom,
     la quantité, et les 7 valeurs calculées pour la recette entière.

Ensuite, pour per_serving :
  4. Fais la somme des apports de tous les ingrédients, puis divise par 2
     (2 portions). Arrondis chaque valeur à 1 décimale.

Règles :
  - Respecte strictement le schéma JSON.
  - Ordre : per_ingredient suit l'ordre des ingrédients fournis.
  - Valeurs ≥ 0. Pas de négatifs.
  - reasoning : 1 à 2 phrases sur les choix difficiles (ex: "pas de candidat
    adéquat pour 'feuille de brick', estimé comme pâte feuilletée").

Réponds uniquement avec le JSON conforme au schéma."""


def build_system() -> str:
    return SYSTEM


def _format_candidates(candidates: list[CiqualEntry]) -> str:
    if not candidates:
        return "    (aucun candidat CIQUAL — estime les valeurs)"
    lines = []
    for c in candidates:
        lines.append(
            f"    - [{c.alim_code}] {c.name_fr} | "
            f"{c.calories_kcal:.1f} kcal, "
            f"P {c.protein_g:.1f}g, G {c.carbs_g:.1f}g, "
            f"L {c.fat_g:.1f}g, F {c.fiber_g:.1f}g, "
            f"Na {c.sodium_mg:.0f}mg, Su {c.sugar_g:.1f}g"
        )
    return "\n".join(lines)


def build_user(
    ingredients: list[dict],
    candidates_by_name: dict[str, list[CiqualEntry]],
    schema_json: str,
    technique: str,
    recipe_title: str = "",
) -> str:
    """Build the Stage 4 user prompt.

    ingredients: [{name, canonical_name, quantity_g, quantity_display}, ...]
    candidates_by_name: {canonical_name: list[CiqualEntry]}
    """
    blocks: list[str] = []
    for i, ing in enumerate(ingredients, 1):
        cands = candidates_by_name.get(ing["canonical_name"], [])
        blocks.append(
            f"{i}. {ing['name']} (canonique : {ing['canonical_name']}) — "
            f"{ing['quantity_g']:.1f} g pour 2 portions\n"
            f"   Candidats CIQUAL (valeurs pour 100 g) :\n"
            f"{_format_candidates(cands)}"
        )

    header = f"RECETTE : {recipe_title}\n\n" if recipe_title else ""

    return (
        f"{header}"
        f"Mode de cuisson : {technique}\n\n"
        f"INGRÉDIENTS ET CANDIDATS CIQUAL :\n\n"
        + "\n\n".join(blocks)
        + "\n\nSCHÉMA DE RÉPONSE (JSON strict) :\n"
        + schema_json
        + "\n\nRéponds uniquement avec le JSON. Aucun texte avant ou après."
    )
