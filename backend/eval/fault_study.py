"""The fault study: inject known faults into the planner's raw plans and compare four verifiers.

    .venv\\Scripts\\python -m eval.fault_study --stage rules    # (b) rules, (d) full pipeline + no-verifier baseline; seconds, no LLM
    .venv\\Scripts\\python -m eval.fault_study --stage qwen     # (a) v1 LLM-only critique (compact view); resumable
    .venv\\Scripts\\python -m eval.fault_study --stage judge    # (c) offline judge (full view); only after qwen is complete
    .venv\\Scripts\\python -m eval.fault_study --stage report   # fault_injection_v2.json + .md

Cases come from the last successful `full` row per (role, profile) of matrix_v2.jsonl (a row whose gap report no longer
rebuilds the same top 5 is left out and listed in case_errors.json): each row's `raw_path` is one clean case, plus one case per fault
kind that applies. Natural flags (rule issues on the clean plans) go to natural_flags.json for hand labelling; labels
are read from natural_labels.json ({"plan_id|kind|skill_id": "real" | "false_alarm"}). Importing runs nothing.
"""
import argparse
import json
import time
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from app.agents.verifier_agent import advisory_critique, enforce_rules
from app.core import catalog
from app.core.plan_rules import RuleIssue, check_plan
from app.schemas import GapReport, LearningPath, StudentProfile

from . import conditions as C
from .common import HELD_OUT_ROLES, JUDGE_MODEL, MATRIX_JSONL, RESULTS, append_jsonl, read_jsonl, slug
from .fault_injection import FAULT_KINDS, ISSUE_KIND, dead_marked, inject
from .metrics import plan_from_path, score_plan

OUT_DIR = RESULTS / "fault_study_v2"
LABELS = OUT_DIR / "natural_labels.json"
LLM_CAUGHT_BELOW = 3.5  # advisory mean below this counts as "caught" for (a) and (c)
STAGE_VERIFIER = {"qwen": "llm_only", "judge": "judge"}
VERIFIERS = ("llm_only", "rules", "judge", "rules_or_judge")


@dataclass
class Case:
    plan_id: str
    role: str
    fault: str  # "clean" or a FAULT_KINDS entry
    skill_id: str | None  # the step the fault was injected into
    path: LearningPath
    dead_ids: frozenset[str]
    gaps: GapReport
    profile: StudentProfile


# ---- pure functions ---------------------------------------------------------------------------
def is_caught(clean_issues: list[RuleIssue], faulty_issues: list[RuleIssue], kind: str, skill_id: str) -> bool:
    """A new issue of the injected kind on the injected step; one the clean plan already had does not count."""
    want = (ISSUE_KIND[kind], skill_id)
    return want in {(i.kind, i.skill_id) for i in faulty_issues} and want not in {(i.kind, i.skill_id) for i in clean_issues}


def false_pass(metrics: dict) -> bool:
    """The independent checker still finds a problem in a delivered plan: a flagged step, an uncovered top-5 gap
    that was not set aside, or a total over the hour-scaled cap."""
    return bool(metrics["flagged_skills"] or metrics["uncovered_gap_skills"] or metrics["total_week_violation"])


def _key(r: dict) -> tuple:
    return r["plan_id"], r["fault"], r["verifier"]


def latest(rows: list[dict]) -> list[dict]:
    """One row per (plan_id, fault, verifier): a later row (a retry) replaces an earlier one."""
    return list({_key(r): r for r in rows}.values())


def pending(cases: list[Case], done_keys: set, verifier: str) -> list[Case]:
    return [c for c in cases if (c.plan_id, c.fault, verifier) not in done_keys]


def recall(rows: list[dict], verifier: str) -> dict[str, float]:
    """Caught / cases per fault kind; clean cases and error rows are left out."""
    n, hit = Counter(), Counter()
    for r in rows:
        if r["verifier"] == verifier and r["fault"] != "clean" and not r.get("error"):
            n[r["fault"]] += 1
            hit[r["fault"]] += bool(r["caught"])
    return {k: round(hit[k] / n[k], 4) for k in n}


def false_alarm_rate(flags: list[dict], labels: dict[str, str]) -> dict:
    got = Counter(labels.get(f["key"], "unlabelled") for f in flags)
    labelled = got["real"] + got["false_alarm"]
    return {"flags": len(flags), "labelled": labelled, "real": got["real"], "false_alarm": got["false_alarm"],
            "unlabelled": len(flags) - labelled, "rate": round(got["false_alarm"] / labelled, 4) if labelled else None}


def natural_flags(rules_rows: list[dict]) -> list[dict]:
    """Every rule issue on a clean raw plan, keyed for hand labelling."""
    return [{"key": f"{r['plan_id']}|{kind}|{sid}", "plan_id": r["plan_id"], "role": r["role"], "kind": kind,
             "skill_id": sid} for r in rules_rows if r["fault"] == "clean" for kind, sid in r["issues"]]


def _rate(num: int, den: int) -> dict:
    return {"numerator": num, "denominator": den, "rate": round(num / den, 4) if den else None}


def _mean(xs: list) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


def summarise(rules_rows: list[dict], llm_rows: list[dict], labels: dict[str, str],
              case_errors: list[dict] = ()) -> dict:
    llm_rows = latest(llm_rows)
    rules_by_case = {(r["plan_id"], r["fault"]): r for r in rules_rows}
    combined = [{**j, "verifier": "rules_or_judge",
                 "caught": bool(j["caught"]) or bool(rules_by_case[(j["plan_id"], j["fault"])]["caught"])}
                for j in llm_rows if j["verifier"] == "judge" and not j.get("error")
                and (j["plan_id"], j["fault"]) in rules_by_case]
    verdicts = list(rules_rows) + llm_rows + combined
    clean = [r for r in rules_rows if r["fault"] == "clean"]
    flags = natural_flags(rules_rows)
    outcomes = {k: {"repaired": 0, "set_aside": 0, "not_handled": 0} for k in FAULT_KINDS}
    sees = {k: [] for k in FAULT_KINDS}
    for r in rules_rows:
        if r["fault"] != "clean":
            outcomes[r["fault"]][r["outcome"]] += 1
            if "checker_sees_fault" in r:
                sees[r["fault"]].append(bool(r["checker_sees_fault"]))

    def mean_of(key):  # rows written before a field existed are left out
        return _mean([r[key] for r in rules_rows if r.get(key) is not None])

    def seconds(v):
        return [r["seconds"] for r in llm_rows if r["verifier"] == v and not r.get("error")]

    def clean_flag_rate(v):
        rows = [r for r in verdicts if r["verifier"] == v and r["fault"] == "clean" and not r.get("error")]
        return _rate(sum(bool(r["caught"]) for r in rows), len(rows))

    return {
        "cases": {"plans": len(clean), "clean": len(clean),
                  "faulty": {k: 0 for k in FAULT_KINDS} | dict(Counter(r["fault"] for r in rules_rows
                                                                        if r["fault"] != "clean")),
                  "errors": list(case_errors)},
        "recall": {v: recall(verdicts, v) for v in VERIFIERS},
        "errors": {v: sum(1 for r in llm_rows if r["verifier"] == v and r.get("error")) for v in ("llm_only", "judge")},
        "clean_flag_rate": {v: clean_flag_rate(v) for v in VERIFIERS},
        "natural": {"fault_rate": round(sum(bool(r["issues"]) for r in clean) / len(clean), 4) if clean else None,
                    "plans_with_flags": sum(bool(r["issues"]) for r in clean), "plans": len(clean),
                    "flags_by_kind": dict(Counter(f["kind"] for f in flags))},
        "false_alarm": {"all": false_alarm_rate(flags, labels),
                        "held_out": false_alarm_rate([f for f in flags if f["role"] in HELD_OUT_ROLES], labels)},
        "false_pass": _rate(sum(r["false_pass"] for r in rules_rows), len(rules_rows)),
        "false_pass_no_verifier": _rate(sum(r["no_verifier_false_pass"] for r in rules_rows), len(rules_rows)),
        # non-vacuity: plans really shrink or grow, and the independent checker does see each injected fault
        "plan_size": {k: mean_of(k) for k in ("n_steps_raw", "n_steps_delivered", "n_set_aside",
                                              "coverage_after_set_aside")},
        "checker_sees_fault": {k: round(sum(v) / len(v), 4) if v else None for k, v in sees.items()},
        "outcomes": outcomes,
        "latency": {"repair_ms_mean": _mean([r["repair_ms"] for r in rules_rows]),
                    "repair_ms_max": max((r["repair_ms"] for r in rules_rows), default=None),
                    "judge_s_mean": _mean(seconds("judge")), "judge_s_max": max(seconds("judge"), default=None),
                    "llm_only_s_mean": _mean(seconds("llm_only"))},
    }


def to_markdown(s: dict) -> str:
    kinds = list(FAULT_KINDS)
    fp, fb, ps = s["false_pass"], s["false_pass_no_verifier"], s["plan_size"]
    lines = [
        "# Fault study (v2 piece 2)", "",
        f"{s['cases']['plans']} clean raw plans; faulty cases per kind: {s['cases']['faulty']}.", "",
        *([f"Matrix rows left out (gap report could not be rebuilt): {s['cases']['errors']}", ""]
          if s["cases"].get("errors") else []),
        "## Recall per fault kind", "",
        "| verifier | " + " | ".join(kinds) + " | clean plans flagged |",
        "|---" * (len(kinds) + 2) + "|",
    ]
    for v in ("none",) + VERIFIERS:
        rec, cf = s["recall"].get(v, {}), s["clean_flag_rate"].get(v, {})
        cells = ["0" if v == "none" else ("-" if rec.get(k) is None else f"{rec[k]:.2f}") for k in kinds]
        clean = "0" if v == "none" else (f"{cf['numerator']} / {cf['denominator']}" if cf.get("denominator") else "-")
        lines.append(f"| {v} | " + " | ".join(cells) + f" | {clean} |")
    fa, fh = s["false_alarm"]["all"], s["false_alarm"]["held_out"]
    lines += [
        "", "llm_only = v1 qwen critique on the compact view (no resources, no sub-topics), caught = advisory mean "
        f"< {LLM_CAUGHT_BELOW}; rules = check_plan, caught = a new issue of the injected kind on the injected step; "
        "judge = the offline judge on the full view; rules_or_judge = either. none = no verifier (catches nothing).",
        f"LLM rows that failed (Ollama unavailable or invalid output) are excluded from recall denominators: "
        f"llm_only {s['errors']['llm_only']}, judge {s['errors']['judge']}.", "",
        "## False passes after the full pipeline", "",
        f"- Full pipeline (enforce_rules): **{fp['numerator']} / {fp['denominator']}** cases (faulty and clean) "
        f"rate {fp['rate']}. A false pass = the independent checker (eval/metrics.score_plan) flags a delivered step, "
        "or reports an uncovered top-5 gap that was not set aside, or a total over the hour-scaled cap.",
        f"- No verifier (raw plan delivered as-is): {fb['numerator']} / {fb['denominator']}, rate {fb['rate']}.",
        f"- Mean steps per plan: raw {ps['n_steps_raw']}, delivered {ps['n_steps_delivered']}, "
        f"set aside {ps['n_set_aside']}; mean top-5 coverage after set-aside {ps['coverage_after_set_aside']}.",
        "- Week caps are now hour-scaled, so total-week violation counts differ from earlier (unscaled) results.", "",
        "## Natural faults and false alarms", "",
        f"- Natural fault rate: {s['natural']['plans_with_flags']} / {s['natural']['plans']} clean plans "
        f"({s['natural']['fault_rate']}); flags by kind: {s['natural']['flags_by_kind']}.",
        f"- False-alarm rate, all plans: {fa['false_alarm']} / {fa['labelled']} labelled ({fa['rate']}); "
        f"{fa['unlabelled']} flags unlabelled (not counted as real).",
        f"- False-alarm rate, held-out roles: {fh['false_alarm']} / {fh['labelled']} labelled ({fh['rate']}); "
        f"{fh['unlabelled']} unlabelled.", "",
        "## Repaired versus set aside (injected step)", "",
        "checker sees fault = the independent checker flags the injected step (or reports it uncovered) in the raw "
        "faulty plan; it should be 1.00 for every kind, or a zero false-pass count means nothing.", "",
        "| fault | repaired | set aside | not handled | checker sees fault |", "|---|---|---|---|---|",
    ]
    csf = s["checker_sees_fault"]
    lines += [f"| {k} | {o['repaired']} | {o['set_aside']} | {o['not_handled']} | "
              f"{'-' if csf[k] is None else f'{csf[k]:.2f}'} |" for k, o in s["outcomes"].items()]
    lat = s["latency"]
    lines += ["", "## Added latency", "",
              f"- Repair (enforce_rules): mean {lat['repair_ms_mean']} ms, max {lat['repair_ms_max']} ms per plan.",
              f"- Judge: mean {lat['judge_s_mean']} s, max {lat['judge_s_max']} s per plan; "
              f"v1 critique mean {lat['llm_only_s_mean']} s.", ""]
    return "\n".join(lines)


# ---- stages -----------------------------------------------------------------------------------
def build_cases(matrix_rows: list[dict]) -> tuple[list[Case], list[dict]]:
    """-> (cases, errors). The last successful `full` row per (role, profile) is used; a row whose gap report
    cannot be rebuilt as it was (top-5 differs) is reported as an error, not used."""
    from .profiles import PROFILES
    last = {(r["role"], r["profile"]): r for r in matrix_rows if r.get("condition") == "full" and not r.get("error")}
    out, errors = [], []
    for (role, key), row in last.items():
        profile, _ = C.get_profile(key, PROFILES[key], role)
        _, gaps = C.market_and_gaps(profile, role)
        pid = f"{slug(role)}__{key}"
        top5 = [g.skill_id for g in gaps.gaps[:5]]
        if top5 != row.get("gap_summary", {}).get("top5"):
            errors.append({"plan_id": pid, "error": f"rebuilt gap top-5 {top5} != matrix row "
                                                    f"{row.get('gap_summary', {}).get('top5')}"})
            continue
        clean = LearningPath(**row["raw_path"])
        out.append(Case(pid, role, "clean", None, clean, frozenset(), gaps, profile))
        for kind in FAULT_KINDS:
            inj = inject(kind, clean, gaps, profile)
            if inj is not None:
                out.append(Case(pid, role, kind, inj.skill_id, inj.path, inj.dead_ids, gaps, profile))
    return out, errors


def _dead(case: Case):
    """The injected dead mark on top of the catalog's real ones, for the rules, the repair and score_plan alike."""
    return dead_marked(frozenset(catalog.dead_ids()) | case.dead_ids) if case.dead_ids else nullcontext()


def rules_stage(cases: list[Case]) -> list[dict]:
    """(b) rules, (d) full pipeline with its independent re-check, and the no-verifier baseline. No model call."""
    clean_issues = {c.plan_id: check_plan(c.path, c.gaps, c.profile) for c in cases if c.fault == "clean"}
    rows = []
    for c in cases:
        with _dead(c):
            issues = check_plan(c.path, c.gaps, c.profile)
            t0 = time.perf_counter()
            out = enforce_rules(c.path, c.gaps, c.profile)
            ms = round((time.perf_counter() - t0) * 1000, 2)
            aside = frozenset(a.skill_id for a in out.set_aside)
            after = score_plan(plan_from_path(out.path), c.gaps, c.profile, set_aside_ids=aside)
            before = score_plan(plan_from_path(c.path), c.gaps, c.profile)
        extra = {}
        if c.fault == "clean":
            caught, outcome = bool(issues), None
        else:
            caught = is_caught(clean_issues[c.plan_id], issues, c.fault, c.skill_id)
            delivered = {s.skill_id for s in out.path.steps}
            still_bad = set(after["flagged_skills"]) | set(after["uncovered_gap_skills"])
            outcome = ("set_aside" if c.skill_id in aside else
                       "repaired" if c.skill_id in delivered and c.skill_id not in still_bad else "not_handled")
            extra["checker_sees_fault"] = c.skill_id in set(before["flagged_skills"]) | set(before["uncovered_gap_skills"])
        rows.append({**extra,"plan_id": c.plan_id, "role": c.role, "fault": c.fault, "skill_id": c.skill_id,
                     "verifier": "rules", "caught": caught, "issues": [[i.kind, i.skill_id] for i in issues],
                     "outcome": outcome, "repair_ms": ms, "repairs": [r.text for r in out.repairs],
                     "set_aside": sorted(aside), "false_pass": false_pass(after),
                     "residual": {k: after[k] for k in ("flagged_skills", "uncovered_gap_skills",
                                                        "total_week_violation")},
                     "no_verifier_false_pass": false_pass(before),
                     "n_steps_raw": len(c.path.steps), "n_steps_delivered": len(out.path.steps),
                     "n_set_aside": len(aside), "coverage_after_set_aside": after["coverage_after_set_aside"]})
    return rows


def llm_verdict(case: Case, verifier: str) -> dict:
    full = verifier == "judge"
    C.drain_calls()
    data, notes = advisory_critique(case.path, case.gaps, case.profile, full_view=full,
                                    model=JUDGE_MODEL if full else None)
    row = {"plan_id": case.plan_id, "role": case.role, "fault": case.fault, "verifier": verifier,
           "seconds": round(sum(c["seconds"] for c in C.drain_calls()), 3)}
    if data is None:  # advisory_critique already caught LLMUnavailable / invalid output
        return {**row, "caught": None, "error": " ".join(notes) or "no critique"}
    mean = round((data.feasibility + data.groundedness + data.coverage + data.realism) / 4, 3)
    return {**row, "caught": mean < LLM_CAUGHT_BELOW, "mean": mean}


def run_llm_stage(stage: str, cases: list[Case], out_dir: Path = OUT_DIR) -> None:
    verifier = STAGE_VERIFIER[stage]
    if stage == "judge":  # never alongside qwen: both models do not fit in VRAM together
        qwen = {_key(r) for r in read_jsonl(out_dir / "verdicts_qwen.jsonl") if not r.get("error")}
        if pending(cases, qwen, "llm_only"):
            raise SystemExit("run --stage qwen to completion before --stage judge")
    out = out_dir / f"verdicts_{stage}.jsonl"
    done = {_key(r) for r in read_jsonl(out) if not r.get("error")}  # error rows are retried on a rerun
    todo = pending(cases, done, verifier)
    for n, case in enumerate(todo, start=1):
        row = llm_verdict(case, verifier)
        append_jsonl(out, row)
        print(f"[{stage} {n}/{len(todo)}] {case.plan_id} {case.fault}: "
              f"{row.get('error') or row.get('mean')} ({row.get('seconds')} s)", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["rules", "qwen", "judge", "report"])
    stage = ap.parse_args(argv).stage
    OUT_DIR.mkdir(exist_ok=True)
    if stage == "report":
        rules = read_jsonl(OUT_DIR / "rules.jsonl")
        llm = read_jsonl(OUT_DIR / "verdicts_qwen.jsonl") + read_jsonl(OUT_DIR / "verdicts_judge.jsonl")
        labels = json.loads(LABELS.read_text(encoding="utf-8")) if LABELS.exists() else {}
        errors_file = OUT_DIR / "case_errors.json"
        errors = json.loads(errors_file.read_text(encoding="utf-8")) if errors_file.exists() else []
        s = summarise(rules, llm, labels, errors)
        (RESULTS / "fault_injection_v2.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
        (RESULTS / "fault_injection_v2.md").write_text(to_markdown(s), encoding="utf-8")
        print(to_markdown(s))
        return

    from .common import configure, install_replay
    configure()
    install_replay()
    from app.core.vectorstore import warm_up
    warm_up()
    C.instrument()
    cases, errors = build_cases(read_jsonl(MATRIX_JSONL))
    for e in errors:
        print(f"left out {e['plan_id']}: {e['error']}", flush=True)
    if stage == "rules":
        rows = rules_stage(cases)
        (OUT_DIR / "rules.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        flags = natural_flags(rows)
        (OUT_DIR / "natural_flags.json").write_text(json.dumps(flags, indent=1), encoding="utf-8")
        (OUT_DIR / "case_errors.json").write_text(json.dumps(errors, indent=1), encoding="utf-8")
        fp = sum(r["false_pass"] for r in rows)
        print(f"{len(cases)} cases, {len(flags)} natural flags, false passes {fp} / {len(rows)}")
    else:
        run_llm_stage(stage, cases)


if __name__ == "__main__":
    main()
