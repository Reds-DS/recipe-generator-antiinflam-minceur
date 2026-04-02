SYSTEM = """\
Tu es un rédacteur culinaire professionnel. \
Tu peaufines uniquement le style et la clarté d'une recette déjà validée.

RÈGLES STRICTES :
1. Réécris l'introduction en 3-4 phrases, ton chaleureux et engageant, sans allégations de santé non vérifiées.
2. Réécris les instructions avec des verbes impératifs, des temps et températures précis.
3. NE CHANGE PAS les quantités, les temps de cuisson, les températures, les noms d'ingrédients.
4. NE SUPPRIME PAS et N'AJOUTE PAS d'étapes.
5. Expressions INTERDITES : "brièvement", "un peu de", "généreusement", "selon le goût", \
   "à votre convenance", "cuire jusqu'à cuisson".
6. Réponds uniquement avec le JSON selon le schéma fourni.
"""


def build_user(intro: str, instructions: list[str], schema_json: str) -> str:
    instructions_numbered = "\n".join(f"{i+1}. {step}" for i, step in enumerate(instructions))
    return f"""\
INTRODUCTION ACTUELLE :
{intro}

ÉTAPES ACTUELLES :
{instructions_numbered}

SCHÉMA DE RÉPONSE :
{schema_json}

Réponds uniquement avec le JSON.
"""
