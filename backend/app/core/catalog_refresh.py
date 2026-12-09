"""Weekly course-catalog refresh.

    python -m app.core.catalog_refresh [--source mslearn nptel fcc youtube] [--dry-run]

Design: docs/superpowers/specs/2026-12-09-auto-refreshing-course-catalog-design.md.
Pulls candidates from sources whose terms allow automated access (Microsoft Learn catalog
API, NPTEL, freeCodeCamp, YouTube Data API), maps each to one taxonomy skill or none by
embedding similarity, link-checks what it keeps and writes data/catalog/:
courses_YYYY-MM-DD.json, youtube_YYYY-MM-DD.json, changes_YYYY-MM-DD.md.

Safety: a failed source keeps last run's entries; if no source answers, or the catalog would
shrink by more than 20%, nothing is written and the exit code is 1.
"""
import argparse
import html
import json
import logging
import os
import re
import sys
import threading
import time
from datetime import date
from urllib.parse import urlparse

import httpx
import numpy as np

from ..config import get_settings
from ..providers import youtube
from . import catalog
from .taxonomy import load_taxonomy, subtopics_for

log = logging.getLogger(__name__)

SOURCES = ("mslearn", "nptel", "fcc", "youtube")
PER_SKILL, PER_SOURCE = 8, 3
FLOOR = 0.8               # refuse to write below 80% of the previous alive count
KEEP_SNAPSHOTS = 8
UNKNOWN_RUNS_TO_REPORT = 4
MIN_PLAYLIST_ITEMS = 5
LEVELS = ["beginner", "intermediate", "advanced"]
UA = {"User-Agent": "Mozilla/5.0 (compatible; career-advisor-catalog/1.0)"}

# ---- skill mapping ----

def skill_docs() -> dict[str, str]:
    """What each skill is about: name, aliases and its curated sub-topic names."""
    return {sid: f"{s.name}. {', '.join(s.aliases)}. " + ", ".join(t.name for t in subtopics_for(sid))
            for sid, s in load_taxonomy().items()}


def candidate_text(title: str, description: str = "") -> str:
    """Title plus the first 30 words of a description (the form calibration used)."""
    words = re.sub(r"<[^>]+>", " ", html.unescape(description or "")).split()
    if " ".join(words[:8]).startswith("This content is a part of"):
        words = []  # Microsoft Learn's filler summary says nothing about the content
    return " ".join([title, *words[:30]]).strip()


class Mapper:
    """Assigns a text to its best-matching skill, or None, with the calibrated rule."""

    def __init__(self, embed=None, threshold=None, margin=None):
        if embed is None:
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            embed = DefaultEmbeddingFunction()  # the MiniLM ONNX model Chroma already uses
        s = get_settings()
        self.embed = embed
        self.threshold = s.catalog_threshold if threshold is None else threshold
        self.margin = s.catalog_margin if margin is None else margin
        docs = skill_docs()
        self.ids = list(docs)
        self.skills = self._vectors(list(docs.values()))

    def _vectors(self, texts: list[str]) -> np.ndarray:
        out = [np.asarray(self.embed(texts[k:k + 256]), dtype=np.float32) for k in range(0, len(texts), 256)]
        v = np.vstack(out) if out else np.zeros((0, 384), dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    def scores(self, texts: list[str]) -> np.ndarray:
        return self._vectors(texts) @ self.skills.T

    def pick(self, row: np.ndarray, hints=(), threshold=None, margin=None) -> tuple[str | None, float]:
        t = self.threshold if threshold is None else threshold
        m = self.margin if margin is None else margin
        best, second = np.argsort(row)[::-1][:2]
        sid, score = self.ids[best], float(row[best])
        if score < t or score - float(row[second]) < m or (hints and sid not in hints):
            return None, score
        return sid, score

    def map(self, cands: list[dict]) -> tuple[list[dict], int]:
        """Candidates with skill_id and score set; plus how many fit no skill."""
        if not cands:
            return [], 0
        kept = []
        for c, row in zip(cands, self.scores([c.pop("text") for c in cands])):
            sid, score = self.pick(row, set(c.pop("hints", ())))
            if sid:
                kept.append({**c, "skill_id": sid, "score": round(score, 4)})
        return kept, len(cands) - len(kept)

# ---- source adapters: each returns candidates {id, source, title, url, provider, free,
#      level, duration_minutes, text, hints} ----

# Microsoft Learn products outside the taxonomy (business apps, Office, devices): skipped.
MS_OFF_TAXONOMY = re.compile(
    r"^(dynamics|m365|office|power-(platform|apps|automate|pages)|dataverse|viva|ms-copilot|microsoft-365"
    r"|mscloud|industry-solutions|hololens|minecraft|surface|customer-insights|ai-builder"
    r"|microsoft-copilot-studio|mrtk|windows-mixed-reality|consumer|intune|mem$)")
# Product -> allowed skills. Any other "azure*" product allows "azure". A hint narrows the
# choice; it never assigns a skill the relevance check did not pick.
MS_HINTS = {
    "azure-kubernetes-service": "kubernetes azure", "azure-container-registry": "docker azure",
    "azure-container-apps": "docker azure", "azure-sql-database": "sql azure",
    "azure-sql-managed-instance": "sql azure", "azure-sql-virtual-machines": "sql azure",
    "azure-sqlserver-vm": "sql azure", "sql-server": "sql", "azure-database-postgresql": "sql azure",
    "azure-cosmos-db": "nosql azure", "azure-databricks": "databricks spark azure",
    "azure-machine-learning": "mlops ml-fundamentals azure", "azure-openai": "llms rag agentic-ai azure",
    "azure-devops": "cicd azure", "azure-pipelines": "cicd azure", "azure-repos": "git azure",
    "azure-monitor": "monitoring azure", "azure-log-analytics": "monitoring azure",
    "azure-key-vault": "cloud-security azure", "azure-firewall": "network-security azure",
    "azure-virtual-network": "networking azure", "azure-backup": "disaster-recovery azure",
    "azure-translator-speech": "speech-recognition azure", "language-service": "nlp",
    "github": "git cicd", "dotnet": "dotnet", "aspnet-core": "dotnet",
    "power-bi": "data-viz", "fabric": "data-warehousing etl data-modeling spark",
    "entra-id": "iam", "entra": "iam", "microsoft-sentinel": "siem",
    "defender-endpoint": "endpoint-security", "defender-for-cloud": "cloud-security",
    "microsoft-purview": "dlp security-compliance", "windows-server": "windows", "windows": "windows",
    "windows-11": "windows", "windows-10": "windows", "microsoft-foundry": "llms agentic-ai rag",
    "foundry-tools": "llms agentic-ai rag", "foundry-agent-service": "agentic-ai llms",
}


def _ms_hints(products: list[str]) -> set[str]:
    hints = set()
    for p in products:
        if p in MS_HINTS:
            hints |= set(MS_HINTS[p].split())
        elif p.startswith("azure"):
            hints.add("azure")
    return hints


def mslearn_records(client: httpx.Client) -> list[dict]:
    d = client.get("https://learn.microsoft.com/api/catalog/",
                   params={"type": "modules,learningPaths", "locale": "en-us"}, timeout=180)
    d.raise_for_status()
    d = d.json()
    return d.get("modules", []) + d.get("learningPaths", [])


def _ms_candidate(m: dict) -> dict:
    levels = [lv for lv in m.get("levels") or [] if lv in LEVELS]
    return {"id": f"mslearn:{m['uid']}", "source": "mslearn", "title": m["title"],
            "url": m["url"],  # keep WT.mc_id: Microsoft APIs ToS forbids altering referral ids
            "provider": "Microsoft Learn", "free": True,
            "level": min(levels, key=LEVELS.index) if levels else None,
            "duration_minutes": m.get("duration_in_minutes"),
            "text": candidate_text(m["title"], m.get("summary", "")),
            "hints": sorted(_ms_hints(m.get("products") or []))}


def off_taxonomy(m: dict) -> bool:
    prods = m.get("products") or []
    return bool(prods) and all(MS_OFF_TAXONOMY.match(p) for p in prods)


def fetch_mslearn(client: httpx.Client) -> list[dict]:
    return [_ms_candidate(m) for m in mslearn_records(client) if not off_taxonomy(m)]


# NPTEL's /courses page embeds every course as ["id","title","professor",inst,discipline,_,weeks,"level",...]
NPTEL_ROW = re.compile(r'\["(\d{9})","([^"]*)","([^"]*)",-?\d+,(\d+),-?\d+,(-?\d+),"([^"]*)"')
NPTEL_DISCIPLINES = {"106"}  # Computer Science & Engineering


def parse_nptel(page: str, disciplines=NPTEL_DISCIPLINES) -> list[dict]:
    seen = {}
    for cid, title, _prof, disc, weeks, _lvl in NPTEL_ROW.findall(html.unescape(page)):
        if disc in disciplines and cid not in seen:
            seen[cid] = {"id": f"nptel:{cid}", "source": "nptel", "title": title,
                         "url": f"https://nptel.ac.in/courses/{cid}", "provider": "NPTEL", "free": True,
                         "level": None,  # NPTEL's UG/PG does not map to beginner..advanced
                         "duration_minutes": None, "text": title, "hints": []}
    return list(seen.values())


def fetch_nptel(client: httpx.Client) -> list[dict]:
    r = client.get("https://nptel.ac.in/courses", headers=UA, timeout=60)
    r.raise_for_status()
    rows = parse_nptel(r.text)
    if not rows:
        raise ValueError("NPTEL page layout changed: no course rows found")
    return rows


FCC_CURRICULUM = ("https://raw.githubusercontent.com/freeCodeCamp/freeCodeCamp/main/"
                  "curriculum/structure/curriculum.json")


def parse_fcc(curriculum: dict) -> list[dict]:
    certs = curriculum["certifications"]
    out = []
    for slug in certs:
        base = re.sub(r"-v\d+$", "", slug)
        newest = max((c for c in certs if re.sub(r"-v\d+$", "", c) == base),
                     key=lambda c: int(m.group(1)) if (m := re.search(r"-v(\d+)$", c)) else 0)
        if re.search(r"legacy|english|chinese|spanish", slug) or slug != newest:
            continue  # language courses, retired versions, and certs replaced by a newer -vN
        title = re.sub(r"-v\d+$", "", slug).replace("-", " ").title()
        out.append({"id": f"fcc:{slug}", "source": "fcc", "title": f"freeCodeCamp: {title}",
                    "url": f"https://www.freecodecamp.org/learn/{slug}", "provider": "freeCodeCamp",
                    "free": True, "level": "beginner", "duration_minutes": None,
                    "text": title, "hints": []})
    return out


def fetch_fcc(client: httpx.Client) -> list[dict]:
    r = client.get(FCC_CURRICULUM, timeout=60)
    r.raise_for_status()
    return parse_fcc(r.json())


FETCHERS = {"mslearn": fetch_mslearn, "nptel": fetch_nptel, "fcc": fetch_fcc}

# ---- link check ----

SOFT_404 = re.compile(r"not found|\b404\b|page (doesn.t|does not) exist", re.I)


def check_link(client: httpx.Client, url: str) -> str:
    """alive | dead | unknown (blocked, rate-limited or unreachable: existence not known)."""
    try:
        r = client.get(url, headers=UA, timeout=10, follow_redirects=True)
    except (httpx.InvalidURL, httpx.UnsupportedProtocol):
        return "dead"
    except httpx.HTTPError:
        return "unknown"
    if r.status_code in (404, 410):
        return "dead"
    if r.status_code >= 400:
        return "unknown"
    title = re.search(r"<title[^>]*>(.*?)</title>", r.text[:30000], re.S | re.I)
    if title and SOFT_404.search(title.group(1)):
        return "dead"
    if urlparse(str(r.url)).path.strip("/") == "" and urlparse(url).path.strip("/") != "":
        return "dead"  # redirected to the site's home page
    return "alive"


def apply_check(entry: dict, result: str, prev: dict | None, today: str) -> dict:
    """Entry with link_status/dead_runs/unknown_runs/checked_at updated from one check."""
    prev = prev or {}
    e = {**entry, "dead_runs": 0, "unknown_runs": 0,
         "checked_at": prev.get("checked_at"), "link_status": prev.get("link_status")}
    if result == "alive":
        e.update(link_status="alive", checked_at=today)
    elif result == "dead":
        e.update(link_status="dead", checked_at=today, dead_runs=prev.get("dead_runs", 0) + 1)
    else:
        e["unknown_runs"] = prev.get("unknown_runs", 0) + 1
        if not e["link_status"] or e["link_status"] == "unknown":
            # seeds were checked by a person when the list was made; new links must prove themselves
            e["link_status"] = "alive" if entry["source"] == "seed" else "unknown"
    return e

# ---- selection ----

def select(entries: list[dict]) -> list[dict]:
    """Up to PER_SKILL alive entries per skill: seeds first, then by score with at most
    PER_SOURCE per source, entries with a known level ahead of those without."""
    by_skill: dict[str, list[dict]] = {}
    for e in entries:
        if e["link_status"] == "alive":
            by_skill.setdefault(e["skill_id"], []).append(e)
    out = []
    for sid in sorted(by_skill):
        per_source: dict[str, int] = {}
        for e in sorted(by_skill[sid], key=lambda e: (e["source"] != "seed", e.get("level") is None,
                                                       -e.get("score", 0), e["id"])):
            n = per_source.get(e["source"], 0)
            if e["source"] != "seed" and n >= PER_SOURCE:
                continue
            per_source[e["source"]] = n + 1
            out.append(e)
            if sum(per_source.values()) >= PER_SKILL:
                break
    return out


def shortlist(entries: list[dict]) -> list[dict]:
    """What is worth link-checking: seeds plus the top PER_SOURCE per source per skill."""
    seen: dict[tuple, int] = {}
    out = []
    for e in sorted(entries, key=lambda e: (e["source"] != "seed", -e.get("score", 0), e["id"])):
        k = (e["skill_id"], e["source"])
        if e["source"] == "seed" or seen.get(k, 0) < PER_SOURCE:
            seen[k] = seen.get(k, 0) + 1
            out.append(e)
    return out

# ---- I/O ----

def previous() -> tuple[dict[str, dict], int, dict[str, str]]:
    """({id: entry} from the newest courses + youtube snapshots, previous alive course count,
    {skill_id: date last searched on YouTube})."""
    courses = next(iter(catalog.dated("courses")), None)
    rows = catalog.read(courses) if courses else []
    alive = sum(r.get("link_status") == "alive" for r in rows) if courses else len(catalog.read(catalog.SEED))
    yt = next(iter(catalog.dated("youtube")), None)
    searched = {}
    if yt:
        data = json.loads(yt.read_text(encoding="utf-8"))
        rows += data["courses"]
        searched = data.get("searched", {})
    return {r["id"]: r for r in rows}, alive, searched


def _fresh(e: dict, today: str) -> bool:
    """YouTube API data may be kept 30 days at most."""
    return (date.fromisoformat(today) - date.fromisoformat(e["fetched_at"])).days < catalog.YOUTUBE_MAX_AGE_DAYS


def _write(path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # atomic: a killed background refresh never leaves half a file


def _prune(today: date):
    pin = get_settings().catalog_pin
    for p in catalog.dated("courses")[KEEP_SNAPSHOTS:]:
        if p.stem != f"courses_{pin}":
            p.unlink()
            p.with_name(p.name.replace("courses_", "changes_").replace(".json", ".md")).unlink(missing_ok=True)
    catalog.prune_youtube(today)

# ---- YouTube ----

def youtube_step(prev: dict[str, dict], kept: list[dict], mapper: Mapper, today: str,
                 budget: int, searched_before: dict[str, str]) -> tuple[list[dict], dict, dict[str, str]]:
    """Re-check last run's playlists, then search for skills with < 2 courses first, then the
    skills searched longest ago. Returns (entries, status, {skill_id: last search date})."""
    old = {i: e for i, e in prev.items() if e["source"] == "youtube" and _fresh(e, today)}
    try:
        live = youtube.playlist_details([i.split(":", 1)[1] for i in old])
    except RuntimeError as e:
        # no key or no network: keep last run's entries until their 30 days run out
        return list(old.values()), {"status": "failed", "error": str(e)}, searched_before
    entries = []
    for i, e in old.items():
        d = live.get(i.split(":", 1)[1])
        if d and d["items"] >= MIN_PLAYLIST_ITEMS:
            entries.append({**e, "title": d["title"], "fetched_at": today, "checked_at": today,
                            "link_status": "alive"})  # refreshed, so its 30 days restart
    alive = {}
    for e in kept + entries:
        alive[e["skill_id"]] = alive.get(e["skill_id"], 0) + 1
    names = {sid: s.name for sid, s in load_taxonomy().items()}
    order = sorted(names, key=lambda sid: (alive.get(sid, 0) >= 2, searched_before.get(sid, ""), sid))
    found, searched, error = [], 0, None
    last_searched = dict(searched_before)
    for sid in order[:budget]:
        try:
            hits = youtube.search_playlists(f"{names[sid]} full course")
        except RuntimeError as e:
            error = str(e)  # quota spent or offline: stop, keep what we have
            break
        searched += 1
        last_searched[sid] = today
        found += [{"id": f"youtube:{h['id']}", "source": "youtube", "title": h["title"],
                   "url": f"https://www.youtube.com/playlist?list={h['id']}",
                   "provider": f"YouTube ({h['channel']})", "free": True, "level": None,
                   "duration_minutes": None, "text": candidate_text(h["title"], h["description"]),
                   "hints": [sid], "fetched_at": today} for h in hits if f"youtube:{h['id']}" not in old]
    mapped, none = mapper.map(found)
    try:
        details = youtube.playlist_details([e["id"].split(":", 1)[1] for e in mapped])
    except RuntimeError:
        details = {}
    for e in mapped:
        d = details.get(e["id"].split(":", 1)[1])
        if d and d["items"] >= MIN_PLAYLIST_ITEMS:
            entries.append({**e, "checked_at": today, "link_status": "alive",
                            "dead_runs": 0, "unknown_runs": 0})
    return entries, {"status": "ok" if searched else "failed", "searched": searched,
                     "fetched": len(found), "none": none, "kept": len(entries),
                     **({"error": error} if error else {})}, last_searched

# ---- the run ----

def refresh(sources=SOURCES, dry_run=False, client: httpx.Client | None = None,
            mapper: Mapper | None = None, today: date | None = None) -> int:
    today = today or date.today()
    day = today.isoformat()
    client = client or httpx.Client()
    prev, prev_alive, searched = previous()
    mapper = mapper or Mapper()
    pool: dict[str, dict] = {}
    for r in catalog.read(catalog.SEED):
        pool[r["id"]] = {**r, "score": 1.0}
    status: dict[str, dict] = {}
    for name, fetch in FETCHERS.items():
        carried = {i: e for i, e in prev.items() if e["source"] == name}
        if name not in sources:
            pool.update(carried)
            status[name] = {"status": "skipped", "carried": len(carried)}
            continue
        try:
            cands = fetch(client)
            if not cands:
                raise ValueError("source answered with no courses")  # e.g. a retired API
        except Exception as e:
            log.warning("catalog source %s failed: %s", name, type(e).__name__)
            pool.update(carried)
            status[name] = {"status": "failed", "error": type(e).__name__, "carried": len(carried)}
            continue
        mapped, none = mapper.map(cands)
        pool.update({e["id"]: {**e, "fetched_at": day} for e in mapped})
        status[name] = {"status": "ok", "fetched": len(cands), "none": none, "mapped": len(mapped)}

    for i in catalog.never_use():
        pool.pop(i, None)
    checked = []
    for e in shortlist(list(pool.values())):
        checked.append(apply_check(e, check_link(client, e["url"]), prev.get(e["id"]), day))
        time.sleep(1.0 if "nptel.ac.in" in e["url"] else 0.2)  # NPTEL <= 1/s, others <= 5/s
    # Dead links are never served. Ones we knew (seeds, last run's entries) stay in the snapshot
    # marked dead, so an "unknown" check later can't revive them; new ones dead on arrival are dropped.
    checked = [e for e in checked if e["link_status"] != "dead" or e["id"] in prev or e["source"] == "seed"]
    kept = select(checked)

    if "youtube" in sources:
        yt, status["youtube"], searched = youtube_step(prev, kept, mapper, day,
                                                       get_settings().catalog_youtube_budget, searched)
    else:
        yt = [e for e in prev.values() if e["source"] == "youtube" and _fresh(e, day)]
        status["youtube"] = {"status": "skipped", "carried": len(yt)}
    final = select(kept + yt)
    final += [e for e in checked if e["link_status"] == "dead"]
    courses = [e for e in final if e["source"] != "youtube"]
    videos = [e for e in final if e["source"] == "youtube"]

    attempted = [s for s in sources if s in status and status[s]["status"] != "skipped"]
    alive = sum(e["link_status"] == "alive" for e in courses)
    if attempted and all(status[s]["status"] == "failed" for s in attempted):
        print("catalog refresh refused: no source answered (offline?); keeping the previous snapshot")
        return 1
    if alive < FLOOR * prev_alive:
        print(f"catalog refresh refused: {alive} alive courses vs {prev_alive} before (floor {FLOOR:.0%})")
        return 1

    covered = {e["skill_id"] for e in final if e["link_status"] == "alive"}
    meta = {"as_of": day, "threshold": mapper.threshold, "margin": mapper.margin, "sources": status}
    report = change_report(day, prev, final, status, sorted(set(load_taxonomy()) - covered))
    if dry_run:
        print(report)
        return 0
    catalog.CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    _write(catalog.CATALOG_DIR / f"courses_{day}.json", json.dumps({**meta, "courses": courses}, indent=1))
    # always written, even empty: it supersedes older files whose playlists this run found gone
    _write(catalog.CATALOG_DIR / f"youtube_{day}.json",
           json.dumps({**meta, "searched": searched, "courses": videos}, indent=1))
    _write(catalog.CATALOG_DIR / f"changes_{day}.md", report)
    _prune(today)
    print(f"catalog {day}: {alive} courses, {len(videos)} YouTube playlists, "
          f"{len(covered)}/{len(load_taxonomy())} skills covered")
    return 0


def change_report(day, prev, final, status, without) -> str:
    """Course changes, by title and URL. YouTube appears only as counts (in Sources):
    this file is kept longer than YouTube API data may be."""
    is_alive = lambda e: e.get("link_status") == "alive"
    courses = lambda rows: [e for e in rows if e["source"] != "youtube"]
    new = {e["id"]: e for e in final}
    was = {i for i, e in prev.items() if is_alive(e)}
    added = [e for e in courses(final) if is_alive(e) and e["id"] not in was]
    removed = [prev[i] for i in sorted(was) if prev[i]["source"] != "youtube" and not is_alive(new.get(i, {}))]
    dead = [e for e in courses(final) if e["link_status"] == "dead"]
    unverified = [e for e in final if e["source"] == "seed" and e.get("unknown_runs", 0) >= UNKNOWN_RUNS_TO_REPORT]
    line = lambda e: f"- [{e['skill_id']}] {e['title']} ({e['source']}) {e['url']}"
    parts = [f"# Course catalog changes, {day}", "",
             f"## Skills without a course ({len(without)})", *[f"- {s}" for s in without], "",
             "## Sources", *[f"- {k}: {json.dumps(v)}" for k, v in status.items()], "",
             f"## Added ({len(added)})", *map(line, added), "",
             f"## Removed ({len(removed)})",
             *[line(e) + (" — dead link" if new.get(e["id"], {}).get("link_status") == "dead"
                          else " — outranked or no longer listed") for e in removed], "",
             f"## Dead links kept out of the catalog ({len(dead)})", *map(line, dead), "",
             f"## Could not verify ({len(unverified)})", *map(line, unverified), ""]
    return "\n".join(parts)


def refresh_in_background():
    """At start-up: refresh when the newest snapshot is a week old. Never blocks start-up;
    the new snapshot is used from the next start."""
    if not get_settings().catalog_auto_refresh or not catalog.stale():
        return

    def run():
        try:
            refresh()
        except Exception:
            log.exception("background catalog refresh failed; keeping the current catalog")
    threading.Thread(target=run, daemon=True, name="catalog-refresh").start()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", nargs="+", choices=SOURCES, default=list(SOURCES))
    ap.add_argument("--dry-run", action="store_true", help="print the change report, write nothing")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry full URLs
    return refresh(tuple(args.source), args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
