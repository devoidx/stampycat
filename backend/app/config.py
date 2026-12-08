from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://stampycat:stampycat@db:5432/stampycat"
    media_root: Path = Path("/data/media")

    # Vision provider: "anthropic", "ollama" or "stub" (stub = no-op, for tests/offline)
    vision_provider: str = "stub"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    ollama_url: str = "http://ollama:11434"
    ollama_model: str = "qwen3-vl:8b-instruct"
    ollama_num_ctx: int = 4096
    vision_timeout_s: float = 180.0
    # Longest edge of the image sent to the model. Bigger = more image tokens; 1024 suits 4-8B local models.
    vision_max_edge: int = 1024

    # Catalogue providers, comma-separated, tried in order. "local" is always available.
    catalogue_providers: str = "local"
    # Optional Colnect catalogue (CAPI). Both must be set to enable it; see services/colnect.py
    colnect_app_id: str = ""
    colnect_api_key: str = ""
    colnect_language: str = "en"
    colnect_item_cache_days: int = 0        # stored stamp records; 0 = keep until purged
    # Stored list results (country/year/series). Colnect asks for its internal IDs not to be kept
    # beyond 24 hours, so the default respects that. 0 = keep until purged (your call, your key).
    colnect_list_cache_hours: float = 20.0
    colnect_daily_limit: int = 0            # stop before this many requests per UTC day; 0 = no guard

    # Perceptual-hash Hamming distance at or below which two images are flagged as likely duplicates
    duplicate_threshold: int = 6
    # Match new photos against confirmed stamps by printed design (CPU, OpenCV); see design_match.py
    design_matching: bool = True
    # Read the face value a second time from a rotated copy; if the readings differ, warn that
    # the AI can't read it. Adds one short model call per identification.
    value_check: bool = True
    design_match_min_details: int = 0      # 0 = built-in default (40)
    design_match_same_colour: float = 0.0  # 0 = built-in default (0.6)

    # Rotate the stored image automatically when the model says the stamp isn't upright. Off by
    # default: models sometimes get it wrong, so normally it's offered as a suggestion you accept.
    auto_rotate: bool = False

    # Countries you collect; used to bias the vision prompt
    focus_countries: str = "Great Britain,Canada,United States,Australia,New Zealand"
    value_currency: str = "GBP"


@lru_cache
def get_settings() -> Settings:
    return Settings()
