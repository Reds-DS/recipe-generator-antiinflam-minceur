"""
Pydantic schemas used as structured output targets for LLM responses.
These are separate from the domain models to allow strict LLM-facing validation.
"""
from typing import Literal

from pydantic import BaseModel, Field


class BriefIngredient(BaseModel):
    name: str = Field(description="Nom de l'ingrédient en français, sans quantité")


class RecipeBriefOutput(BaseModel):
    title_candidate: str = Field(description="Titre court (max 8-10 mots), descriptif et appétissant. Le lecteur doit comprendre le contenu de la recette. Ne jamais mentionner 'air fryer'.")
    main_ingredient: str
    cuisine_style: str = Field(description="Ex: méditerranéen, asiatique, français classique")
    technique: str = Field(description="Principale technique de cuisson")
    flavour_profile: str = Field(description="Ex: épicé, doux, umami, citronné")
    ingredients_sketch: list[str] = Field(
        description="Liste de noms d'ingrédients uniquement, sans quantités",
        min_length=4,
        max_length=12,
    )
    unique_angle: str = Field(description="Ce qui rend cette recette originale")
    forbidden_items: list[str] = Field(
        description="Ingrédients à exclure (allergènes + règles diététiques)"
    )


class DraftIngredient(BaseModel):
    name: str = Field(description="Nom en français tel qu'il apparaît dans la recette")
    canonical_name: str = Field(description="Nom normalisé pour la recherche CIQUAL")
    quantity_g: float = Field(gt=0, description="Quantité en grammes (toujours en grammes)")
    quantity_display: str = Field(description="Quantité lisible. Liquides en cuillères: '1 c. à soupe d'huile d'olive (2 ml)'. Solides en cuillères: '1 c. à café de cumin (1 g)'. Grandes quantités: '300 g'.")
    preparation: str | None = Field(None, description="Ex: émincé, haché finement, coupé en dés")
    cut_type: Literal["cubes_petits", "lamelles", "standard", "epais", "entier"] | None = Field(
        None,
        description=(
            "Type de découpe pour la friteuse à air : cubes_petits (<2cm), lamelles (tranches fines/lanières), "
            "standard (2-3cm ou filet normal), epais (>3cm ou pièce entière épaisse), entier (non découpé). "
            "Laisser null pour les ingrédients non cuits à la friteuse (huiles, épices, sauces)."
        ),
    )


class DraftAirFryer(BaseModel):
    temperature_c: int = Field(ge=130, le=220, description="Température en degrés Celsius")
    cooking_time_min: int = Field(gt=0, description="Durée totale en minutes")
    preheat_required: bool
    shake_interval_min: int | None = Field(None, description="Fréquence de secouage en minutes")
    basket_load: Literal["single_layer", "crowded"] | None = Field(
        None,
        description=(
            "Charge du panier : single_layer si les ingrédients tiennent en une couche sans se toucher, "
            "crowded s'ils sont serrés ou superposés."
        ),
    )
    notes: str | None = Field(None, description="Conseils spécifiques à la friteuse à air")


class RecipeDraftOutput(BaseModel):
    """Strict schema for Stage 2 LLM output. Nutrition fields are absent by design."""
    title: str = Field(description="Titre court (max 8-10 mots), descriptif et appétissant. Doit refléter les ingrédients principaux (protéine + accompagnement). Ne jamais mentionner 'air fryer'.")
    intro: str = Field(
        description="1-2 phrases max. Doit mentionner TOUS les ingrédients principaux de la recette et expliquer en quoi elle est adaptée à un régime minceur & IG bas."
    )
    servings: Literal[2] = 2
    prep_time_min: int = Field(gt=0)
    cook_time_min: int = Field(gt=0)
    ingredients: list[DraftIngredient] = Field(min_length=4, max_length=15)
    instructions: list[str] = Field(
        min_length=3,
        max_length=6,
        description="6 étapes maximum. Chaque étape commence par un verbe d'action (Coupez, Mélangez, Vaporisez...). Températures toujours en °C ET °F (ex: 180 °C / 356 °F). Langage simple. Mentionner espacement panier et mi-cuisson si pertinent. Ne PAS répéter les quantités.",
    )
    air_fryer: DraftAirFryer | None = None


class FormattedRecipeOutput(BaseModel):
    """Stage 6 output — only prose fields are rewritten."""
    intro: str = Field(description="1-2 phrases max, droit au but sur le côté minceur & IG bas")
    instructions: list[str] = Field(description="Étapes courtes (1-2 phrases), verbes impératifs, temps précis")
