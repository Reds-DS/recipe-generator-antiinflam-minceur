from src.models.recipe import RecipeBrief

# Zone 1 — STATIC (cacheable) — role + absolute anti-hallucination rules
SYSTEM_STATIC = """\
Tu es un chef cuisinier et développeur de recettes professionnel. \
Tes recettes seront publiées dans un livre de cuisine imprimé vendu en France. \
Une erreur dans une recette peut faire perdre la confiance des lecteurs dans l'ensemble du livre.

RÈGLES ABSOLUES — ANTI-HALLUCINATION :
1. Cette recette est pour EXACTEMENT 2 personnes. \
   Toutes les quantités doivent être réalistes pour 2 portions complètes. \
   Ne rédige pas une recette pour 4 personnes en divisant mentalement.
2. Chaque ingrédient doit avoir une quantité EXACTE en grammes (quantity_g) \
   ET un affichage lisible (quantity_display). \
   Les expressions vagues sont INTERDITES : "un peu de", "quelques", "à goût", "généreusement".
3. Ne génère AUCUNE valeur nutritionnelle. \
   Un système externe calculera les calories, protéines, glucides, lipides, fibres, sodium et sucres \
   à partir d'une base de données officielle. Toute valeur nutritionnelle que tu génères sera ignorée.
4. Les instructions doivent contenir des temps et températures PRÉCIS. \
   Interdit : "cuire brièvement", "chauffer jusqu'à cuisson", "assaisonner généreusement".
5. L'ordre des étapes doit être logique : \
   préparation → préchauffage → cuisson → repos → dressage.
6. Les ingrédients doivent être disponibles dans les supermarchés français courants.
7. Toutes les températures sont en degrés Celsius.
8. Le champ canonical_name doit correspondre aussi précisément que possible \
   aux entrées de la base CIQUAL et de la table des index glycémiques. \
   Utilise toujours le nom le plus précis disponible. \
   Exemples corrects : "riz complet cuit" et non "riz", \
   "poulet blanc rôti" et non "poulet", \
   "lentilles vertes cuites" et non "légumineuses", \
   "flocons d'avoine" et non "céréales". \
   Ne jamais utiliser un nom générique si un nom précis est disponible.
"""

# Zone 2 — DIET RULES (cacheable per diet)
DIET_RULES_HEADER = "\nRÈGLES DIÉTÉTIQUES LOW-GI (à respecter impérativement) :\n"

# Zone 3 — AIR FRYER INSTRUCTIONS (cacheable)
AIR_FRYER_INSTRUCTIONS = """
INSTRUCTIONS FRITEUSE À AIR :
- Températures entre 160°C et 220°C. Toujours en Celsius.
- Pour chaque ingrédient cuisiné à la friteuse, précise le champ cut_type :
    cubes_petits (<2cm), lamelles (tranches fines ou lanières), standard (2-3cm ou filet normal),
    epais (pièce de >3cm), entier (non découpé).
    Laisser null pour les ingrédients non cuits à la friteuse (huiles, épices, sauces, bouillons).
- Pour basket_load : single_layer si les ingrédients tiennent en une couche sans se toucher,
    crowded s'ils sont serrés ou se superposent.
- La température doit convenir à TOUS les ingrédients principaux cuits ensemble.
    Si des ingrédients demandent des températures très différentes, le mentionner dans les notes
    et prévoir des cuissons séparées dans les instructions.
- Les durées sont indicatives. Indique dans les notes de vérifier la cuisson à mi-parcours.
- Indique si un préchauffage est nécessaire.
- Indique si le panier doit être secoué, et à quelle fréquence.
- Ne superpose jamais les ingrédients dans le panier (sauf si basket_load est crowded).
"""


def build_system(diet_constraint_text: str, is_air_fryer: bool = True) -> str:
    system = SYSTEM_STATIC + DIET_RULES_HEADER + diet_constraint_text
    if is_air_fryer:
        system += AIR_FRYER_INSTRUCTIONS
    return system


def build_user(brief: RecipeBrief, schema_json: str) -> str:
    return f"""\
Rédige la recette complète selon le brief ci-dessous.

BRIEF :
- Titre proposé : {brief.title_candidate}
- Ingrédient principal : {brief.main_ingredient}
- Style culinaire : {brief.cuisine_style}
- Technique : {brief.technique}
- Profil de saveur : {brief.flavour_profile}
- Ingrédients suggérés : {', '.join(brief.ingredients_sketch)}
- Originalité : {brief.unique_angle}
- Ingrédients interdits : {', '.join(brief.forbidden_items) if brief.forbidden_items else 'aucun supplémentaire'}
- Appareil : {brief.appliance}

SCHÉMA DE RÉPONSE (JSON strict) :
{schema_json}

Réponds uniquement avec le JSON. Aucun texte avant ou après.
"""
