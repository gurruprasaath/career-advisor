"""Native Ollama client: schema-constrained JSON via /api/chat."""
import json
import logging
import re
from types import SimpleNamespace
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import get_settings

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    """Ollama down, model missing, or timeout."""


def _chat(prompt: str, temperature: float, num_predict: int, fmt: dict | None = None) -> str:
    s = get_settings()
    body = {
        "model": s.ollama_model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "keep_alive": -1,
        "options": {"num_ctx": s.ollama_num_ctx, "temperature": temperature,
                    "num_predict": num_predict, "seed": 42},
    }
    if fmt is not None:
        body["format"] = fmt
    try:
        r = httpx.post(f"{s.ollama_url}/api/chat", json=body, timeout=s.ollama_timeout_s)
        r.raise_for_status()
        return r.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise LLMUnavailable(f"Ollama unavailable at {s.ollama_url} (model {s.ollama_model}): {e}") from e


def chat_json(prompt: str, schema: type[T], *, temperature: float = 0.0, num_predict: int = 2048) -> T:
    for attempt in range(2):
        content = _chat(prompt, temperature, num_predict, schema.model_json_schema())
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
                       json={"model": s.ollama_model, "prompt": "", "keep_alive": -1},
                       timeout=s.ollama_timeout_s)
        r.raise_for_status()
    except httpx.HTTPError as e:
        log.warning("Ollama preload of model %s failed: %s", s.ollama_model, e)


def get_llm(model: str | None = None, temperature: float = 0.2):  # legacy shim, removed in Task 12
    return None


def invoke_llm(llm, prompt: str, retries: int = 2, delay: float = 3.0):  # legacy shim, removed in Task 12
    return SimpleNamespace(content=chat_text(prompt))


# legacy shim, removed in Task 12
def extract_json(text: str) -> dict | list:
    """Pull the first JSON object/array out of an LLM response.

    Handles bare JSON, ```json fences, and leading/trailing prose.
    """
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # first balanced {...} or [...]
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        if start == -1:
            continue
        depth = 0
        for i in range(start, len(text)):
            if text[i] == opener:
                depth += 1
            elif text[i] == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
    raise ValueError(f"No parseable JSON in LLM output: {text[:200]!r}")
