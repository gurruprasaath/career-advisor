"""Content hashes that feed the analysis cache key and the health endpoint."""
import hashlib
from functools import lru_cache
from pathlib import Path

from ..config import get_settings
from ..providers import get_job_provider

_DATA = Path(__file__).resolve().parent.parent / "data"
_TAXONOMY_FILES = ("skills_taxonomy.json", "skill_subtopics.json")  # + the active catalog files
# (module, constant) in fixed order; changing it changes every hash.
_PROMPTS = (
    ("profile_agent", "EXTRACT_PROMPT"), ("review_agent", "REVIEW_PROMPT"),
    ("planner_agent", "PLAN_PROMPT"), ("verifier_agent", "CRITIQUE_PROMPT"), ("quiz_agent", "QUIZ_PROMPT"),
    ("interview_agent", "TIPS_PROMPT"), ("competency_agent", "RATIONALE_PROMPT"),
    ("verifier_agent", "RULES_VERSION"),  # appended: bump it when the rules or repair change behaviour
)


@lru_cache
def prompt_version() -> str:
    import importlib
    h = hashlib.sha256()
    for mod, const in _PROMPTS:
        text = getattr(importlib.import_module(f"app.agents.{mod}"), const)
        h.update(text.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:12]


@lru_cache
def taxonomy_version() -> str:
    from . import catalog
    h = hashlib.sha256()
    for path in [_DATA / n for n in _TAXONOMY_FILES] + [p for p in catalog.serving() if p]:
        h.update(path.read_bytes())
    return h.hexdigest()[:12]


def snapshot_info() -> dict:
    """{"id", "roles", "as_of"} for the active job provider; never raises."""
    try:
        p = get_job_provider()
        roles = p.available_roles()
        as_of = {r: p.as_of(r) for r in roles} if hasattr(p, "as_of") else {}
        return {"id": getattr(p, "snapshot_id", type(p).__name__), "roles": roles, "as_of": as_of}
    except Exception:
        return {"id": None, "roles": [], "as_of": {}}


def current() -> dict:
    return {"model": get_settings().ollama_model, "prompt": prompt_version(),
            "taxonomy": taxonomy_version(), "snapshot": snapshot_info()["id"]}
