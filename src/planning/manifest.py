"""Load / save the per-cookbook manifest (`cookbook.json`)."""
import json
from pathlib import Path

from src.models.meal_plan import CookbookManifest

MANIFEST_FILENAME = "cookbook.json"


def manifest_path(cookbook_dir: Path) -> Path:
    return cookbook_dir / MANIFEST_FILENAME


def load(cookbook_dir: Path) -> CookbookManifest:
    """Load and validate `cookbook.json` from a cookbook folder."""
    path = manifest_path(cookbook_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"Manifeste introuvable : {path}. "
            f"Exécute : init-manifest --book {cookbook_dir.name}"
        )
    return CookbookManifest.model_validate_json(path.read_text(encoding="utf-8"))


def save(manifest: CookbookManifest, cookbook_dir: Path) -> Path:
    """Write manifest as pretty JSON."""
    path = manifest_path(cookbook_dir)
    path.write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    return path


def default_for(
    cookbook_name: str,
    *,
    objective: str | None = None,
    daily_kcal: int | None = None,
    diet_tags: list[str] | None = None,
) -> CookbookManifest:
    """Sensible defaults for a new cookbook, overridable by caller."""
    tags = diet_tags or ["low-gi", "minceur"]
    guessed_objective = objective or _guess_objective(cookbook_name, tags)
    return CookbookManifest(
        name=cookbook_name,
        objective=guessed_objective,
        diet_tags=tags,
        appliance="air_fryer",
        servings_per_recipe=2,
        target_daily_kcal=daily_kcal or 1800,
        kcal_tolerance=200,
        max_repeat_window_days=7,
        meal_structure=["petit-dejeuner", "dejeuner", "collation", "diner"],
    )


def _guess_objective(cookbook_name: str, diet_tags: list[str]) -> str:
    """Produce a friendly default objective from the book name + tags."""
    name_lc = cookbook_name.lower()
    tags = {t.lower() for t in diet_tags}
    parts: list[str] = []
    if "minceur" in name_lc or "minceur" in tags:
        parts.append("perdre du poids")
    if "low-gi" in tags or "igbas" in name_lc:
        parts.append("maintenir un index glycémique bas")
    if "airfryer" in name_lc or "air_fryer" in name_lc or "air-fryer" in name_lc:
        parts.append("cuisiner à l'airfryer")
    if not parts:
        return f"Programme alimentaire basé sur {cookbook_name}"
    return "Plan 30 jours pour " + ", ".join(parts) + "."
