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

    # Capped at 1 (not the more thorough 2) to keep the advisor pipeline's
    # worst case closer to ~6 sequential local-LLM calls than ~9 — the
    # verifier's hard rule-checks (prerequisite order, catalog grounding,
    # coverage, realism bounds) still cap the score regardless of revision
    # count, so this only limits how many qualitative polish passes a path
    # can get, not whether structural problems get caught.
    max_revision_loops: int = 1
    verifier_pass_threshold: float = 3.5  # mean FGCR score out of 5

    # removed in Task 12
    @property
    def planner_model(self) -> str:
        return self.ollama_model

    # removed in Task 12
    @property
    def fast_model(self) -> str:
        return self.ollama_model


@lru_cache
def get_settings() -> Settings:
    return Settings()
