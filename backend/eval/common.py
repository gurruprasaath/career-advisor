"""Shared helpers for the evaluation harness.

Run every script from the backend/ directory with the project's virtual environment, e.g.
    .venv\\Scripts\\python.exe -m eval.snapshot
"""
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
BACKEND = EVAL_DIR.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

DATA = EVAL_DIR / "data"
POSTINGS = DATA / "postings"
RESULTS = EVAL_DIR / "results"
for _d in (DATA, POSTINGS, RESULTS):
    _d.mkdir(exist_ok=True)

# The six roles the JobSpy provider serves. The gap-threshold rule was tuned on the first three
# (Data Engineer was the failing case that triggered the change); the other three are held out.
ROLES = ["Cybersecurity Analyst", "Data Engineer", "Full-Stack Developer",
         "Data Scientist", "ML Engineer", "DevOps Engineer"]
TUNING_ROLES = {"Cybersecurity Analyst", "Data Engineer", "Full-Stack Developer"}
HELD_OUT_ROLES = {"Data Scientist", "ML Engineer", "DevOps Engineer"}


def slug(role: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")


def configure(llm: str) -> None:
    """llm = 'local' (Ollama only, Groq disabled) or 'groq' (Groq first, as in production)."""
    if llm == "local":
        os.environ["GROQ_API_KEYS"] = ""
    else:
        os.environ.pop("GROQ_API_KEYS", None)  # fall back to backend/.env
    os.environ["JOB_PROVIDER"] = "jobspy"
    # Live YouTube search is disabled in every evaluation run: the Data API quota (about 100 searches per day) is
    # smaller than one evaluation sweep, and quota exhaustion mid-run would change the candidates of later runs.
    os.environ["YOUTUBE_API_KEY"] = ""
    from app.config import get_settings
    get_settings.cache_clear()


def snapshot_path(role: str) -> Path:
    return POSTINGS / f"{slug(role)}.json"


def load_snapshot(role: str) -> list:
    return json.loads(snapshot_path(role).read_text(encoding="utf-8"))["postings"]


class ReplayProvider:
    """Serves the frozen postings, so every condition sees exactly the same market."""

    def fetch(self, role: str, limit: int = 50) -> list:
        return load_snapshot(role)[:limit] if limit else load_snapshot(role)

    def available_roles(self) -> list:
        return list(ROLES)


def install_replay() -> None:
    import app.agents.job_matcher as jm
    import app.agents.market_agent as ma
    ma.get_job_provider = lambda: ReplayProvider()
    jm.get_job_provider = lambda: ReplayProvider()


def environment() -> dict:
    """Hardware / software record for the paper."""
    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:  # pragma: no cover
            return f"unavailable ({e})"
    from app.config import get_settings
    s = get_settings()
    return {
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "cpu": run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"]),
        "ram_gb": round(float(run(["powershell", "-NoProfile", "-Command",
                                   "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"]) or 0) / 1e9, 1),
        "gpu": run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]),
        "ollama": run(["ollama", "--version"]),
        "local_model": s.planner_model,
        "groq_model": s.groq_model,
        "groq_keys_configured": len([k for k in s.groq_api_keys.split(",") if k.strip()]) if s.groq_api_keys else 0,
        "max_revision_loops": s.max_revision_loops,
        "verifier_pass_threshold": s.verifier_pass_threshold,
    }


def append_jsonl(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
