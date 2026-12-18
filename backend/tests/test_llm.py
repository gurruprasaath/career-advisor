"""Native Ollama client: schema-constrained JSON, error mapping, status."""
from unittest.mock import MagicMock, patch

import httpx
import pytest
from pydantic import BaseModel

from app.core.llm import LLMUnavailable, chat_json, chat_text, ollama_status


class Out(BaseModel):
    x: int


def _resp(data, status=200):
    return httpx.Response(status, json=data, request=httpx.Request("POST", "http://x"))


@pytest.fixture
def fake_post():
    with patch("app.core.llm.httpx.post") as m:
        yield m


@pytest.fixture
def fake_get():
    with patch("app.core.llm.httpx.get") as m:
        yield m


def test_chat_json_sends_schema_ctx_keepalive(fake_post):
    fake_post.return_value = _resp({"message": {"content": '{"x": 3}'}})
    assert chat_json("p", Out) == Out(x=3)
    body = fake_post.call_args.kwargs["json"]
    assert body["format"] == Out.model_json_schema()
    assert body["options"]["num_ctx"] == 8192 and body["options"]["temperature"] == 0.0
    assert body["options"]["seed"] == 42 and body["keep_alive"] == -1 and body["stream"] is False
    assert fake_post.call_args.kwargs["timeout"] == 120


def test_chat_json_model_override_goes_in_request_body(fake_post):
    fake_post.return_value = _resp({"message": {"content": '{"x": 3}'}})
    chat_json("p", Out, model="m2")
    assert fake_post.call_args.kwargs["json"]["model"] == "m2"
    chat_json("p", Out)
    assert fake_post.call_args.kwargs["json"]["model"] == "qwen2.5:7b-instruct"
    fake_post.side_effect = httpx.ConnectError("refused")
    with pytest.raises(LLMUnavailable, match="m2"):
        chat_json("p", Out, model="m2")


def test_connection_error_raises_unavailable(fake_post):
    fake_post.side_effect = httpx.ConnectError("refused")
    with pytest.raises(LLMUnavailable):
        chat_json("p", Out)


def test_timeout_raises_unavailable(fake_post):
    fake_post.side_effect = httpx.ReadTimeout("slow")
    with pytest.raises(LLMUnavailable):
        chat_json("p", Out)


def test_model_missing_404_raises_unavailable(fake_post):
    fake_post.return_value = _resp({"error": "model not found"}, 404)
    with pytest.raises(LLMUnavailable):
        chat_json("p", Out)


def test_invalid_json_retried_once_then_valueerror(fake_post):
    fake_post.return_value = _resp({"message": {"content": "not json"}})
    with pytest.raises(ValueError):
        chat_json("p", Out)
    assert fake_post.call_count == 2


def test_chat_text_has_no_format(fake_post):
    fake_post.return_value = _resp({"message": {"content": "hi"}})
    assert chat_text("p") == "hi"
    assert "format" not in fake_post.call_args.kwargs["json"]


def test_ollama_status_model_present_and_loaded(fake_get):
    def get(url, **kw):
        names = {"/api/tags": "qwen2.5:7b-instruct", "/api/ps": "qwen2.5:7b-instruct"}
        path = url.replace("http://127.0.0.1:11434", "")
        return _resp({"models": [{"name": names[path]}]})
    fake_get.side_effect = get
    assert ollama_status() == {"reachable": True, "model_present": True, "loaded": True}


def test_ollama_status_unreachable(fake_get):
    fake_get.side_effect = httpx.ConnectError("refused")
    assert ollama_status() == {"reachable": False, "model_present": False, "loaded": False}


def test_preload_logs_warning_naming_model_when_missing(fake_post, caplog):
    from app.core.llm import preload
    fake_post.return_value = _resp({"error": "model not found"}, status=404)
    with caplog.at_level("WARNING"):
        preload()
    assert "qwen2.5:7b-instruct" in caplog.text


def test_preload_loads_model_at_analysis_context_size(fake_post):
    from app.core.llm import preload
    fake_post.return_value = _resp({})
    preload()
    assert fake_post.call_args.kwargs["json"]["options"]["num_ctx"] == 8192


def test_validation_retry_varies_seed(fake_post):
    fake_post.side_effect = [_resp({"message": {"content": "not json"}}),
                             _resp({"message": {"content": '{"x": 1}'}})]
    assert chat_json("p", Out) == Out(x=1)
    seeds = [c.kwargs["json"]["options"]["seed"] for c in fake_post.call_args_list]
    assert seeds == [42, 43]


def test_tracker_records_failures_in_its_own_context(fake_post):
    from app.core import llm
    fake_post.side_effect = httpx.ConnectError("refused")
    with llm.track_llm_failures() as fails:
        with pytest.raises(LLMUnavailable):
            chat_text("p")
    assert len(fails) == 1
    with pytest.raises(LLMUnavailable):  # outside any tracker: nothing recorded, no error
        chat_text("p")
    assert len(fails) == 1


def test_failure_in_another_thread_does_not_reach_the_job_tracker(fake_post):
    import threading
    from app.core import llm
    fake_post.side_effect = httpx.ConnectError("refused")
    errors = []

    def other_request():
        try:
            llm._chat("p", 0.0, 16)
        except LLMUnavailable as e:
            errors.append(e)

    with llm.track_llm_failures() as fails:
        t = threading.Thread(target=other_request)
        t.start()
        t.join()
    assert len(errors) == 1 and fails == []


def test_tracker_sees_failures_in_copied_contexts(fake_post):
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    from app.core import llm
    fake_post.side_effect = httpx.ConnectError("refused")

    def call():
        with pytest.raises(LLMUnavailable):
            llm._chat("p", 0.0, 16)

    with llm.track_llm_failures() as fails:
        contextvars.copy_context().run(call)
        with ThreadPoolExecutor(1) as ex:
            ex.submit(contextvars.copy_context().run, call).result()
    assert len(fails) == 2
