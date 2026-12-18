"""Course catalog refresh + loader, offline: fake embedder, fake sources, fake link checks."""
import json
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from app.config import get_settings
from app.core import catalog, catalog_refresh as cr
from app.core.taxonomy import load_taxonomy

IDS = list(load_taxonomy())
DOCS = {d: sid for sid, d in cr.skill_docs().items()}


def fake_embed(texts):
    """Skill docs and texts containing 'SKILL=<id>' embed one-hot; anything else is flat."""
    out = []
    for t in texts:
        sid = DOCS.get(t) or next((w[6:] for w in t.split() if w.startswith("SKILL=")), None)
        v = np.full(len(IDS), 1.0) if sid not in IDS else np.eye(len(IDS))[IDS.index(sid)]
        out.append(v)
    return out


def mapper():
    return cr.Mapper(embed=fake_embed, threshold=0.5, margin=0.1)


def cand(cid, sid=None, source="mslearn", hints=(), level=None):
    return {"id": f"{source}:{cid}", "source": source, "title": f"Course {cid}", "url": f"https://ex.com/{cid}",
            "provider": "P", "free": True, "level": level, "duration_minutes": None,
            "text": f"Course {cid} SKILL={sid}" if sid else f"Course {cid} cooking pasta", "hints": list(hints)}


# ---- mapping ----

def test_mapping_assigns_matching_skill_and_drops_off_topic():
    kept, none = mapper().map([cand("a", "python"), cand("b")])
    assert [(e["id"], e["skill_id"]) for e in kept] == [("mslearn:a", "python")] and none == 1


def test_hint_narrows_but_never_overrides():
    kept, none = mapper().map([cand("a", "python", hints=["sql"]), cand("b", "sql", hints=["sql", "azure"])])
    assert [e["skill_id"] for e in kept] == ["sql"] and none == 1


def test_margin_rule():
    m = mapper()
    row = np.zeros(len(IDS))
    row[0], row[1] = 0.9, 0.85
    assert m.pick(row) == (None, pytest.approx(0.9))
    assert m.pick(row, margin=0.0)[0] == IDS[0]


def test_candidate_text_skips_microsoft_filler_and_caps_words():
    assert cr.candidate_text("T", "This content is a part of X.") == "T"
    assert cr.candidate_text("T", "<p>" + "w " * 50 + "</p>").split() == ["T"] + ["w"] * 30

# ---- adapters ----

def test_parse_nptel_keeps_cse_rows_once():
    page = ('[["106101182","Software Testing","Prof. A",1,106,0,12,"UG/PG",0,-1,1,0],'
            '["110106002","Digital Marketing","Prof. B",5,110,0,4,"UG",0,0,1,0],'
            '[&quot;106101182&quot;,&quot;Software Testing&quot;,&quot;Prof. A&quot;,1,106,0,12,&quot;UG&quot;,0]]')
    rows = cr.parse_nptel(page)
    assert [(r["id"], r["url"]) for r in rows] == [("nptel:106101182", "https://nptel.ac.in/courses/106101182")]


def test_parse_fcc_skips_language_legacy_and_superseded():
    rows = cr.parse_fcc({"certifications": ["python-v9", "legacy-front-end", "a2-english-for-developers",
                                            "responsive-web-design", "responsive-web-design-v9",
                                            "js-algos", "js-algos-v8"]})
    assert [r["id"] for r in rows] == ["fcc:python-v9", "fcc:responsive-web-design-v9", "fcc:js-algos-v8"]
    assert rows[0]["title"] == "freeCodeCamp: Python"


def test_mslearn_off_taxonomy_and_hints():
    assert cr.off_taxonomy({"products": ["dynamics-365", "m365"]})
    assert not cr.off_taxonomy({"products": ["dynamics-365", "azure"]})
    c = cr._ms_candidate({"uid": "u", "title": "T", "url": "https://learn.microsoft.com/x?WT.mc_id=api",
                          "levels": ["intermediate", "beginner"],
                          "products": ["azure-kubernetes-service", "azure-portal"]})
    assert c["level"] == "beginner" and c["url"].endswith("WT.mc_id=api")
    assert set(c["hints"]) == {"kubernetes", "azure"}

# ---- link status ----

def test_apply_check_rules():
    seed, new = cand("s", source="seed"), cand("n")
    assert cr.apply_check(seed, "unknown", None, "d")["link_status"] == "alive"   # seeds were hand-checked
    assert cr.apply_check(new, "unknown", None, "d")["link_status"] == "unknown"  # new links must prove themselves
    was_alive = {"link_status": "alive", "checked_at": "old"}
    assert cr.apply_check(new, "unknown", was_alive, "d")["link_status"] == "alive"
    once = cr.apply_check(new, "dead", None, "d")
    assert once["dead_runs"] == 1 and cr.apply_check(new, "dead", once, "d")["dead_runs"] == 2
    assert cr.apply_check(new, "alive", once, "d")["dead_runs"] == 0


def test_check_link_soft_404_and_redirect_home():
    def client(status, title="", final=None):
        r = MagicMock(status_code=status, text=f"<title>{title}</title>")
        r.url = final or "https://ex.com/course"
        return MagicMock(get=MagicMock(return_value=r))
    assert cr.check_link(client(200, "Python course"), "https://ex.com/course") == "alive"
    assert cr.check_link(client(200, "Page not found"), "https://ex.com/course") == "dead"
    assert cr.check_link(client(200, "Home", "https://ex.com/"), "https://ex.com/course") == "dead"
    assert cr.check_link(client(404), "https://ex.com/course") == "dead"
    assert cr.check_link(client(403), "https://ex.com/course") == "unknown"

# ---- selection ----

def test_select_seed_first_source_cap_and_total_cap():
    es = [{**cand(f"m{i}", source="mslearn"), "skill_id": "python", "score": 0.9 - i / 100, "link_status": "alive"}
          for i in range(6)]
    es += [{**cand(f"n{i}", source="nptel"), "skill_id": "python", "score": 0.5, "link_status": "alive"}
           for i in range(6)]
    es += [{**cand(f"f{i}", source="fcc"), "skill_id": "python", "score": 0.4, "link_status": "alive"}
           for i in range(6)]
    es += [{**cand("s", source="seed"), "skill_id": "python", "score": 1.0, "link_status": "alive"},
           {**cand("d", source="seed"), "skill_id": "python", "score": 1.0, "link_status": "dead"}]
    out = cr.select(es)
    assert out[0]["id"] == "seed:s" and len(out) == cr.PER_SKILL
    assert sum(e["source"] == "mslearn" for e in out) == 3 and "seed:d" not in [e["id"] for e in out]

# ---- the run, end to end ----

@pytest.fixture
def tmp_catalog(tmp_path, monkeypatch):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"courses": [
        {"id": "course-1", "skill_id": "python", "title": "Py", "provider": "X", "url": "https://ex.com/s1", "free": True},
        {"id": "course-2", "skill_id": "sql", "title": "SQL", "provider": "X", "url": "https://ex.com/s2", "free": True},
    ]}), encoding="utf-8")
    monkeypatch.setattr(catalog, "CATALOG_DIR", tmp_path / "catalog")
    monkeypatch.setattr(catalog, "SEED", seed)
    monkeypatch.setattr(cr.time, "sleep", lambda s: None)
    return tmp_path


def run(fetchers, links=None, today=date(2026, 12, 14)):
    with patch.dict(cr.FETCHERS, fetchers, clear=True), \
         patch.object(cr, "check_link", lambda c, url: (links or {}).get(url, "alive")):
        rc = cr.refresh(sources=tuple(fetchers), client=MagicMock(), mapper=mapper(), today=today)
    catalog.serving.cache_clear()  # as if the app restarted
    return rc


def test_refresh_writes_snapshot_and_loader_serves_it(tmp_catalog):
    assert run({"mslearn": lambda c: [cand("a", "python"), cand("b")]}) == 0
    snap = json.loads((catalog.CATALOG_DIR / "courses_2026-12-14.json").read_text(encoding="utf-8"))
    assert {e["id"] for e in snap["courses"]} == {"course-1", "course-2", "mslearn:a"}
    assert snap["sources"]["mslearn"] == {"status": "ok", "fetched": 2, "none": 1, "mapped": 1}
    report = (catalog.CATALOG_DIR / "changes_2026-12-14.md").read_text(encoding="utf-8")
    assert "## Added (3)" in report and "Course a" in report  # first run: everything is new
    assert catalog.active_files()[0].name == "courses_2026-12-14.json"
    assert {e["id"] for e in catalog.load()} == {"course-1", "course-2", "mslearn:a"}


def test_failed_source_carries_last_run_forward(tmp_catalog):
    run({"mslearn": lambda c: [cand("a", "python")]})
    def down(c):
        raise ConnectionError
    assert run({"mslearn": down, "nptel": lambda c: [cand("z", "sql", source="nptel")]},
               today=date(2026, 12, 21)) == 0
    snap = json.loads((catalog.CATALOG_DIR / "courses_2026-12-21.json").read_text(encoding="utf-8"))
    assert {"mslearn:a", "nptel:z"} <= {e["id"] for e in snap["courses"]}
    assert snap["sources"]["mslearn"]["status"] == "failed"


def test_all_sources_down_refuses_to_write(tmp_catalog):
    def down(c):
        raise ConnectionError
    assert run({"mslearn": down}) == 1
    assert not catalog.CATALOG_DIR.exists()


def test_floor_refuses_a_big_shrink(tmp_catalog):
    run({"mslearn": lambda c: [cand(str(i), "python") for i in range(3)]
         + [cand(f"q{i}", "sql") for i in range(3)]})
    dead = {f"https://ex.com/{i}": "dead" for i in ["0", "1", "2", "q0", "q1", "q2", "s1"]}
    assert run({"mslearn": lambda c: []}, links=dead, today=date(2026, 12, 21)) == 1
    assert not (catalog.CATALOG_DIR / "courses_2026-12-21.json").exists()


def test_dead_links_stay_dead_and_out_of_added(tmp_catalog):
    five = lambda c: [cand(x, "python" if x in "abc" else "sql") for x in "abcde"]  # one loss stays above the floor
    run({"mslearn": five}, {"https://ex.com/s1": "dead"})
    report = (catalog.CATALOG_DIR / "changes_2026-12-14.md").read_text(encoding="utf-8")
    assert "Py (seed)" not in report.split("## Added")[1].split("##")[0]  # a dead seed is not "added"
    assert run({"mslearn": five}, {"https://ex.com/a": "dead", "https://ex.com/s1": "unknown"},
               date(2026, 12, 21)) == 0
    served = {e["id"] for e in catalog.load()}
    assert "mslearn:a" not in served and "course-1" not in served  # an unknown check can't revive a dead seed
    snap = {e["id"]: e for e in catalog.read(catalog.dated("courses")[0])}
    assert snap["mslearn:a"]["link_status"] == "dead"  # remembered while the source still lists it
    report = (catalog.CATALOG_DIR / "changes_2026-12-21.md").read_text(encoding="utf-8")
    assert "Course a (mslearn) https://ex.com/a — dead link" in report
    run({"mslearn": lambda c: [cand(x, "python" if x in "bc" else "sql") for x in "bcde"]}, today=date(2026, 12, 28))
    assert "mslearn:a" not in {e["id"] for e in catalog.read(catalog.dated("courses")[0])}  # delisted: gone


def test_youtube_data_never_outlives_30_days(tmp_catalog):
    d = catalog.CATALOG_DIR
    d.mkdir()
    yt = lambda day, fetched: (d / f"youtube_{day}.json").write_text(json.dumps({"courses": [
        {"id": "youtube:p", "skill_id": "sql", "title": "t", "provider": "p", "url": "u", "free": True,
         "source": "youtube", "link_status": "alive", "fetched_at": fetched}]}), encoding="utf-8")
    yt("2026-12-10", "2026-11-01")  # carried forward by a run that could not re-check it
    assert run({"mslearn": lambda c: [cand("a", "python")]}) == 0  # youtube skipped
    assert json.loads((d / "youtube_2026-12-14.json").read_text(encoding="utf-8"))["courses"] == []
    assert [p.name for p in catalog.dated("youtube")] == ["youtube_2026-12-14.json"]  # old file pruned

# ---- loader ----

def test_loader_pin_seed_fallback_and_youtube_age(tmp_catalog, monkeypatch):
    assert catalog.active_files() == (catalog.SEED, None) and catalog.stale()
    d = catalog.CATALOG_DIR
    d.mkdir()
    today = date.today()
    for day in (today - timedelta(days=14), today):
        (d / f"courses_{day}.json").write_text(json.dumps({"courses": [
            {"id": f"c-{day}", "skill_id": "python", "title": "t", "provider": "p", "url": "u",
             "free": True, "source": "mslearn", "link_status": "alive"}]}), encoding="utf-8")
    old, fresh = today - timedelta(days=31), today - timedelta(days=2)
    (d / f"youtube_{old}.json").write_text(json.dumps({"courses": []}), encoding="utf-8")
    (d / f"youtube_{fresh}.json").write_text(json.dumps({"courses": [
        {"id": "youtube:x", "skill_id": "sql", "title": "t", "provider": "p", "url": "u", "free": True,
         "source": "youtube", "link_status": "alive", "fetched_at": fresh.isoformat()},
        {"id": "youtube:y", "skill_id": "sql", "title": "t", "provider": "p", "url": "u", "free": True,
         "source": "youtube", "link_status": "alive", "fetched_at": old.isoformat()}]}), encoding="utf-8")
    assert {e["id"] for e in catalog.load()} == {f"c-{today}", "youtube:x"} and not catalog.stale()
    monkeypatch.setattr(get_settings(), "catalog_pin", str(today - timedelta(days=14)))
    assert catalog.active_files()[0].name == f"courses_{today - timedelta(days=14)}.json"
    catalog.serving.cache_clear()
    assert catalog.info()["pinned"] is True
    monkeypatch.setattr(get_settings(), "catalog_pin", "1999-01-01")  # missing pin: newest, not a crash
    assert catalog.active_files()[0].name == f"courses_{today}.json"

# ---- verifier ----

def test_verifier_flags_youtube_url_not_in_catalog_and_missing_resources():
    from app.core.plan_rules import check_plan
    from app.schemas import GapReport, LearningPath, PathResource, PathStep, StudentProfile
    yt = PathResource(course_id="youtube:zzz", title="v", provider="YouTube", url="https://www.youtube.com/watch?v=zzz")
    steps = [PathStep(order=1, skill_id="python", skill_name="Python", objective="o", estimated_weeks=2.0, resources=[yt]),
             PathStep(order=2, skill_id="sql", skill_name="SQL", objective="o", estimated_weeks=2.0)]
    coll = MagicMock()
    coll.get.return_value = {"ids": ["course-2"], "metadatas": [{"skill_id": "sql"}]}
    with patch("app.core.plan_rules.courses_collection", return_value=coll), \
         patch("app.core.catalog.dead_ids", return_value=set()):
        issues = check_plan(LearningPath(target_role="R", steps=steps, total_weeks=4.0),
                            GapReport(target_role="R"), StudentProfile(hours_per_week=10, target_role="R"))
    assert [(i.kind, i.skill_id, i.ref) for i in issues
            if i.kind in ("off_catalog", "no_resources")] == [
        ("off_catalog", "python", "youtube:zzz"), ("no_resources", "sql", None)]


def test_never_use_list_drops_a_course_from_refresh_and_loader(tmp_catalog, monkeypatch):
    banned = tmp_catalog / "never.json"
    banned.write_text(json.dumps({"_comment": "x", "mslearn:a": "wrong skill"}), encoding="utf-8")
    monkeypatch.setattr(catalog, "NEVER_USE", banned)
    assert run({"mslearn": lambda c: [cand("a", "python"), cand("b", "python")]}) == 0
    snap = {e["id"] for e in catalog.read(catalog.dated("courses")[0])}
    assert "mslearn:a" not in snap and "mslearn:b" in snap
    banned.write_text(json.dumps({"mslearn:b": "wrong skill"}), encoding="utf-8")
    assert "mslearn:b" not in {e["id"] for e in catalog.load()}  # takes effect without a refresh


def test_dead_ids_lists_dead_rows_of_both_served_files(tmp_catalog):
    catalog.CATALOG_DIR.mkdir()
    today = date.today().isoformat()
    (catalog.CATALOG_DIR / f"courses_{today}.json").write_text(json.dumps({"courses": [
        {"id": "c-dead", "link_status": "dead"}, {"id": "c-ok", "link_status": "alive"}]}), encoding="utf-8")
    (catalog.CATALOG_DIR / f"youtube_{today}.json").write_text(json.dumps({"courses": [
        {"id": "y-dead", "link_status": "dead", "fetched_at": today}, {"id": "y-ok", "fetched_at": today}]}),
        encoding="utf-8")
    catalog.serving.cache_clear()
    try:
        assert catalog.dead_ids() == {"c-dead", "y-dead"}
    finally:
        catalog.serving.cache_clear()
