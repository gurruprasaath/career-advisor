"""Skill list growth: propose skills the job postings ask for but the taxonomy lacks.

Nothing joins the list without an author's yes. Monthly routine, from backend/:
    python -m scripts.refresh_snapshot --force     # fresh postings
    python -m app.core.skill_growth                # drafts proposals into data/skill_proposals.json
    (set each proposal's "decision" to "add" or "reject"; edit any drafted field first)
    python -m app.core.skill_growth --apply        # merges the decided ones
    python -m app.core.catalog_refresh             # finds courses for the new skills
then commit the data files.
"""
import json
import re
from datetime import date

from ..config import DATA_DIR
from .catalog_refresh import _write

TAXONOMY = DATA_DIR / "skills_taxonomy.json"
SUBTOPICS = DATA_DIR / "skill_subtopics.json"
PROPOSALS = DATA_DIR / "skill_proposals.json"
LEVELS = ["beginner", "intermediate", "advanced"]
KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path, data: dict):
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

# ---- apply ----

def problems(skill: dict, subs: dict, taxonomy: list[dict]) -> list[str]:
    """Why this entry can't join the list; the same rules as tests/test_subtopics_data.py
    and tests/test_taxonomy_aliases.py, so an accepted entry never fails CI."""
    out = []
    if set(skill) != {"id", "name", "aliases", "category", "prerequisites"}:
        return [f"skill keys must be id, name, aliases, category, prerequisites (got {sorted(skill)})"]
    sid = skill["id"]
    known = {s["id"] for s in taxonomy}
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
            p["problems"] = problems(p["skill"], p["subtopics"], tax["skills"])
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
