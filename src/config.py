from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
GENERATED_DIR = DATA_DIR / "generated_recipes"

CIQUAL_XML_DIR = DATA_DIR / "ciqual"
CIQUAL_DB = DATA_DIR / "ciqual.db"
NUTRITION_CACHE_DB = DATA_DIR / "nutrition_cache.db"
DEDUP_DB = DATA_DIR / "dedup.db"
AIR_FRYER_BASELINES = DATA_DIR / "air_fryer_baselines.json"
GI_TABLE = DATA_DIR / "glycemic_index_table.json"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    llm_provider: str = "google"  # "google" or "anthropic"
    google_api_key: str = ""
    anthropic_api_key: str = ""
    llm_model: str = "gemini-3.1-pro-preview"


settings = Settings()  # type: ignore[call-arg]
