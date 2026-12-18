"""Application configuration, loaded from environment / .env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "app" / "data"
CHROMA_DIR = BACKEND_DIR / ".chroma"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    job_provider: str = "snapshot"  # "snapshot" | "sample" | "adzuna"

    # Local Ollama native API (POST {ollama_url}/api/chat). Single model for all agents.
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    ollama_num_ctx: int = 8192
    ollama_timeout_s: float = 120

    port: int = 8701
    frontend_port: int = 5173
    jwt_secret: str = ""
    snapshot_dir: Path = BACKEND_DIR / "app" / "data" / "postings"

    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"
    jobspy_country: str = "India"  # JobSpy/Indeed expects a full country
                                    # name, not an ISO code like
                                    # adzuna_country — kept as its own
                                    # setting so the two providers' config
                                    # isn't coupled together.
    youtube_api_key: str = ""

    # Course catalog (app/core/catalog.py, app/core/catalog_refresh.py)
    catalog_pin: str = ""              # "YYYY-MM-DD": use that snapshot instead of the newest
    catalog_auto_refresh: bool = True  # refresh in the background at start-up when > 7 days old
    catalog_youtube_budget: int = 60   # search.list calls per refresh (API allows 100/day)
    # set by scripts/calibrate_catalog_threshold.py (eval/results/catalog_calibration.json)
    catalog_threshold: float = 0.41  # seed recall 0.80, false-link rate 4.95% (2026-12-09)
    catalog_margin: float = 0.02

    # Capped at 1 (not the more thorough 2) to keep the advisor pipeline's
    # worst case closer to ~6 sequential local-LLM calls than ~9. The
    # verifier's rule checks (prerequisite order, catalog grounding, coverage,
    # realism bounds) decide `passed` and are repaired in code on every run;
    # steps that cannot be repaired are set aside with a reason. The LLM
    # critique is advice only, so this limits how many qualitative polish
    # passes a path can get, not whether structural problems get caught.
    max_revision_loops: int = 1
    verifier_pass_threshold: float = 3.5  # mean FGCR score out of 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
