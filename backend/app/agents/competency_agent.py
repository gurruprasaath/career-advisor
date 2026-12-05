import logging
from typing import TypedDict

from ..core.llm import chat_json
from ..llm_schemas import Rationales

log = logging.getLogger(__name__)

RATIONALE_PROMPT = """You are a Competency Assessor. For each skill below, write exactly ONE short sentence
explaining the student's depth score (out of 10), focusing on the most impactful signals.
Do not explain the math. Example: "Depth raised to 7/10 due to a strong quiz score (85%) and recent GitHub practice."

Skills:
{lines}

Return JSON {{"items": [{{"skill_id": "...", "rationale": "..."}}]}} with one item per skill_id above."""

# Accepted LeetCode solutions are judged against real test cases, so they rank
# just below a quiz (0.40) as direct evidence, above the resume prior (0.30).
LEETCODE_WEIGHT = 0.35


class RationaleItem(TypedDict):
    skill_id: str
    skill_name: str
    depth: int
    signals: str


def assess_competency(skill_name: str, resume_depth: int, quiz_score: int | None,
                      confidence_rating: int | None, github_evidence: bool,
                      leetcode_depth: int | None = None) -> tuple[int, str]:
    """Deterministic score + template rationale. No LLM call."""
    if (quiz_score is None and confidence_rating is None and not github_evidence
            and leetcode_depth is None):
        return resume_depth, "Initial assessment based on resume."

    components = [(resume_depth, 0.30)]
    if quiz_score is not None:
        components.append((quiz_score / 10.0, 0.40))
    if confidence_rating is not None:
        components.append((confidence_rating * 2.0, 0.15))
    if leetcode_depth is not None:
        components.append((leetcode_depth, LEETCODE_WEIGHT))

    total_weight = sum(w for _, w in components)
    base = sum(val * w for val, w in components) / total_weight

    if github_evidence:
        base = min(10.0, base + 1.5)

    depth_score = int(round(max(1.0, min(10.0, base))))

    quiz_str = f"{quiz_score}%" if quiz_score is not None else "None"
    conf_str = f"{confidence_rating}/5" if confidence_rating is not None else "None"
    github_str = "Yes" if github_evidence else "No"
    # Only mentioned when present, so rationales for every non-DSA skill are
    # unchanged from before LeetCode evidence existed.
    leetcode_suffix = f", leetcode: {leetcode_depth}/10" if leetcode_depth is not None else ""
    return depth_score, (f"Depth assessed at {depth_score}/10 (resume: {resume_depth}, "
                         f"quiz: {quiz_str}, conf: {conf_str}, github: {github_str}{leetcode_suffix}).")


def signals_str(resume_depth: int, quiz_score: int | None, confidence_rating: int | None,
                github_evidence: bool, leetcode_depth: int | None = None) -> str:
    parts = [f"resume {resume_depth}/10"]
    if quiz_score is not None:
        parts.append(f"quiz {quiz_score}%")
    if confidence_rating is not None:
        parts.append(f"confidence {confidence_rating}/5")
    if github_evidence:
        parts.append("recent GitHub practice")
    if leetcode_depth is not None:
        parts.append(f"LeetCode {leetcode_depth}/10")
    return ", ".join(parts)


def explain_competencies(items: list[RationaleItem]) -> dict[str, str]:
    """One batched LLM call for all skills. {} on any failure (callers keep templates)."""
    if not items:
        return {}
    lines = "\n".join(f"- skill_id={i['skill_id']} ({i['skill_name']}): depth {i['depth']}/10; "
                      f"signals: {i['signals']}" for i in items)
    try:
        out = chat_json(RATIONALE_PROMPT.format(lines=lines), Rationales)
    except Exception as e:  # LLMUnavailable, ValueError
        log.warning("competency rationale LLM failed: %s", e)
        return {}
    known = {i["skill_id"] for i in items}
    return {r.skill_id: r.rationale.strip().replace('"', '') for r in out.items
            if r.skill_id in known and r.rationale.strip()}
