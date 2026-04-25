"""Prompt builder for the course-list alias resolver.

Given clusters of look-alike ingredient display names, asks the LLM which
ones refer to the same grocery item and proposes a single canonical name
per group.
"""
from __future__ import annotations


SYSTEM = """Tu es expert en courses alimentaires françaises. Tu reçois des
groupes de noms d'ingrédients qui se ressemblent (formes plurielles,
synonymes, variantes d'orthographe ou de marque).

Pour chaque groupe :
  1. Identifie quels noms désignent EXACTEMENT le même produit qu'on achète
     au supermarché.
  2. Garde séparés les produits réellement différents :
       - 'Citron jaune' ≠ 'Citron vert'
       - 'Lait de vache' ≠ 'Lait d'amande'
       - 'Tomate' ≠ 'Tomate cerise'
       - 'Poulet' ≠ 'Dinde'
  3. Pour chaque sous-groupe, propose un nom canonique court et lisible
     (4 mots maximum). Préfère le nom le plus naturel pour une liste de
     courses (ex: 'Yaourt nature soja' plutôt que 'Yaourt de soja nature').

Si un groupe d'entrée contient plusieurs produits différents, éclate-le en
plusieurs sous-groupes dans la sortie.

Réponds uniquement en JSON, conforme au schéma fourni."""


def build_user(
    clusters: list[list[str]],
    cookbook_objective: str,
    schema_json: str,
) -> str:
    """Render the user prompt with all clusters in one batched call."""
    parts: list[str] = []
    parts.append(f"Contexte du livre : {cookbook_objective}")
    parts.append("")
    parts.append(f"Groupes à analyser ({len(clusters)} au total) :")
    parts.append("")

    for i, cluster in enumerate(clusters, start=1):
        parts.append(f"Groupe {i} :")
        for name in cluster:
            parts.append(f'  - "{name}"')
        parts.append("")

    parts.append("Schéma JSON attendu :")
    parts.append(schema_json)
    return "\n".join(parts)
