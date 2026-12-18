"""Native Ollama client: schema-constrained JSON via /api/chat."""
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import get_settings

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    """Ollama down, model missing, or timeout."""


# Agents swallow LLMUnavailable and degrade, so callers that must not accept a
# degraded run (analysis jobs) track failures in their own context. The holder is
# a mutable list so appends made in a copied context (LangGraph nodes) still land.
_failures: ContextVar[list | None] = ContextVar("llm_failures", default=None)


@contextmanager
def track_llm_failures():
    holder: list = []
    token = _failures.set(holder)
    try:
        yield holder
    finally:
        _failures.reset(token)


def _chat(prompt: str, temperature: float, num_predict: int, fmt: dict | None = None,
          seed: int = 42, model: str | None = None) -> str:
    s = get_settings()
    model = model or s.ollama_model
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "keep_alive": -1,
        "options": {"num_ctx": s.ollama_num_ctx, "temperature": temperature,
                    "num_predict": num_predict, "seed": seed},
    }
    if fmt is not None:
        body["format"] = fmt
    try:
        r = httpx.post(f"{s.ollama_url}/api/chat", json=body, timeout=s.ollama_timeout_s)
        r.raise_for_status()
        return r.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        err = LLMUnavailable(f"Ollama unavailable at {s.ollama_url} (model {model}): {e}")
        holder = _failures.get()
        if holder is not None:
            holder.append(err)
        raise err from e


def chat_json(prompt: str, schema: type[T], *, temperature: float = 0.0, num_predict: int = 2048,
              model: str | None = None) -> T:
    for attempt in range(2):
        # a new seed on retry: the same deterministic request would fail the same way
        content = _chat(prompt, temperature, num_predict, schema.model_json_schema(), seed=42 + attempt,
                        model=model)
        try:
            return schema.model_validate_json(content)
        except ValidationError:
            log.warning("LLM output failed %s validation (attempt %d)", schema.__name__, attempt + 1)
    raise ValueError(f"LLM output failed {schema.__name__} validation")


def chat_text(prompt: str, *, temperature: float = 0.3, num_predict: int = 1024) -> str:
    return _chat(prompt, temperature, num_predict)


def ollama_status() -> dict:
    s = get_settings()
    out = {"reachable": False, "model_present": False, "loaded": False}
    try:
        def names(path):
            r = httpx.get(f"{s.ollama_url}{path}", timeout=5)
            r.raise_for_status()
            return {m.get("name") for m in r.json().get("models", [])}
        out["model_present"] = s.ollama_model in names("/api/tags")
        out["reachable"] = True
        out["loaded"] = s.ollama_model in names("/api/ps")
    except (httpx.HTTPError, ValueError):
        pass
    return out


def preload() -> None:
    s = get_settings()
    try:
        r = httpx.post(f"{s.ollama_url}/api/generate",
                       json={"model": s.ollama_model, "prompt": "", "keep_alive": -1,
                             "options": {"num_ctx": s.ollama_num_ctx}},
                       timeout=s.ollama_timeout_s)
        r.raise_for_status()
    except httpx.HTTPError as e:
        log.warning("Ollama preload of model %s failed: %s", s.ollama_model, e)
