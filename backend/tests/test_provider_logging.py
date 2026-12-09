"""Provider errors must never put API keys (carried in request URLs) into logs."""
import logging
from types import SimpleNamespace

import httpx
import pytest
import requests

from app.providers import adzuna, youtube


def test_youtube_error_log_omits_api_key(monkeypatch, caplog):
    monkeypatch.setattr(youtube, "get_settings", lambda: SimpleNamespace(youtube_api_key="SECRET"))

    def fail(*a, **k):
        resp = requests.Response()
        resp.status_code = 403
        raise requests.HTTPError(
            "403 Client Error for url: https://www.googleapis.com/youtube/v3/search?key=SECRET",
            response=resp)

    monkeypatch.setattr(youtube.requests, "get", fail)
    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as err:
        youtube.search_playlists("python")
    assert "SECRET" not in caplog.text and "403" in caplog.text
    assert "SECRET" not in str(err.value) and err.value.__cause__ is None and err.value.__suppress_context__


def test_adzuna_http_error_omits_app_key(monkeypatch):
    monkeypatch.setattr(adzuna, "get_settings", lambda: SimpleNamespace(
        adzuna_app_id="ID", adzuna_app_key="SECRET", adzuna_country="in"))

    def fail(url, params=None, **k):
        req = httpx.Request("GET", url, params=params)
        return httpx.Response(401, request=req)

    monkeypatch.setattr(adzuna.httpx, "get", fail)
    with pytest.raises(RuntimeError) as ei:
        adzuna.AdzunaJobProvider().fetch("Data Scientist")
    err = ei.value
    chain = [err, err.__cause__, err.__context__]
    assert not any("SECRET" in str(e) for e in chain if e is not None)
    assert "401" in str(err)


def test_httpx_request_lines_not_logged():
    from app import main  # noqa: F401  (configures logging on import)
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
