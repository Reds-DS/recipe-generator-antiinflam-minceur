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
- L'introduction doit faire 1 à 2 phrases maximum, concises et variées. \
  Le style d'introduction changera d'une recette à l'autre (texture, moment, simplicité, etc.).
- Cette étape est uniquement une IDÉE de recette — ne génère AUCUNE quantité d'ingrédient.
- Les ingrédients doivent être disponibles dans les supermarchés français courants (Carrefour, Monoprix, etc.).
- Toutes les températures sont en degrés Celsius.
"""


def build_system(diet_constraint_text: str, diversity_context: str = "") -> str:
    prompt = f"{SYSTEM_STATIC}\n\nRÈGLES DIÉTÉTIQUES :\n{diet_constraint_text}"
    if diversity_context:
        prompt += f"\n{diversity_context}"
    return prompt


MEAL_FORMAT_GUIDANCE: dict[str, str] = {
    "petit-dejeuner": (
        "FORMATS DE PETIT-DÉJEUNER — VARIÉTÉ OBLIGATOIRE :\n"
        "Ne propose PAS un gâteau, bowl cake ou cake si ce format est déjà surreprésenté.\n"
        "Formats réalisables au air fryer pour le petit-déjeuner :\n"
        "• Oeufs (cocotte, frittata, tortilla, omelette soufflée)\n"
        "• Tartines & toasts gratinés (pain complet garni, croque léger)\n"
        "• Galettes & crêpes (sarrasin, avoine, légumes râpés)\n"
        "• Muffins salés ou sucrés (légumes, fromage blanc, fruits)\n"
        "• Bricks & feuilletés légers (filo, brick garni)\n"
        "• Granola maison croustillant\n"
        "• Porridge cuit au four (baked oats)\n"
        "• Légumes rôtis + protéines (champignons, tomates, dinde)\n"
        "Choisis un format DIFFÉRENT des recettes déjà existantes."
    ),
    "collation": (
        "FORMATS DE COLLATION — VARIÉTÉ OBLIGATOIRE :\n"
        "Ne propose PAS de pois chiches si cet ingrédient est déjà surreprésenté.\n"
        "Formats réalisables au air fryer pour une collation minceur & IG bas :\n"
        "• Légumes croustillants (courgettes, carottes, chou-fleur)\n"
        "• Champignons farcis\n"
        "• Bricks & samoussas légers (filo, brick garni légumes/fromage)\n"
        "• Bâtonnets de légumes panés (son d'avoine, graines)\n"
        "• Chips de légumes (betterave, patate douce, kale)\n"
        "• Boulettes (dinde, poulet, légumineuses autres que pois chiches)\n"
        "• Mini-quiches ou flans sans pâte\n"
        "• Toasts & tartines croustillantes garnies\n"
        "• Edamames ou fèves rôties\n"
        "Choisis un format DIFFÉRENT des recettes déjà existantes."
    ),
    "dessert": (
        "FORMATS DE DESSERT — VARIÉTÉ OBLIGATOIRE :\n"
        "Ne propose PAS un moelleux au chocolat ou un brownie si ce format est déjà surreprésenté.\n"
        "Formats réalisables au air fryer pour un dessert minceur & IG bas :\n"
        "• Moelleux & fondants (chocolat noir ≥70%, amande, coco, son d'avoine)\n"
        "• Mug cakes et bowl cakes sucrés\n"
        "• Cookies & biscuits (flocons d'avoine, noix, chocolat noir)\n"
        "• Crumbles & gratins de fruits (pommes, poires, fruits rouges)\n"
        "• Fruits rôtis ou caramélisés (pêches, abricots, pommes)\n"
        "• Clafoutis, flans et far légers (sans pâte, sans sucre blanc)\n"
        "• Tartelettes à pâte de flocons d'avoine ou amande\n"
        "• Feuilletés légers aux fruits (filo, brick)\n"
        "• Granola dessert et barres croustillantes\n"
        "Contrainte IG bas : SUCRE BLANC INTERDIT. Utilise édulcorants à IG bas "
        "(stévia pure, fruit du moine) OU fruits entiers / purée de fruits, "
        "voire un peu de sirop d'agave / sirop de yacon avec parcimonie.\n"
        "INTERDIT pour les desserts : érythritol sous toutes ses formes "
        "(pur ou en mélange, ex. érythritol + stévia).\n"
        "Choisis un format DIFFÉRENT des recettes déjà existantes."
    ),
}


def build_user(
    main_ingredient: str | None,
    cuisine_hint: str | None,
    appliance: str,
    exclusions: list[str],
    meal_type: str = "diner",
) -> str:
    parts = [
        "Génère une idée de recette originale avec les contraintes suivantes :",
        f"- Appareil de cuisson : {appliance}",
        f"- Type de repas : {meal_type}",
    ]
    if main_ingredient:
        parts.append(f"- Ingrédient principal : {main_ingredient}")
    if cuisine_hint:
        parts.append(f"- Style culinaire souhaité : {cuisine_hint}")
    if exclusions:
        parts.append(f"- Ingrédients à exclure (allergènes ou préférences) : {', '.join(exclusions)}")
    if meal_type in MEAL_FORMAT_GUIDANCE:
        parts.append(f"\n{MEAL_FORMAT_GUIDANCE[meal_type]}")
    parts.append(
        "\nRéponds en JSON selon le schéma fourni. "
        "Ne génère AUCUNE quantité. Noms d'ingrédients uniquement."
    )
    return "\n".join(parts)
