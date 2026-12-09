import json
import shutil

import pytest

from app.config import DATA_DIR
from app.core import skill_growth as sg


@pytest.fixture
def tmp_data(tmp_path, monkeypatch):
    for name, attr in [("skills_taxonomy.json", "TAXONOMY"), ("skill_subtopics.json", "SUBTOPICS")]:
        shutil.copy(DATA_DIR / name, tmp_path / name)
        monkeypatch.setattr(sg, attr, tmp_path / name)
    monkeypatch.setattr(sg, "PROPOSALS", tmp_path / "skill_proposals.json")
    return tmp_path


def proposal(sid, prereqs=(), decision="add", subs=None, **skill_overrides):
    levels = subs or ["beginner", "beginner", "intermediate", "advanced"]
    return {"term": sid, "decision": decision, "problems": [],
            "evidence": {"share": {"DevOps Engineer": 0.2}, "postings": ["p1"]},
            "skill": {"id": sid, "name": sid.title(), "aliases": [f"{sid}-tool"], "category": "devops-cloud",
                      "prerequisites": list(prereqs), **skill_overrides},
            "subtopics": {"roadmap_url": "", "references": [],
                          "subtopics": [{"id": f"{sid}-topic-{i}", "name": f"Topic {i}", "level": lv}
                                        for i, lv in enumerate(levels)]}}


def write(props, rejected=()):
    sg.PROPOSALS.write_text(json.dumps({"rejected": list(rejected), "added": [], "proposals": props}),
                            encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_apply_adds_valid_proposal(tmp_data):
    write([proposal("zzdbt", prereqs=["sql"])])
    assert sg.apply() == 0
    assert "zzdbt" in {s["id"] for s in read(sg.TAXONOMY)["skills"]}
    assert read(sg.SUBTOPICS)["skills"]["zzdbt"]["references"] == []
    p = read(sg.PROPOSALS)
    assert p["added"][0]["id"] == "zzdbt" and p["proposals"] == []


@pytest.mark.parametrize("bad", [
    proposal("zzbad", prereqs=["nonexistent"]),
    proposal("zzbad", aliases=["python3"]),
    proposal("zzbad", subs=["intermediate", "beginner", "beginner", "advanced"]),
    proposal("zzbad", extra="x"),
    proposal("zzbad", category="cooking"),
    proposal("zzbad", subs=["beginner", "intermediate", "advanced"]),
])
def test_apply_refuses_bad_entries(tmp_data, bad):
    before = sg.TAXONOMY.read_bytes()
    write([bad])
    sg.apply()
    left = read(sg.PROPOSALS)["proposals"]
    assert len(left) == 1 and left[0]["problems"]
    assert sg.TAXONOMY.read_bytes() == before


def test_apply_refuses_bad_subtopic_id_and_roadmap(tmp_data):
    p = proposal("zzbad")
    p["subtopics"]["subtopics"][0]["id"] = "other-topic"
    q = proposal("zzbad2")
    q["subtopics"]["roadmap_url"] = "https://example.com"
    write([p, q])
    sg.apply()
    assert all(x["problems"] for x in read(sg.PROPOSALS)["proposals"])


def test_apply_reject_remembers_term_name_and_aliases(tmp_data):
    p = proposal("zzit", decision="reject")
    p["term"] = "IT stuff"
    write([p])
    sg.apply()
    data = read(sg.PROPOSALS)
    assert {"it stuff", "zzit", "zzit-tool"} <= set(data["rejected"]) and data["proposals"] == []


def test_apply_same_run_prerequisite_order(tmp_data):
    write([proposal("zza"), proposal("zzb", prereqs=["zza"])])
    sg.apply()
    assert {"zza", "zzb"} <= {s["id"] for s in read(sg.TAXONOMY)["skills"]}


def test_apply_prerequisite_listed_later_is_refused(tmp_data):
    write([proposal("zzb", prereqs=["zza"]), proposal("zza")])
    sg.apply()
    left = read(sg.PROPOSALS)["proposals"]
    assert [p["skill"]["id"] for p in left] == ["zzb"] and "zza" in left[0]["problems"][0]
    assert "zza" in {s["id"] for s in read(sg.TAXONOMY)["skills"]}


def test_apply_twice_is_a_no_op(tmp_data):
    write([proposal("zzdbt"), proposal("zzwait", decision="")])
    sg.apply()
    snap = [p.read_bytes() for p in (sg.TAXONOMY, sg.SUBTOPICS, sg.PROPOSALS)]
    sg.apply()
    assert [p.read_bytes() for p in (sg.TAXONOMY, sg.SUBTOPICS, sg.PROPOSALS)] == snap


def test_apply_bad_json_writes_nothing(tmp_data):
    sg.PROPOSALS.write_text("{", encoding="utf-8")
    before = sg.TAXONOMY.read_bytes()
    with pytest.raises(json.JSONDecodeError):
        sg.apply()
    assert sg.TAXONOMY.read_bytes() == before
