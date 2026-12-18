"""The active course catalog.

Courses come from the pinned (CATALOG_PIN) or newest data/catalog/courses_YYYY-MM-DD.json,
plus the newest youtube_YYYY-MM-DD.json under 30 days old (YouTube API data may not be kept
longer). With no snapshot yet, the hand-made seed list data/courses_sample.json is used.

Snapshots are written by `python -m app.core.catalog_refresh`. data/catalog/ is git-ignored;
commit the pinned snapshot with `git add -f`. A new snapshot takes effect at the next start.
"""
import json
import logging
from datetime import date
from functools import lru_cache
from pathlib import Path

from ..config import DATA_DIR, get_settings
from .taxonomy import load_taxonomy

log = logging.getLogger(__name__)

CATALOG_DIR = DATA_DIR / "catalog"
SEED = DATA_DIR / "courses_sample.json"
NEVER_USE = DATA_DIR / "catalog_never_use.json"  # wrong matches found by hand: {id: reason}
YOUTUBE_MAX_AGE_DAYS = 30
STALE_DAYS = 7


def file_date(path: Path) -> date:
    return date.fromisoformat(path.stem.split("_", 1)[1])


def dated(prefix: str) -> list[Path]:
    """Snapshot files of one kind, newest first."""
    return sorted(CATALOG_DIR.glob(f"{prefix}_????-??-??.json"), reverse=True)


def _age(d: date | str) -> int:
    return (date.today() - (date.fromisoformat(d) if isinstance(d, str) else d)).days


def active_files() -> tuple[Path, Path | None]:
    """(courses file, youtube file or None)."""
    pin = get_settings().catalog_pin
    pinned = CATALOG_DIR / f"courses_{pin}.json"
    if pin and not pinned.exists():
        log.error("CATALOG_PIN=%s but %s does not exist; using the newest snapshot", pin, pinned.name)
    courses = pinned if pin and pinned.exists() else next(iter(dated("courses")), SEED)
    youtube = next((p for p in dated("youtube") if _age(file_date(p)) < YOUTUBE_MAX_AGE_DAYS), None)
    return courses, youtube


@lru_cache(maxsize=1)
def serving() -> tuple[Path, Path | None]:
    """The files this process serves, chosen once: a refresh written while the app runs is
    used (and reported by /api/health) only from the next start."""
    return active_files()


def read(path: Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))["courses"]
    return [{**r, "source": "seed"} for r in rows] if path == SEED else rows


def never_use() -> set[str]:
    return set(json.loads(NEVER_USE.read_text(encoding="utf-8"))) - {"_comment"} if NEVER_USE.exists() else set()


def load() -> list[dict]:
    """Usable entries: link not known dead, not on the never-use list, YouTube under 30 days old."""
    courses, youtube = serving()
    rows = read(courses)
    if youtube:
        rows += [r for r in read(youtube) if _age(r["fetched_at"]) < YOUTUBE_MAX_AGE_DAYS]
    banned = never_use()
    return [r for r in rows if r.get("link_status") != "dead" and r["id"] not in banned]


def dead_ids() -> set[str]:
    """Ids the catalog itself marks dead in the served files (not filtered by the never-use list)."""
    return {r["id"] for path in serving() if path for r in read(path) if r.get("link_status") == "dead"}


def prune_youtube(today: date):
    """Delete YouTube files holding any row 30+ days old (the API terms' storage limit);
    a refresh that could not re-check playlists carries rows forward with their old dates."""
    for p in dated("youtube"):
        rows = read(p)
        oldest = min((date.fromisoformat(r["fetched_at"]) for r in rows), default=file_date(p))
        if (today - oldest).days >= YOUTUBE_MAX_AGE_DAYS:
            p.unlink()


def stale() -> bool:
    newest = next(iter(dated("courses")), None)
    return newest is None or _age(file_date(newest)) >= STALE_DAYS


def info() -> dict:
    """For /api/health and the results page."""
    try:
        courses, youtube = serving()
        rows = load()
        covered = {r["skill_id"] for r in rows}
        return {"as_of": None if courses == SEED else file_date(courses).isoformat(),
                "pinned": courses.stem == f"courses_{get_settings().catalog_pin}",
                "courses": len(rows), "youtube": youtube is not None,
                "skills_covered": len(covered),
                "skills_without_course": sorted(set(load_taxonomy()) - covered)}
    except Exception as e:  # health must never raise
        return {"error": type(e).__name__}
