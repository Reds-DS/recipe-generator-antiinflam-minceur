import json
from dataclasses import dataclass, field

from src.config import AIR_FRYER_BASELINES


@dataclass
class AirFryerBaseline:
    key: str
    temp_c_min: int
    temp_c_max: int
    time_min_per_100g: float
    time_max_per_100g: float
    preheat: bool
    shake: bool
    shake_interval_min: int | None
    notes: str | None
    reference_weight_g: int
    thickness_modifiers: dict[str, int]
    basket_load_modifiers: dict[str, int]


def load_baselines() -> dict[str, AirFryerBaseline]:
    with open(AIR_FRYER_BASELINES, encoding="utf-8") as f:
        raw = json.load(f)
    result: dict[str, AirFryerBaseline] = {}
    for key, entry in raw.items():
        if key.startswith("_"):
            continue
        result[key] = AirFryerBaseline(
            key=key,
            temp_c_min=entry["temp_c_min"],
            temp_c_max=entry["temp_c_max"],
            time_min_per_100g=entry["time_min_per_100g"],
            time_max_per_100g=entry["time_max_per_100g"],
            preheat=entry["preheat"],
            shake=entry.get("shake", False),
            shake_interval_min=entry.get("shake_interval_min"),
            notes=entry.get("notes"),
            reference_weight_g=entry.get("reference_weight_g", 200),
            thickness_modifiers=entry.get("thickness_modifiers", {}),
            basket_load_modifiers=entry.get("basket_load_modifiers", {}),
        )
    return result


# Module-level singleton
_BASELINES: dict[str, AirFryerBaseline] | None = None


def get_baselines() -> dict[str, AirFryerBaseline]:
    global _BASELINES
    if _BASELINES is None:
        _BASELINES = load_baselines()
    return _BASELINES


# ---------------------------------------------------------------------------
# Ingredient classification — shared by validator and quantity_checker
# ---------------------------------------------------------------------------

PROTEIN_KEYWORDS: frozenset[str] = frozenset({
    "poulet", "poisson", "boeuf", "porc", "agneau", "dinde", "canard",
    "crevette", "tofu", "oeuf", "thon", "saumon", "cabillaud", "sardine",
    "lieu", "halloumi", "lapin", "veau", "dinde",
})
TENDER_VEG_KEYWORDS: frozenset[str] = frozenset({
    "courgette", "poivron", "aubergine", "epinard", "épinard", "brocoli",
    "chou_fleur", "haricot", "asperge", "poireau", "fenouil", "champignon",
    "pak", "salade", "roquette", "tomate", "concombre",
})
DENSE_VEG_KEYWORDS: frozenset[str] = frozenset({
    "carotte", "panais", "betterave", "navet", "patate", "pomme_de_terre",
    "celeri_rave", "céleri_rave", "topinambour", "rutabaga", "igname",
    "pois_chiche", "lentille",
})

_NON_INGREDIENT_PREFIXES: frozenset[str] = frozenset({
    "sauce", "huile", "vinaigre", "jus", "bouillon", "creme", "crème",
    "lait", "farine", "epice", "épice", "herbe", "sel", "moutarde",
    "ail", "oignon", "sucre", "miel", "sirop", "poudre", "extrait",
    "persil", "coriandre", "cumin", "paprika", "curry", "gingembre",
    "citron", "zeste", "eau",
})


def classify_ingredient(canonical_name: str) -> str | None:
    """
    Returns 'generique_proteine', 'generique_legume_tendre',
    'generique_legume_dense', or None if unclassifiable.
    """
    name = canonical_name.lower()
    if any(kw in name for kw in PROTEIN_KEYWORDS):
        return "generique_proteine"
    if any(kw in name for kw in TENDER_VEG_KEYWORDS):
        return "generique_legume_tendre"
    if any(kw in name for kw in DENSE_VEG_KEYWORDS):
        return "generique_legume_dense"
    return None


def find_baseline(
    ingredient_key: str,
    canonical_name: str = "",
) -> tuple[AirFryerBaseline | None, str]:
    """
    Three-tier lookup. Returns (baseline_or_None, tier) where tier is one of:
    'exact' | 'token' | 'category' | 'none'.

    Tier 'exact'    — direct key match (most precise)
    Tier 'token'    — token-based match against specific entries (good)
    Tier 'category' — generic category fallback (less precise, wider ranges)
    Tier 'none'     — ingredient skipped (condiment / unknown)
    """
    baselines = get_baselines()

    # Tier 1a — Exact match
    if ingredient_key in baselines:
        return baselines[ingredient_key], "exact"

    tokens = ingredient_key.split("_")

    # Tier 1b — Token-based match against specific entries only
    if tokens[0] not in _NON_INGREDIENT_PREFIXES:
        ing_token_set = set(tokens)
        best_key: str | None = None
        best_score = 0
        for key in baselines:
            if key.startswith("generique_"):
                continue                        # skip generic entries in this pass
            key_tokens = key.split("_")
            if key_tokens[0] not in ing_token_set:
                continue                        # type token must match
            overlap = len(ing_token_set & set(key_tokens))
            if overlap > best_score:
                best_score = overlap
                best_key = key
        if best_key:
            return baselines[best_key], "token"

    # Tier 2 — Category fallback (generic baseline)
    if tokens[0] not in _NON_INGREDIENT_PREFIXES:
        category_key = classify_ingredient(canonical_name or ingredient_key)
        if category_key and category_key in baselines:
            return baselines[category_key], "category"

    # Tier 3 — No usable match
    return None, "none"
