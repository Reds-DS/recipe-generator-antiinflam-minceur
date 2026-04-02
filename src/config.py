from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
GENERATED_DIR = DATA_DIR / "generated_recipes"

CIQUAL_CSV = DATA_DIR / "ciqual_2025.csv"
CIQUAL_DB = DATA_DIR / "ciqual.db"
NUTRITION_CACHE_DB = DATA_DIR / "nutrition_cache.db"
DEDUP_DB = DATA_DIR / "dedup.db"
AIR_FRYER_BASELINES = DATA_DIR / "air_fryer_baselines.json"
GI_TABLE = DATA_DIR / "glycemic_index_table.json"

CIQUAL_DOWNLOAD_URL = (
    "https://www.data.gouv.fr/fr/datasets/r/"
    "b8c33754-2054-4851-8764-7a9a4b5b0d92"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    anthropic_api_key: str
    llm_model: str = "claude-opus-4-6"


settings = Settings()  # type: ignore[call-arg]
