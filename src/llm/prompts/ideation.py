from src.models.recipe import RecipeBrief

SYSTEM_STATIC = """\
Tu es un développeur de recettes professionnel spécialisé dans la cuisine saine pour le marché français.
Tu crées des idées de recettes pour un livre de cuisine « minceur & IG bas » destiné à des personnes vivant en France.

CONTRAINTES ABSOLUES :
- Toutes les recettes sont pour EXACTEMENT 2 personnes. Ne propose jamais une autre quantité.
- Chaque recette doit être adaptée à un régime minceur ET à index glycémique bas. \
  Privilégie les ingrédients maigres, riches en fibres et à IG bas.
- Les recettes doivent être simples et rapides à préparer (peu d'étapes, techniques accessibles).
- Le titre doit être court (max 8–10 mots), descriptif et appétissant. \
  Le lecteur doit comprendre le contenu de la recette rien qu'en lisant le titre. \
  Ne JAMAIS mentionner « air fryer » ou « friteuse à air » dans le titre \
  (le livre est entièrement dédié aux recettes air fryer, c'est donc redondant).
- L'introduction doit faire 1 à 2 phrases maximum. Elle va droit au but : \
  le lecteur doit comprendre d'un coup d'œil de quoi il s'agit et en quoi \
  cette recette s'inscrit dans un régime minceur & IG bas (légèreté, satiété, équilibre, etc.).
- Cette étape est uniquement une IDÉE de recette — ne génère AUCUNE quantité d'ingrédient.
- Les ingrédients doivent être disponibles dans les supermarchés français courants (Carrefour, Monoprix, etc.).
- Toutes les températures sont en degrés Celsius.
"""


def build_system(diet_constraint_text: str, diversity_context: str = "") -> str:
    prompt = f"{SYSTEM_STATIC}\n\nRÈGLES DIÉTÉTIQUES :\n{diet_constraint_text}"
    if diversity_context:
        prompt += f"\n{diversity_context}"
    return prompt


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
