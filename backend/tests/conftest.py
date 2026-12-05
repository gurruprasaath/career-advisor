import pytest

from app.config import get_settings
from app.db import auth


@pytest.fixture(autouse=True)
def isolated_secret(monkeypatch, tmp_path):
    """Never touch the real backend/.jwt_secret or depend on .env's JWT_SECRET."""
    monkeypatch.setattr(auth, "SECRET_FILE", tmp_path / ".jwt_secret")
    monkeypatch.setattr(get_settings(), "jwt_secret", "")
    auth.get_jwt_secret.cache_clear()
    yield
    auth.get_jwt_secret.cache_clear()
