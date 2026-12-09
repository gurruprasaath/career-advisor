"""Skill list growth: propose skills the job postings ask for but the taxonomy lacks.

Nothing joins the list without an author's yes. Monthly routine, from backend/:
    python -m scripts.refresh_snapshot --force     # fresh postings
    python -m app.core.skill_growth                # drafts proposals into data/skill_proposals.json
    (set each proposal's "decision" to "add" or "reject"; edit any drafted field first)
    python -m app.core.skill_growth --apply        # merges the decided ones
    python -m app.core.catalog_refresh             # finds courses for the new skills
then commit the data files.
"""
import argparse
import json
import logging
import re
import sys
from datetime import date
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from ..config import DATA_DIR
from .catalog_refresh import _write, check_link
from .llm import LLMUnavailable, chat_json
from .taxonomy import match_mention

log = logging.getLogger(__name__)

TAXONOMY = DATA_DIR / "skills_taxonomy.json"
SUBTOPICS = DATA_DIR / "skill_subtopics.json"
PROPOSALS = DATA_DIR / "skill_proposals.json"
LEVELS = ["beginner", "intermediate", "advanced"]
KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
KEEP_SHARE = 0.05      # in at least one role's postings
MAX_PROPOSALS = 15     # per run, so a review takes minutes
# match_mention confidence at which the list already covers a term. Measured 2026-12-09: near-duplicates
# score 0.31-0.50 ("model evaluation", "ETL/ELT", "Data Warehouse"), new tools under 0.28 (Angular 0.02).
MATCH_FLOOR = 0.3
JOB_TITLE = re.compile(r"\b(engineer|developer|analyst|scientist|architect|manager|lead)s?$", re.IGNORECASE)
LLM_BATCH = 10
NAMED_BATCH = 20       # terms per named-technology check; 60 at once dropped real tools
DESC_CHARS = 1000


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path, data: dict):
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

# ---- apply ----

def problems(skill: dict, subs: dict, taxonomy: list[dict], subtopics: dict) -> list[str]:
    """Why this entry can't join the list; the same rules as tests/test_subtopics_data.py
    and tests/test_taxonomy_aliases.py, so an accepted entry never fails CI."""
    out = []
    if set(skill) != {"id", "name", "aliases", "category", "prerequisites"}:
        return [f"skill keys must be id, name, aliases, category, prerequisites (got {sorted(skill)})"]
    sid = skill["id"]
    known = {s["id"] for s in taxonomy}
    if not all(isinstance(k, str) and k.strip() for k in (skill["name"], *skill["aliases"])):
        out.append("name and aliases must be non-empty")  # a blank alias would match every posting
    if not KEBAB.fullmatch(sid):
        out.append(f"id {sid!r} must be kebab-case")
    owned = {k.lower() for s in taxonomy for k in (s["id"], s["name"], *s["aliases"])}
    clash = {k.lower() for k in (sid, skill["name"], *skill["aliases"])} & owned
    if clash:
        out.append(f"already used by another skill: {', '.join(sorted(clash))}")
    if skill["category"] not in {s["category"] for s in taxonomy}:
        out.append(f"unknown category {skill['category']!r}")
    out += [f"prerequisite {p!r} is not in the list: add it first, or in an earlier run"
            for p in skill["prerequisites"] if p not in known]
    if set(subs) != {"roadmap_url", "references", "subtopics"} or subs.get("references") != []:
        return out + ["subtopics must be {roadmap_url, references: [], subtopics}"]
    topics = subs["subtopics"]
    if not 4 <= len(topics) <= 8:
        out.append(f"needs 4 to 8 sub-topics (has {len(topics)})")
    ranks = [LEVELS.index(t.get("level")) if t.get("level") in LEVELS else -1 for t in topics]
    if -1 in ranks or ranks != sorted(ranks) or 0 not in ranks or max(ranks, default=0) < 1:
        out.append("sub-topic levels must never go down, with a beginner one and a harder one")
    ids = [t.get("id", "") for t in topics]
    if len(set(ids)) != len(ids) or any(
            set(t) != {"id", "name", "level"} or not t["name"].strip()
            or not KEBAB.fullmatch(t["id"]) or not t["id"].startswith(sid + "-") for t in topics):
        out.append(f"each sub-topic needs a unique kebab-case id starting with {sid}-, a name and a level")
    taken = {t["id"] for e in subtopics.values() for t in e["subtopics"]} & set(ids)
    if taken:
        out.append(f"sub-topic ids already used by another skill: {', '.join(sorted(taken))}")
    url = subs["roadmap_url"]
    if url and not url.startswith("https://roadmap.sh/"):
        out.append("roadmap_url must be empty or a https://roadmap.sh/ link")
    return out


def apply(today: date | None = None) -> int:
    """Merge proposals marked "add", remember ones marked "reject", keep the rest."""
    day = (today or date.today()).isoformat()
    props, tax, subs = _load(PROPOSALS), _load(TAXONOMY), _load(SUBTOPICS)
    before = json.dumps(props)
    keep, added, rejected, refused = [], [], [], []
    for p in props["proposals"]:
        decision = p.get("decision", "")
        if decision == "add":
            p["problems"] = problems(p["skill"], p["subtopics"], tax["skills"], subs["skills"])
            if not p["problems"]:
                tax["skills"].append(p["skill"])
                subs["skills"][p["skill"]["id"]] = p["subtopics"]
                props["added"].append({"id": p["skill"]["id"], "date": day, "evidence": p["evidence"]})
                added.append(p["skill"]["id"])
                continue
            refused.append(f"{p['skill'].get('id')}: {'; '.join(p['problems'])}")
        elif decision == "reject":
            s = p["skill"]
            props["rejected"] = sorted({*props["rejected"], p["term"].lower(), s["id"].lower(),
                                        s["name"].lower(), *(a.lower() for a in s["aliases"])})
            rejected.append(p["term"])
            continue
        keep.append(p)
    props["proposals"] = keep
    if json.dumps(props) != before:  # also saves newly found problems for the author to read
        if added:
            _dump(TAXONOMY, tax)
            _dump(SUBTOPICS, subs)
        _dump(PROPOSALS, props)
    print(f"added {len(added)}: {', '.join(added) or '-'}")
    print(f"rejected {len(rejected)}: {', '.join(rejected) or '-'}")
    for r in refused:
        print(f"refused {r}")
    print(f"waiting: {sum(not p.get('decision') for p in keep)}")
    return 0

# ---- propose ----

EXTRACT_PROMPT = """From the job descriptions below, list every distinct technology, tool, framework, platform, programming language or technical methodology that is named (e.g. "Snowflake", "Power BI", "Jenkins"). Use the name as written. No soft skills, no job titles.

{descriptions}

Return ONLY JSON: {{"terms": ["...", "..."]}}"""

DRAFT_PROMPT = """You are adding "{term}" to a skill taxonomy for students preparing for tech jobs.

Existing categories: {categories}
Existing skill ids (prerequisites must come from this list): {ids}

Return JSON with:
- name: the usual name of the skill
- aliases: 1-4 other names, spellings or abbreviations employers use (e.g. for "Node.js": "nodejs", "node"), not the name itself
- category: one of the existing categories
- prerequisites: 0-3 existing skill ids a learner should know first
- subtopics: 5-7 topics of this skill itself (not of its prerequisites), each with name and level (beginner, intermediate or advanced), easiest first; at least one beginner and one harder topic"""


class Terms(BaseModel):
    terms: list[str] = []


class Split(BaseModel):
    named: list[str] = []
    generic: list[str] = []


NAMED_PROMPT = """Sort each of these job-posting terms into one of two lists.
"named": a specific named technology that can be learned as a skill: a product, cloud service, library, framework, platform, tool, programming language, protocol or standard (e.g. "Redis", "Datadog", "Hugging Face", "AWS Glue", "OAuth", "LlamaIndex").
"generic": a general concept, activity, method, job title, team, industry or place (e.g. "cloud", "APIs", "datasets", "alerting", "ML Engineer", "Healthcare").
Every term goes in exactly one list, copied exactly as given.

Terms: {terms}"""


class Topic(BaseModel):
    name: str
    level: Literal["beginner", "intermediate", "advanced"]


class Draft(BaseModel):
    name: str
    aliases: list[str] = []
    category: str
    prerequisites: list[str] = []
    subtopics: list[Topic] = Field(min_length=4)


def normalize(term: str) -> str:
    """'Python (computer programming)' -> 'Python'; Unicode hyphens and NBSP to ASCII."""
    term = re.sub(r"[\u2010-\u2015\u2212]", "-", term)
    term = re.sub(r"[\u00a0\u202f]", " ", term)
    return re.sub(r"\s*\(.*?\)", "", term).strip()


def _pattern(term: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)


def share(term: str, descriptions: list[str]) -> float:
    """Fraction of descriptions mentioning term as a whole word (case-insensitive)."""
    if not descriptions:
        return 0.0
    pattern = _pattern(term)
    return sum(1 for d in descriptions if pattern.search(d)) / len(descriptions)


def llm_terms(descriptions: list[str]) -> list[str]:
    terms: list[str] = []
    for i in range(0, len(descriptions), LLM_BATCH):
        batch = "\n---\n".join(d[:DESC_CHARS] for d in descriptions[i:i + LLM_BATCH])
        try:
            terms += chat_json(EXTRACT_PROMPT.format(descriptions=batch), Terms).terms
        except ValueError as e:  # one batch with no valid JSON: keep going (LLMUnavailable aborts)
            log.warning("LLM batch failed: %s", e)
    return terms


def named_only(terms: list[str]) -> set[str]:
    """The terms the LLM calls specific named technologies. Ranking by share alone proposed only
    umbrella words ("AI", "Cloud", "Security"); a term the LLM leaves unsorted is dropped."""
    named: set[str] = set()
    for i in range(0, len(terms), NAMED_BATCH):
        chunk = terms[i:i + NAMED_BATCH]
        try:
            named |= set(chat_json(NAMED_PROMPT.format(terms=json.dumps(chunk)), Split).named) & set(chunk)
        except ValueError as e:
            log.warning("named-technology check failed for a batch: %s", e)
    return named


def draft(term: str, known_ids: set[str], client) -> tuple[dict, dict]:
    """(taxonomy entry, sub-topics entry) drafted by the LLM and tidied to the file rules."""
    tax = _load(TAXONOMY)["skills"]
    d = chat_json(DRAFT_PROMPT.format(term=term, categories=", ".join(sorted({s["category"] for s in tax})),
                                      ids=", ".join(sorted(known_ids))), Draft)
    sid = slug(d.name)
    aliases = list(dict.fromkeys(a.strip() for a in d.aliases
                                 if a.strip() and a.strip().lower() not in {d.name.lower(), sid}))
    topics, seen = [], set()
    for t in sorted(d.subtopics, key=lambda t: LEVELS.index(t.level))[:8]:
        tid = base = f"{sid}-{slug(t.name)}"
        n = 2
        while tid in seen:
            tid, n = f"{base}-{n}", n + 1
        seen.add(tid)
        topics.append({"id": tid, "name": t.name.strip(), "level": t.level})
    url = f"https://roadmap.sh/{sid}"  # roadmap.sh slugs are the skill name (angular, docker, redis)
    if check_link(client, url) != "alive":
        url = ""
    skill = {"id": sid, "name": d.name.strip(), "aliases": aliases, "category": d.category,
             "prerequisites": [p for p in dict.fromkeys(d.prerequisites) if p in known_ids and p != sid]}
    return skill, {"roadmap_url": url, "references": [], "subtopics": topics}


def propose(postings: dict[str, list[dict]] | None = None, client=None) -> int:
    """Append drafted proposals for terms the postings ask for and the list lacks."""
    if postings is None:
        from ..providers.snapshot import SnapshotJobProvider
        provider = SnapshotJobProvider()
        postings = {r: provider.fetch(r, limit=0) for r in provider.available_roles()}
    client = client or httpx.Client()
    data = _load(PROPOSALS)
    names = lambda s: {k.lower() for k in (s["id"], s["name"], *s["aliases"])}
    skip = set(data["rejected"]) | {k for p in data["proposals"] for k in names(p["skill"]) | {p["term"].lower()}}
    try:
        terms = {}
        for role, posts in postings.items():
            for t in llm_terms([p["description"] for p in posts]):
                t = normalize(t)
                if len(t) >= 2:
                    terms.setdefault(t.lower(), t)
        cands = []
        for low, term in terms.items():
            # all-lowercase terms were generic in the first live run (logs, alerting, runbooks, datasets)
            if low in skip or term == low or JOB_TITLE.search(term):
                continue
            hit = match_mention(term)
            if hit and hit[1] >= MATCH_FLOOR:
                continue
            pattern = _pattern(term)
            hits = {r: [p["id"] for p in posts if pattern.search(p["description"])] for r, posts in postings.items()}
            per_role = {r: round(len(ids) / len(postings[r]), 3) for r, ids in hits.items() if ids}
            if max(per_role.values(), default=0) >= KEEP_SHARE:
                best = max(per_role, key=per_role.get)
                cands.append((term, per_role, hits[best][:5]))
        names_ = [c[0] for c in cands]
        named = named_only(names_) & named_only(names_[::-1])  # generic words pass in one batching only
        cands = sorted((c for c in cands if c[0] in named), key=lambda c: (-max(c[1].values()), c[0].lower()))
        if len(cands) > MAX_PROPOSALS:
            log.info("%d candidates over the cap dropped: %s", len(cands) - MAX_PROPOSALS,
                     ", ".join(c[0] for c in cands[MAX_PROPOSALS:]))
        tax, subtopics = _load(TAXONOMY)["skills"], _load(SUBTOPICS)["skills"]
        known = {s["id"] for s in tax}
        new = []
        for term, per_role, ids in cands[:MAX_PROPOSALS]:
            try:
                skill, subs = draft(term, known, client)
            except ValueError as e:
                log.warning("could not draft %s: %s", term, e)
                continue
            found = problems(skill, subs, tax, subtopics)
            if names(skill) & skip or any(f.startswith("already used by another skill") for f in found):
                log.info("skipped %s: drafts to %s, already listed, proposed or rejected", term, skill["id"])
                continue
            skip |= names(skill)
            new.append({"term": term, "decision": "", "evidence": {"share": per_role, "postings": ids},
                        "skill": skill, "subtopics": subs, "problems": found})
    except LLMUnavailable as e:
        print(f"skill growth stopped, nothing written: {e}")
        return 1
    data["proposals"] += new
    _dump(PROPOSALS, data)
    print(f"{len(new)} new proposals in {PROPOSALS.name}; {len(data['proposals'])} waiting for a decision")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Propose (default) or --apply skill list growth.")
    ap.add_argument("--apply", action="store_true", help="merge proposals marked add, remember rejects")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return apply() if args.apply else propose()


if __name__ == "__main__":
    sys.exit(main())
