"""Shared constants: meal-type keys + their on-disk folder names.

Extracted from cli.py so code under src/planning/ can reuse them without
importing the Typer app.
"""

VALID_MEAL_TYPES: set[str] = {"petit-dejeuner", "dejeuner", "collation", "diner", "dessert"}

MEAL_TYPE_FOLDERS: dict[str, str] = {
    "petit-dejeuner": "Petit-déjeuner",
    "dejeuner": "Déjeuner",
    "collation": "Collation",
    "diner": "Dîner",
    "dessert": "Dessert",
}

MEAL_TYPE_LABELS_FR: dict[str, str] = {
    "petit-dejeuner": "Petit-déjeuner",
    "dejeuner": "Déjeuner",
    "collation": "Collation",
    "diner": "Dîner",
    "dessert": "Dessert",
}
