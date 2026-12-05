"""LeetCode public-profile stats — unauthenticated, undocumented GraphQL.

No login: the student types their LeetCode username, we read what their
public profile page already shows. The endpoint is the one leetcode.com's own
profile page calls; it's undocumented and may change, so every failure other
than "no such user" is reported as LeetcodeUnavailable and never breaks any
other feature.

Only the raw snapshot is stored; dsa_depth/weak_topics are always recomputed
from it, so every number shown to a learner is reproducible from stored data.
"""
import math
from datetime import datetime, timezone

import httpx

LEETCODE_GRAPHQL = "https://leetcode.com/graphql"

# The taxonomy's single DSA node — LeetCode evidence applies to this skill only.
DSA_SKILL_ID = "problem-solving"

# Core interview topics, using LeetCode's exact tag names (verified live).
# Order is the tie-break for weak_topics.
CORE_TOPICS = [
    "Array", "String", "Hash Table", "Two Pointers", "Sliding Window",
    "Binary Search", "Stack", "Linked List", "Tree", "Graph Theory", "Heap",
    "Dynamic Programming", "Greedy", "Backtracking",
]
WEAK_TOPIC_THRESHOLD = 5

_QUERY = """query($u: String!) {
  matchedUser(username: $u) {
    submitStatsGlobal { acSubmissionNum { difficulty count } }
    tagProblemCounts {
      advanced { tagName problemsSolved }
      intermediate { tagName problemsSolved }
      fundamental { tagName problemsSolved }
    }
  }
  recentAcSubmissionList(username: $u, limit: 20) { timestamp }
}"""


class LeetcodeUserNotFound(RuntimeError):
    pass


class LeetcodeUnavailable(RuntimeError):
    pass


def fetch_profile(username: str) -> dict:
    try:
        resp = httpx.post(LEETCODE_GRAPHQL,
                          json={"query": _QUERY, "variables": {"u": username}},
                          headers={"Referer": "https://leetcode.com"}, timeout=10)
    except httpx.HTTPError as e:
        raise LeetcodeUnavailable(f"network error: {e}") from e
    if resp.status_code != 200:
        raise LeetcodeUnavailable(f"HTTP {resp.status_code}")

    try:
        data = resp.json()["data"]
        user = data["matchedUser"]
    except (ValueError, KeyError, TypeError) as e:
        raise LeetcodeUnavailable("unexpected response shape") from e
    if user is None:
        raise LeetcodeUserNotFound(username)

    try:
        counts = {row["difficulty"]: row["count"]
                  for row in user["submitStatsGlobal"]["acSubmissionNum"]}
        topics: dict[str, int] = {}
        for tier in ("advanced", "intermediate", "fundamental"):
            for row in user["tagProblemCounts"][tier] or []:
                topics[row["tagName"]] = row["problemsSolved"]
        recent = data.get("recentAcSubmissionList") or []
        recent_ts = [int(r["timestamp"]) for r in recent]
        last_accepted_at = (
            datetime.fromtimestamp(recent_ts[0], tz=timezone.utc).isoformat() if recent_ts else None)
    except (KeyError, TypeError, ValueError) as e:
        raise LeetcodeUnavailable("unexpected response shape") from e

    return {"easy": counts.get("Easy", 0), "medium": counts.get("Medium", 0),
            "hard": counts.get("Hard", 0), "topics": topics,
            "last_accepted_at": last_accepted_at, "recent_ts": recent_ts}


def dsa_depth(snapshot: dict) -> int | None:
    """Log-scaled so each extra solve matters less; medium/hard weighted 2x/3x.
    Zero solves is absence of evidence, not depth 1 — returns None."""
    easy, medium, hard = snapshot["easy"], snapshot["medium"], snapshot["hard"]
    if easy + medium + hard == 0:
        return None
    weighted = easy + 2 * medium + 3 * hard
    return max(1, min(10, round(2 * math.log2(1 + weighted / 15))))


def weak_topics(snapshot: dict, limit: int = 3, role: str | None = None) -> list[str]:
    topics = snapshot.get("topics", {})
    if role in ROLE_TOPICS:  # role-aware: weak = under half of the role's target
        wanted = ROLE_TOPICS[role]
        weak = [t for t, goal in wanted.items() if topics.get(t, 0) < goal / 2]
        return sorted(weak, key=lambda t: topics.get(t, 0) / wanted[t])[:limit]
    weak = [t for t in CORE_TOPICS if topics.get(t, 0) < WEAK_TOPIC_THRESHOLD]
    # sorted() is stable, so equal counts keep CORE_TOPICS order.
    weak.sort(key=lambda t: topics.get(t, 0))
    return weak[:limit]


def summarize(username: str, snapshot: dict) -> dict:
    return {
        "username": username,
        "easy": snapshot["easy"], "medium": snapshot["medium"], "hard": snapshot["hard"],
        "total": snapshot["easy"] + snapshot["medium"] + snapshot["hard"],
        "dsa_depth": dsa_depth(snapshot),
        "weak_topics": weak_topics(snapshot),
        "last_accepted_at": snapshot.get("last_accepted_at"),
        "synced_at": snapshot.get("synced_at"),
    }


def depth_for_skill(skill_id: str, snapshot: dict | None) -> int | None:
    if snapshot is None or skill_id != DSA_SKILL_ID:
        return None
    return dsa_depth(snapshot)


# ponytail: hand-set guidelines (problems solved per topic worth having before interviews for each role), not
# measured requirements; unknown roles use DEFAULT_TOPICS. Replace with data from real postings if it matters.
DEFAULT_TOPICS = {"Array": 15, "String": 15, "Hash Table": 10, "Two Pointers": 8, "Sliding Window": 8,
                  "Binary Search": 8, "Tree": 8, "Graph Theory": 6, "Dynamic Programming": 6, "Heap": 5}
ROLE_TOPICS = {
    "Full-Stack Developer": {"Array": 12, "String": 12, "Hash Table": 10, "Tree": 8, "Stack": 6, "Linked List": 5, "Binary Search": 6},
    "Data Engineer": {"Array": 12, "String": 12, "Hash Table": 12, "Heap": 6, "Sliding Window": 6, "Graph Theory": 5, "Binary Search": 6},
    "Data Scientist": {"Array": 10, "String": 10, "Hash Table": 8, "Two Pointers": 5, "Sliding Window": 5, "Heap": 5, "Dynamic Programming": 4},
    "ML Engineer": {"Array": 10, "String": 10, "Hash Table": 8, "Graph Theory": 5, "Heap": 5, "Dynamic Programming": 6},
    "DevOps Engineer": {"Array": 8, "String": 8, "Hash Table": 6, "Stack": 5, "Graph Theory": 4},
    "Cybersecurity Analyst": {"Array": 6, "String": 8, "Hash Table": 6, "Stack": 4, "Binary Search": 4},
}


def insights(snapshot: dict, role: str | None = None, now: datetime | None = None) -> dict:
    """What the raw counts mean for this learner's target role: topic progress, difficulty mix, recency,
    growth between syncs and concrete next steps. Pure function of the stored snapshot (+ role, + clock)."""
    now = now or datetime.now(timezone.utc)
    easy, medium, hard = snapshot["easy"], snapshot["medium"], snapshot["hard"]
    total = easy + medium + hard
    solved = snapshot.get("topics", {})
    topics = []
    for name, goal in ROLE_TOPICS.get(role or "", DEFAULT_TOPICS).items():
        n = solved.get(name, 0)
        topics.append({"name": name, "solved": n, "target": goal,
                       "status": "strong" if n >= goal else "building" if n >= goal / 2 else "weak"})
    topics.sort(key=lambda t: t["solved"] / t["target"])

    depth = dsa_depth(snapshot)
    last = snapshot.get("last_accepted_at")
    days_idle = (now - datetime.fromisoformat(last)).days if last else None
    week = sum(1 for t in snapshot.get("recent_ts", []) if now.timestamp() - t <= 7 * 86400)
    hist = snapshot.get("history", [])
    growth = None
    if len(hist) >= 2:
        growth = {"since_last_sync": total - hist[-2]["total"], "since_first_sync": total - hist[0]["total"],
                  "totals": [h["total"] for h in hist]}

    steps = [f"Solve {t['target'] - t['solved']} more {t['name']} problems ({t['solved']}/{t['target']} for "
             f"{role or 'a typical interview'})." for t in topics if t["status"] != "strong"][:2]
    if total and (medium + hard) < 0.4 * total:
        steps.append("Add Medium problems: interviews are mostly Medium difficulty and most of your solves are Easy.")
    if days_idle is not None and days_idle > 14:
        steps.append(f"No accepted submission for {days_idle} days; one problem today restarts the habit.")
    return {
        "role": role,
        "readiness": None if depth is None else "Interview-ready" if depth >= 7 else "Developing" if depth >= 4 else "Beginner",
        "difficulty_mix": {"easy": easy, "medium": medium, "hard": hard},
        "topics": topics, "days_since_last_solve": days_idle,
        "solved_last_7_days": week,  # of the latest 20 accepted submissions LeetCode returns
        "growth": growth, "next_steps": steps,
    }
