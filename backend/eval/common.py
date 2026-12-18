"""Shared helpers for the evaluation harness.

Run every script from the backend/ directory with the project's virtual environment, e.g.
    .venv\\Scripts\\python.exe -m scripts.refresh_snapshot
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
POSTINGS = BACKEND / "app" / "data" / "postings"  # frozen snapshot (read by the app too)
RESULTS = EVAL_DIR / "results"
for _d in (DATA, RESULTS):
    _d.mkdir(exist_ok=True)

# The six roles the JobSpy provider serves. The gap-threshold rule was tuned on the first three
# (Data Engineer was the failing case that triggered the change); the other three are held out.
ROLES = ["Cybersecurity Analyst", "Data Engineer", "Full-Stack Developer",
         "Data Scientist", "ML Engineer", "DevOps Engineer"]
TUNING_ROLES = {"Cybersecurity Analyst", "Data Engineer", "Full-Stack Developer"}
HELD_OUT_ROLES = {"Data Scientist", "ML Engineer", "DevOps Engineer"}


# v2 runs write to their own files; the v1 (Groq-era) result files stay untouched for the paper's v1 figures.
MATRIX_JSONL = RESULTS / "matrix_v2.jsonl"
MATRIX_ENV = RESULTS / "environment_matrix_v2.json"


JUDGE_MODEL = "gemma3:12b"  # advisory judge for the verifier studies (a different model from the planner's)


def latency_paths(live: bool = False) -> tuple:
    tag = "v2_live" if live else "v2"
    return RESULTS / f"latency_{tag}.jsonl", RESULTS / f"environment_latency_{tag}.json"


def profile_path(key: str) -> Path:
    """Cached v2 (Ollama) profile extraction; v1's profile_{key}.json files are left alone."""
    return RESULTS / f"profile_v2_{key}.json"


def slug(role: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", role.lower()).strip("-")


def configure(provider: str = "snapshot") -> None:
    """Evaluation runs on Ollama only; `provider` selects the job source ("snapshot" replays the frozen postings)."""
    os.environ["JOB_PROVIDER"] = provider
    # Live YouTube search is disabled in every evaluation run: the Data API quota (about 100 searches per day) is
    # smaller than one evaluation sweep, and quota exhaustion mid-run would change the candidates of later runs.
    os.environ["YOUTUBE_API_KEY"] = ""
    from app.config import get_settings
    get_settings.cache_clear()


def snapshot_path(role: str) -> Path:
    return POSTINGS / f"{slug(role)}.json"


def load_snapshot(role: str) -> list:
    return json.loads(snapshot_path(role).read_text(encoding="utf-8"))["postings"]


def install_replay() -> None:
    from app.config import get_settings
    from app.providers.snapshot import SnapshotJobProvider
    import app.agents.job_matcher as jm
    import app.agents.market_agent as ma
    provider = SnapshotJobProvider(get_settings().snapshot_dir)
    ma.get_job_provider = lambda: provider
    jm.get_job_provider = lambda: provider


def environment() -> dict:
    """Hardware / software record for the paper."""
    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:  # pragma: no cover
            return f"unavailable ({e})"
    from app.config import get_settings
    from app.core.versions import current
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
        "local_model": s.ollama_model,
        "versions": current(),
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
