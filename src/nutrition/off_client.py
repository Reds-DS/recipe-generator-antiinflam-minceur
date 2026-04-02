"""
Open Food Facts API client — secondary nutrition source for packaged/branded products
not found in CIQUAL.
API: https://world.openfoodfacts.org (no auth required)
"""
from dataclasses import dataclass

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from src.nutrition import nutrition_cache

OFF_SEARCH_URL = "https://world.openfoodfacts.org/cgi/search.pl"
OFF_TIMEOUT = 10.0


@dataclass
class OFFNutrients:
    calories_kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float
    sodium_mg: float
    sugar_g: float
    product_name: str


@retry(stop=stop_after_attempt(2), wait=wait_exponential(min=1, max=4))
def _search_off(query: str) -> dict | None:
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": 5,
        "lc": "fr",
        "cc": "fr",
        "fields": "product_name,nutriments",
    }
    resp = httpx.get(OFF_SEARCH_URL, params=params, timeout=OFF_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    products = data.get("products", [])
    if not products:
        return None
    # Prefer products with complete nutriment data
    for product in products:
        n = product.get("nutriments", {})
        if n.get("energy-kcal_100g") is not None:
            return {"product": product, "nutriments": n}
    return None


def lookup(canonical_name: str) -> OFFNutrients | None:
    # Check cache first
    cached = nutrition_cache.get(canonical_name)
    if cached:
        return OFFNutrients(**cached)

    try:
        result = _search_off(canonical_name)
    except Exception:
        return None

    if result is None:
        return None

    n = result["nutriments"]
    product_name = result["product"].get("product_name", canonical_name)

    nutrients = OFFNutrients(
        calories_kcal=float(n.get("energy-kcal_100g") or n.get("energy_100g", 0) / 4.184),
        protein_g=float(n.get("proteins_100g", 0)),
        carbs_g=float(n.get("carbohydrates_100g", 0)),
        fat_g=float(n.get("fat_100g", 0)),
        fiber_g=float(n.get("fiber_100g", 0)),
        sodium_mg=float(n.get("sodium_100g", 0)) * 1000,
        sugar_g=float(n.get("sugars_100g", 0)),
        product_name=product_name,
    )

    # Cache result
    nutrition_cache.put(canonical_name, {
        "calories_kcal": nutrients.calories_kcal,
        "protein_g": nutrients.protein_g,
        "carbs_g": nutrients.carbs_g,
        "fat_g": nutrients.fat_g,
        "fiber_g": nutrients.fiber_g,
        "sodium_mg": nutrients.sodium_mg,
        "sugar_g": nutrients.sugar_g,
        "product_name": nutrients.product_name,
    })
    return nutrients
