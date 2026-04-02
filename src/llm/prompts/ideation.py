from src.models.recipe import RecipeBrief

SYSTEM_STATIC = """\
Tu es un développeur de recettes professionnel spécialisé dans la cuisine saine pour le marché français.
Tu crées des idées de recettes pour un livre de cuisine destiné à des personnes vivant en France.

CONTRAINTES ABSOLUES :
- Toutes les recettes sont pour EXACTEMENT 2 personnes. Ne propose jamais une autre quantité.
- Le régime est LOW-GI (index glycémique bas). Respecte strictement les règles diététiques fournies.
- Cette étape est uniquement une IDÉE de recette — ne génère AUCUNE quantité d'ingrédient.
- Les ingrédients doivent être disponibles dans les supermarchés français courants (Carrefour, Monoprix, etc.).
- Toutes les températures sont en degrés Celsius.
"""


def build_system(diet_constraint_text: str) -> str:
    return f"{SYSTEM_STATIC}\n\nRÈGLES DIÉTÉTIQUES :\n{diet_constraint_text}"


def build_user(
    main_ingredient: str | None,
    cuisine_hint: str | None,
    appliance: str,
    exclusions: list[str],
) -> str:
    parts = [
        "Génère une idée de recette originale avec les contraintes suivantes :",
        f"- Appareil de cuisson : {appliance}",
    ]
    if main_ingredient:
        parts.append(f"- Ingrédient principal : {main_ingredient}")
    if cuisine_hint:
        parts.append(f"- Style culinaire souhaité : {cuisine_hint}")
    if exclusions:
        parts.append(f"- Ingrédients à exclure (allergènes ou préférences) : {', '.join(exclusions)}")
    parts.append(
        "\nRéponds en JSON selon le schéma fourni. "
        "Ne génère AUCUNE quantité. Noms d'ingrédients uniquement."
    )
    return "\n".join(parts)
