"""LangGraph orchestration: the multi-agent pipeline with a revision loop.

    profile → market → gap → plan → verify ──pass──→ END
                               ↑                │
                               └──── revise ────┘   (≤ max_revision_loops)
"""
import logging
import operator
from functools import lru_cache
from typing import Annotated, Callable, Optional, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, StateGraph

from ..agents.market_agent import analyse_market
from ..agents.planner_agent import build_path
from ..agents.profile_agent import build_profile
from ..agents.verifier_agent import verify_plan
from ..agents.review_agent import review_resume
from ..config import get_settings
from ..schemas import (
    AdviseRequest,
    AdvisorResult,
    FGCRCritique,
    GapReport,
    LearningPath,
    MarketDemandProfile,
    StudentProfile,
    ResumeReviewResult,
    SetAsideStep,
)
from .gap_engine import compute_gaps

log = logging.getLogger(__name__)


class AdvisorState(TypedDict, total=False):
    request: AdviseRequest
    profile: StudentProfile
    demand: MarketDemandProfile
    required_levels: dict
    gap_report: GapReport
    path: Optional[LearningPath]
    critique: Optional[FGCRCritique]
    resume_review: Optional[ResumeReviewResult]
    revision_request: str
    revisions: int
    revise: bool  # advisory-low critique and revision budget left
    repairs: list[str]
    set_aside: list[SetAsideStep]
    notes: Annotated[list[str], operator.add]  # nodes return only their NEW notes


def _progress(stage: str, msg: str) -> None:
    """Custom stream message; a no-op unless the graph is streamed with "custom"."""
    get_stream_writer()({"stage": stage, "msg": msg})


def profile_node(state: AdvisorState) -> dict:
    req = state["request"]
    profile, notes = build_profile(req.resume_text, req.target_role,
                                   req.hours_per_week, req.education)
    _progress("profile", f"{len(profile.skills)} skills found")
    return {"profile": profile, "notes": notes}


def review_node(state: AdvisorState) -> dict:
    req = state["request"]
    review, notes = review_resume(req.resume_text, req.target_role)
    return {"resume_review": review, "notes": notes}


def market_node(state: AdvisorState) -> dict:
    demand, required_levels, notes = analyse_market(state["request"].target_role)
    when = f" as of {demand.as_of}" if demand.as_of else " (live)"
    _progress("market", f"{demand.postings_analysed} postings from {demand.source}{when}")
    return {"demand": demand, "required_levels": required_levels, "notes": notes}


def gap_node(state: AdvisorState) -> dict:
    report = compute_gaps(state["profile"], state["demand"], state["required_levels"])
    return {"gap_report": report}


def plan_node(state: AdvisorState) -> dict:
    path, notes = build_path(state["profile"], state["gap_report"],
                             revision_request=state.get("revision_request", ""))
    _progress("plan", f"{len(path.steps)} steps drafted")
    return {"path": path, "notes": notes}


def verify_node(state: AdvisorState) -> dict:
    out = verify_plan(state["path"], state["gap_report"], state["profile"])
    revisions = state.get("revisions", 0)
    revise = out.advisory_low and revisions < get_settings().max_revision_loops
    # the delivered (repaired) path replaces the draft; scores are advice, rules already ran
    update: dict = {"path": out.path, "critique": out.critique, "notes": out.notes,
                    "repairs": out.repairs, "set_aside": out.set_aside, "revise": revise}
    if revise:
        update["revision_request"] = out.critique.revision_request
        update["revisions"] = revisions + 1
        _progress("verify", "revision requested")
    elif out.repairs or out.set_aside:
        _progress("verify", f"{len(out.repairs)} repaired, {len(out.set_aside)} set aside")
    else:
        _progress("verify", "passed")
    return update


def route_after_verify(state: AdvisorState) -> str:
    if state.get("revise"):
        log.info("advisory score low; re-planning once (revision %d)", state.get("revisions", 0))
        return "revise"
    return "pass"


@lru_cache
def build_graph():
    g = StateGraph(AdvisorState)
    g.add_node("profile", profile_node)
    g.add_node("review", review_node)
    g.add_node("market", market_node)
    g.add_node("gap", gap_node)
    g.add_node("plan", plan_node)
    g.add_node("verify", verify_node)

    g.set_entry_point("profile")
    g.add_edge("profile", "review")
    g.add_edge("review", "market")
    g.add_edge("market", "gap")
    g.add_edge("gap", "plan")
    g.add_edge("plan", "verify")
    g.add_conditional_edges("verify", route_after_verify,
                            {"revise": "plan", "pass": END})
    return g.compile()


def stream_advisor(request: AdviseRequest,
                   on_event: Callable[[str, str], None]) -> AdvisorResult:
    """Run the graph, reporting on_event(node, "done") per node update and
    on_event(stage, msg) per custom progress message, in the order they happen."""
    final: dict = {"request": request, "revisions": 0, "notes": []}
    for mode, chunk in build_graph().stream(final.copy(), stream_mode=["updates", "custom"]):
        if mode == "custom":
            on_event(chunk["stage"], chunk["msg"])
            continue
        for node, update in chunk.items():
            for key, value in (update or {}).items():  # mirror the state reducers
                final[key] = final[key] + value if key == "notes" else value
            on_event(node, "done")
    critique: FGCRCritique | None = final.get("critique")
    return AdvisorResult(
        profile=final["profile"],
        demand=final["demand"],
        gap_report=final["gap_report"],
        path=final.get("path"),
        critique=critique,
        resume_review=final.get("resume_review"),
        revisions_used=final.get("revisions", 0),
        notes=list(final["notes"]),
        repairs=final.get("repairs", []),
        set_aside=final.get("set_aside", []),
    )


def run_advisor(request: AdviseRequest) -> AdvisorResult:
    """Synchronous wrapper kept for eval scripts."""
    return stream_advisor(request, lambda *_: None)
