"""Shared rules for study-plan week estimates; the planner and the verifier both use them."""
HOURS_PER_SUBTOPIC = 7.5
WEEKLY_LOAD_SLACK = 1.5
LEVEL_JUMP_MIN_WEEKS = 2.0
COVERAGE_TOP_N = 5
MIN_STEP_WEEKS = 0.5
WEEKS_PER_SUBTOPIC = 0.75  # weeks per curated sub-topic at 10 h/week
BASE_STEP_WEEKS = 8.0
BASE_TOTAL_WEEKS = 40.0


def _scale(hours: int) -> float:
    """Fewer study hours stretch the caps: 1x at 10 h/week or more, 10/h below."""
    return max(1.0, 10 / max(hours, 1))


def max_step_weeks(hours: int) -> float:
    return BASE_STEP_WEEKS * _scale(hours)


def max_total_weeks(hours: int) -> float:
    return BASE_TOTAL_WEEKS * _scale(hours)


def formula_weeks(n_subtopics: int, hours: int) -> float:
    """Deterministic estimate: sub-topic count scaled by study hours, kept inside the step cap."""
    w = round(max(n_subtopics, 1) * WEEKS_PER_SUBTOPIC * 10 / max(hours, 1), 1)
    return min(max(w, MIN_STEP_WEEKS), max_step_weeks(hours))
