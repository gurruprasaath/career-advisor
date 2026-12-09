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
    proposal("zzbad", aliases=["  "]),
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

# ---- propose ----

from app.core.llm import LLMUnavailable  # noqa: E402

def postings(n_with=4, n=20, term="Zzflow"):
    return {"Data Engineer": [{"id": f"p{i}", "description": f"We use {term} daily" if i < n_with else "SQL only"}
                              for i in range(n)]}


@pytest.fixture
def fake_llm(tmp_data, monkeypatch):
    write([], rejected=["it"])
    monkeypatch.setattr(sg, "match_mention", lambda t: ("python", 1.0) if t.lower() == "python" else None)
    monkeypatch.setattr(sg, "check_link", lambda client, url: "dead")
    monkeypatch.setattr(sg, "named_only", lambda terms: set(terms))
    monkeypatch.setattr(sg, "chat_json", lambda prompt, schema: schema(
        name="Zzflow", aliases=["zz flow", "zzflow"], category="data-engineering",
        prerequisites=["Python"],  # prerequisite call answers with skill names
        subtopics=[{"name": n, "level": lv} for n, lv in [
            ("Models", "beginner"), ("Tests & docs", "intermediate"), ("Models", "beginner"),
            ("Incremental models", "advanced")]]))
    return monkeypatch


def test_propose_filters_known_rejected_rare_and_waiting(fake_llm):
    fake_llm.setattr(sg, "llm_terms", lambda descs: ["Python", "Zzflow", "Airbyte", "IT"])
    assert sg.propose(postings(), client=object()) == 0
    props = read(sg.PROPOSALS)["proposals"]
    assert [p["term"] for p in props] == ["Zzflow"]
    assert props[0]["evidence"] == {"share": {"Data Engineer": 0.2}, "postings": ["p0", "p1", "p2", "p3"]}
    assert props[0]["decision"] == ""
    sg.propose(postings(), client=object())
    assert len(read(sg.PROPOSALS)["proposals"]) == 1  # already waiting: not proposed twice


def test_draft_cleans_llm_output(fake_llm):
    skill, subs = sg.draft("zzflow", {"python", "sql"}, client=object(), variants=["Zz Flow"])
    assert skill["id"] == "zzflow" and skill["prerequisites"] == ["python"] and skill["aliases"] == ["Zz Flow"]
    ids = [t["id"] for t in subs["subtopics"]]
    assert len(set(ids)) == len(ids) and all(i.startswith("zzflow-") for i in ids)
    assert [t["level"] for t in subs["subtopics"]] == ["beginner", "beginner", "intermediate", "advanced"]
    assert subs["roadmap_url"] == ""
    fake_llm.setattr(sg, "check_link", lambda client, url: "alive")
    assert sg.draft("zzflow", set(), client=object())[1]["roadmap_url"] == "https://roadmap.sh/zzflow"
    assert sg.problems(skill, subs, read(sg.TAXONOMY)["skills"], read(sg.SUBTOPICS)["skills"]) == []


def test_propose_cap_keeps_highest_share(fake_llm):
    terms = [f"Tool{i}" for i in range(20)]
    posts = {"Data Engineer": [{"id": f"p{i}", "description": " ".join(terms[:i + 1])} for i in range(20)]}
    fake_llm.setattr(sg, "llm_terms", lambda descs: terms)
    fake_llm.setattr(sg, "draft", lambda term, known, client, variants=(): (
        {"id": term, "name": term, "aliases": [], "category": "devops-cloud", "prerequisites": []},
        {"roadmap_url": "", "references": [], "subtopics": []}))
    sg.propose(posts, client=object())
    kept = [p["term"] for p in read(sg.PROPOSALS)["proposals"]]
    assert len(kept) == sg.MAX_PROPOSALS and set(kept) == set(terms[:15])  # Tool0 is in every posting


def test_propose_llm_down_writes_nothing(fake_llm):
    def down(descs):
        raise LLMUnavailable("ollama is not running")
    fake_llm.setattr(sg, "llm_terms", down)
    before = sg.PROPOSALS.read_bytes()
    assert sg.propose(postings(), client=object()) == 1
    assert sg.PROPOSALS.read_bytes() == before


def test_apply_refuses_subtopic_id_owned_by_another_skill(tmp_data):
    p = proposal("spring", aliases=[])
    p["subtopics"]["subtopics"][0]["id"] = read(sg.SUBTOPICS)["skills"]["spring-boot"]["subtopics"][0]["id"]
    write([p])
    sg.apply()
    assert "already used by another skill" in read(sg.PROPOSALS)["proposals"][0]["problems"][-1]


def test_propose_skips_other_spellings_of_one_skill(fake_llm):
    fake_llm.setattr(sg, "llm_terms", lambda descs: ["Zzflow", "Zz Flow"])
    posts = {"Data Engineer": [{"id": f"p{i}", "description": "Zzflow and Zz Flow"} for i in range(20)]}
    sg.propose(posts, client=object())
    assert len(read(sg.PROPOSALS)["proposals"]) == 1  # both spellings draft to the same skill
    data = read(sg.PROPOSALS)
    data["proposals"], data["rejected"] = [], ["zzflow"]
    sg.PROPOSALS.write_text(json.dumps(data), encoding="utf-8")
    fake_llm.setattr(sg, "llm_terms", lambda descs: ["Zz Flow"])
    sg.propose(posts, client=object())
    assert read(sg.PROPOSALS)["proposals"] == []  # rejected under another spelling stays rejected


def test_propose_drops_job_titles_and_generic_terms(fake_llm):
    fake_llm.setattr(sg, "llm_terms", lambda descs: ["Zzflow", "Cloud", "DevOps Engineer", "runbooks"])
    fake_llm.setattr(sg, "named_only", lambda terms: {t for t in terms if t != "Cloud"})
    posts = {"Data Engineer": [{"id": f"p{i}", "description": "Zzflow, Cloud, DevOps Engineer, runbooks"}
                               for i in range(20)]}
    sg.propose(posts, client=object())
    assert [p["term"] for p in read(sg.PROPOSALS)["proposals"]] == ["Zzflow"]


def test_propose_skips_a_draft_that_is_already_listed(fake_llm):
    fake_llm.setattr(sg, "llm_terms", lambda descs: ["Zzflow"])
    fake_llm.setattr(sg, "draft", lambda term, known, client, variants=(): (
        {"id": "elk-stack", "name": "ELK Stack", "aliases": ["elk stack"], "category": "devops-cloud",  # alias owned

         "prerequisites": []}, {"roadmap_url": "", "references": [], "subtopics": []}))
    sg.PROPOSALS.write_text(json.dumps({"rejected": [], "added": [], "proposals": []}), encoding="utf-8")
    sg.propose({"Data Engineer": [{"id": f"p{i}", "description": "Zzflow"} for i in range(20)]}, client=object())
    assert read(sg.PROPOSALS)["proposals"] == []


def test_named_only_batches_and_keeps_only_given_terms(monkeypatch):
    calls = []
    def fake(prompt, schema):
        calls.append(prompt)
        return schema(named=["t1", "t25", "invented"], generic=["t2"])
    monkeypatch.setattr(sg, "chat_json", fake)
    assert sg.named_only([f"t{i}" for i in range(30)]) == {"t1", "t25"}
    assert len(calls) == 2  # batches of NAMED_BATCH


def test_draft_keeps_posting_word_categories_and_own_topics(fake_llm):
    seen = {}
    def llm(prompt, schema):
        props = schema.model_json_schema()["properties"]
        seen.update({k: props[k] for k in ("category", "prerequisites") if k in props})
        return schema(name="ZzCD (Zeta Zulu Continuous Delivery)", aliases=["python"], category="devops-cloud",
                      prerequisites=["Python"], subtopics=[{"name": n, "level": lv} for n, lv in [
                          ("Python Basics", "beginner"), ("ZzCD setup", "beginner"), ("Sync waves", "intermediate"),
                          ("Python hooks for ZzCD", "intermediate"), ("Rollbacks", "advanced")]])
    fake_llm.setattr(sg, "chat_json", llm)
    skill, subs = sg.draft("ZzCD", {"python", "sql"}, client=object(), variants=["Zz CD"])
    assert "devops-cloud" in seen["category"]["enum"] and "monitoring" not in seen["category"]["enum"]
    assert seen["prerequisites"]["items"]["enum"] == ["Python", "SQL"]  # only known skills, by name
    assert (skill["id"], skill["name"], skill["category"]) == ("zzcd", "ZzCD", "devops-cloud")
    assert skill["prerequisites"] == ["python"]
    assert skill["aliases"] == ["Zeta Zulu Continuous Delivery", "Zz CD"]  # from the name and the postings, not the LLM
    names = [t["name"] for t in subs["subtopics"]]
    assert "Python Basics" not in names and "Python hooks for ZzCD" in names  # prerequisite topic dropped
    assert sg.problems(skill, subs, read(sg.TAXONOMY)["skills"], read(sg.SUBTOPICS)["skills"]) == []
    assert sg.draft("ZzEKS", {"python"}, client=object())[0]["name"] == "ZzEKS"  # LLM renamed it: keep the term


def fake_draft(name, topics, prereqs, category="devops-cloud"):
    def llm(prompt, schema):
        return schema(name=name, category=category, prerequisites=prereqs,
                      subtopics=[{"name": n, "level": lv} for n, lv in topics])
    return llm


def test_draft_keeps_only_true_expansions_as_aliases(fake_llm):
    topics = [("ZzDB intro", "beginner"), ("ZzDB queries", "intermediate"), ("ZzDB indexes", "intermediate"),
              ("ZzDB scaling", "advanced")]
    fake_llm.setattr(sg, "chat_json", fake_draft("ZzDB (Vector DB)", topics, []))
    assert sg.draft("ZzDB", {"python"}, client=object())[0]["aliases"] == []  # a description, not a name
    fake_llm.setattr(sg, "chat_json", fake_draft("Zeta Zoo Kluster (ZZK)", topics, []))
    skill = sg.draft("ZZK", {"python"}, client=object())[0]
    assert (skill["name"], skill["aliases"]) == ("ZZK", ["Zeta Zoo Kluster"])  # forced acronym keeps its expansion


def test_draft_topic_filter_ignores_prerequisite_aliases(fake_llm):
    topics = [("Glue basics", "beginner"), ("AWS fundamentals", "beginner"), ("Glue crawlers for S3", "intermediate"),
              ("Glue jobs", "intermediate"), ("Glue triggers with Lambda", "advanced")]
    fake_llm.setattr(sg, "chat_json", fake_draft("AWS Glue", topics, ["AWS"], "data-engineering"))
    skill, subs = sg.draft("AWS Glue", {"aws"}, client=object())
    names = [t["name"] for t in subs["subtopics"]]
    assert skill["prerequisites"] == ["aws"] and "AWS fundamentals" not in names
    assert "Glue crawlers for S3" in names and "Glue triggers with Lambda" in names  # S3 and Lambda are AWS aliases
