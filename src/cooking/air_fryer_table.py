import json
from dataclasses import dataclass
from pathlib import Path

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
        )
    return result


# Module-level singleton
_BASELINES: dict[str, AirFryerBaseline] | None = None


def get_baselines() -> dict[str, AirFryerBaseline]:
    global _BASELINES
    if _BASELINES is None:
        _BASELINES = load_baselines()
    return _BASELINES


def find_baseline(main_ingredient_key: str) -> AirFryerBaseline | None:
    baselines = get_baselines()
    # Exact match
    if main_ingredient_key in baselines:
        return baselines[main_ingredient_key]
    # Partial match — e.g. "poulet" matches "poulet_filet"
    for key, baseline in baselines.items():
        if main_ingredient_key in key or key in main_ingredient_key:
            return baseline
    return None
