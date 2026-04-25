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
    carbs_per_100g: float = Field(ge=0, description="Glucides estimés pour 100 g de cet ingrédient (en grammes). Nécessaire pour le calcul de la charge glycémique.")
    cut_type: Literal["cubes_petits", "lamelles", "standard", "epais", "entier"] | None = Field(
        None,
        description=(
            "Type de découpe pour la friteuse à air : cubes_petits (<2cm), lamelles (tranches fines/lanières), "
            "standard (2-3cm ou filet normal), epais (>3cm ou pièce entière épaisse), entier (non découp��). "
            "Laisser null pour les ingrédients non cuits à la friteuse (huiles, épices, sauces)."
        ),
    )


class DraftAirFryer(BaseModel):
    temperature_c: int = Field(ge=130, le=220, description="Température en degrés Celsius")
    cooking_time_min: int = Field(gt=0, description="Durée minimale de cuisson en minutes (borne basse de la fourchette)")
    cooking_time_max_min: int = Field(gt=0, description="Durée maximale de cuisson en minutes (borne haute de la fourchette)")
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


class DraftNutritionPerServing(BaseModel):
    """Nutrition estimée par portion (pour 1 personne sur 2)."""
    calories_kcal: float = Field(ge=0, description="Calories par portion en kcal")
    protein_g: float = Field(ge=0, description="Protéines par portion en grammes")
    carbs_g: float = Field(ge=0, description="Glucides par portion en grammes")
    fat_g: float = Field(ge=0, description="Lipides par portion en grammes")
    fiber_g: float = Field(ge=0, description="Fibres par portion en grammes")
    sodium_mg: float = Field(ge=0, description="Sodium par portion en milligrammes")
    sugar_g: float = Field(ge=0, description="Sucres par portion en grammes")


class RecipeDraftOutput(BaseModel):
    """Strict schema for Stage 2 LLM output. Includes LLM-estimated nutrition."""
    title: str = Field(description="Titre court (max 8-10 mots), descriptif et appétissant. Doit refléter les ingrédients principaux (protéine + accompagnement). Ne jamais mentionner 'air fryer'.")
    intro: str = Field(
        description="1-2 phrases max. Mentionne les ingrédients principaux. Le style varie selon la consigne d'introduction fournie dans le brief."
    )
    servings: Literal[2] = 2
    prep_time_min: int = Field(gt=0)
    cook_time_min: int = Field(gt=0, description="Durée minimale de cuisson en minutes (borne basse)")
    cook_time_max_min: int = Field(gt=0, description="Durée maximale de cuisson en minutes (borne haute)")
    ingredients: list[DraftIngredient] = Field(min_length=4, max_length=15)
    instructions: list[str] = Field(
        min_length=3,
        max_length=6,
        description="6 étapes maximum. Chaque étape commence par un verbe d'action (Coupez, Mélangez, Vaporisez...). Températures toujours en °C ET °F (ex: 180 °C / 356 °F). Langage simple. Mentionner espacement panier et mi-cuisson si pertinent. Ne PAS répéter les quantités.",
    )
    variation: str = Field(
        description="10-11 mots max. Changement réel : substitution légume/protéine/épice. "
        "Ex: 'Remplacez la courgette par de l'aubergine.'"
    )
    conservation: str = Field(
        description="Si ne se conserve pas : 6-7 mots (ex: 'À déguster immédiatement, ne se conserve pas.'). "
        "Si se conserve : 'Se conserve X h dans un ... ; réchauffez ...'"
    )
    air_fryer: DraftAirFryer | None = None


# ── Nutrition (Stage 4) ───────────────────────────────────────

class NutritionIngredientPick(BaseModel):
    """LLM's chosen CIQUAL entry + arithmetic for one ingredient (for the whole 2-serving recipe)."""
    ingredient_name: str
    ciqual_alim_code: int | None = Field(
        None, description="Code CIQUAL choisi ; null si aucun candidat ne convient (valeurs alors estimées par le LLM)."
    )
    ciqual_name: str | None = None
    quantity_g: float = Field(gt=0)
    calories_kcal: float = Field(ge=0)
    protein_g: float = Field(ge=0)
    carbs_g: float = Field(ge=0)
    fat_g: float = Field(ge=0)
    fiber_g: float = Field(ge=0)
    sodium_mg: float = Field(ge=0)
    sugar_g: float = Field(ge=0)


class NutritionOutput(BaseModel):
    """Stage 4 — LLM computes per-serving totals from CIQUAL candidates."""
    per_ingredient: list[NutritionIngredientPick] = Field(
        description="Un élément par ingrédient de la recette, dans l'ordre fourni."
    )
    per_serving: DraftNutritionPerServing = Field(
        description="Valeurs par portion (total / 2). Arrondir à 1 décimale."
    )
    reasoning: str = Field(
        default="",
        description="1-2 phrases sur les choix difficiles ou ingrédients sans candidat adéquat.",
    )


class FormattedRecipeOutput(BaseModel):
    """Stage 6 output — only prose fields are rewritten."""
    intro: str = Field(description="1-2 phrases max, conserve le style et l'angle de l'introduction d'origine")
    instructions: list[str] = Field(description="Étapes courtes (1-2 phrases), verbes impératifs, temps précis")


# ── Critic (Stage 5b) ─────────────────────────────────────────

# ── Image Critic (Stage 7c) ──────────────────────────────────

class ImageCriticOutput(BaseModel):
    """Structured output from the image critic (Stage 7c)."""
    passed: bool = Field(description="True si l'image est acceptable")
    issues: list[str] = Field(
        default_factory=list,
        description="Liste des problèmes spécifiques trouvés (vide si passed=True)",
    )
    feedback_for_prompt: str = Field(
        default="",
        description="Feedback spécifique pour améliorer le prompt image lors du prochain essai",
    )
    summary: str = Field(description="Évaluation concise en français")


class CriticDimensionVerdict(BaseModel):
    """Verdict for a single quality dimension."""
    dimension: str = Field(description="Nom de la dimension évaluée")
    passed: bool = Field(description="True si acceptable, False si amélioration nécessaire")
    severity: Literal["minor", "major", "critical"] = Field(
        description="minor=cosmétique, major=à corriger, critical=à corriger impérativement"
    )
    feedback: str = Field(
        description="Retour spécifique et actionnable en français. "
        "Si passed=True, expliquer brièvement pourquoi. "
        "Si passed=False, décrire le problème et suggérer une correction concrète."
    )


class CriticOutput(BaseModel):
    """Structured output from the critic LLM (Stage 5b)."""
    overall_pass: bool = Field(
        description="True uniquement si TOUTES les dimensions sont passed=True ou severity=minor"
    )
    dimensions: list[CriticDimensionVerdict] = Field(
        min_length=9,
        max_length=9,
        description="Exactement 9 verdicts, un par dimension qualité",
    )
    summary: str = Field(
        description="1-2 phrases : évaluation globale de la recette en français"
    )


# ── Course-list alias resolver ────────────────────────────────

class AliasGroup(BaseModel):
    canonical: str = Field(
        description="Nom canonique court à afficher dans la liste de courses (ex: 'Yaourt nature soja')"
    )
    members: list[str] = Field(
        min_length=1,
        description="Noms exacts du groupe d'entrée qui correspondent à ce produit"
    )


class AliasResolverOutput(BaseModel):
    """Output of the LLM alias-merging pass for ambiguous ingredient clusters."""
    groups: list[AliasGroup] = Field(
        description=(
            "Un élément par sous-groupe identifié. "
            "Membres d'un même cluster d'entrée peuvent être éclatés en plusieurs "
            "AliasGroup si le LLM décide qu'ils sont des produits différents."
        )
    )
