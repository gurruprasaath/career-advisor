from datetime import datetime, timedelta
from pathlib import Path

import jwt

from app.config import get_settings
from app.db import auth
from tests.api_helpers import make_client, register_and_login


def test_generates_and_persists_secret():
    first = auth.get_jwt_secret()
    assert len(first) >= 48
    assert auth.SECRET_FILE.read_text(encoding="utf-8").strip() == first
    auth.get_jwt_secret.cache_clear()
    assert auth.get_jwt_secret() == first


def test_settings_secret_wins(monkeypatch):
    monkeypatch.setattr(get_settings(), "jwt_secret", "from-settings")
    auth.get_jwt_secret.cache_clear()
    assert auth.get_jwt_secret() == "from-settings"
    assert not auth.SECRET_FILE.exists()


def test_no_default_secret_in_source():
    assert "super-secret" not in Path(auth.__file__).read_text(encoding="utf-8")


def test_token_signed_with_other_secret_is_rejected(monkeypatch):
    client, _ = make_client(monkeypatch)
    forged = jwt.encode({"sub": "a@b.com", "exp": datetime.utcnow() + timedelta(hours=1)},
                        "some-other-secret", algorithm=auth.ALGORITHM)
    r = client.get("/api/tracker/journeys", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_valid_token_accepted(monkeypatch):
    client, _ = make_client(monkeypatch)
    headers = register_and_login(client, "ok@example.com")
    assert client.get("/api/tracker/journeys", headers=headers).status_code == 200


def test_repo_endpoints_require_auth(monkeypatch):
    client, _ = make_client(monkeypatch)
    assert client.get("/api/github/repos").status_code == 401
    assert client.post("/api/github/repo/u/r/analyze").status_code == 401
    assert client.post("/api/github/repo/u/r/chat", json={"query": "x"}).status_code == 401
