from app.config import Settings


def test_defaults_are_ollama_only(monkeypatch):
    for k in ("OLLAMA_MODEL", "PORT", "JOB_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.ollama_model == "qwen2.5:7b-instruct"
    assert s.ollama_num_ctx == 8192 and s.port == 8701 and s.frontend_port == 5173
    assert s.job_provider == "snapshot"
    assert not hasattr(s, "groq_api_keys") and not hasattr(s, "llm_available")


def test_stale_groq_vars_are_ignored(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "x")
    Settings(_env_file=None)  # must not raise


def test_db_url_is_absolute():
    from app.db.database import SQLALCHEMY_DATABASE_URL
    assert SQLALCHEMY_DATABASE_URL.endswith("backend/advisor.db")
    assert not SQLALCHEMY_DATABASE_URL.startswith("sqlite:///./")


def test_env_example_loads_cleanly(monkeypatch):
    from app.config import BACKEND_DIR
    for k in ("PORT", "SNAPSHOT_DIR"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=BACKEND_DIR / ".env.example")
    assert s.snapshot_dir == BACKEND_DIR / "app" / "data" / "postings"
    assert s.port == 8701
