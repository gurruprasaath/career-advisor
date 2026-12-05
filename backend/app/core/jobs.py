"""Analysis as a background job (spec §3.4).

POST /api/advise stores an AdviseJob row and hands its id to ONE worker
thread; the worker streams the graph, commits each progress event, then
writes journey + steps + competency history + result in one transaction.
Rows double as the result cache, keyed by input_hash (request + versions).
"""
import datetime
import hashlib
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session

from ..agents.competency_agent import assess_competency, explain_competencies, signals_str
from ..db import crud, models
from ..db.database import SessionLocal
from ..providers import leetcode
from ..schemas import AdviseJobView, AdviseRequest, AdvisorResult
from . import versions
from .graph import stream_advisor
from .llm import LLMUnavailable, track_llm_failures

log = logging.getLogger(__name__)

JOB_TIMEOUT_S = 300
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="advise-job")


def input_hash(req: AdviseRequest, versions: dict) -> str:
    payload = {**req.model_dump(include={"resume_text", "target_role", "hours_per_week", "education"}),
               "versions": versions}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def create_or_reuse(db: Session, user_id: int, req: AdviseRequest) -> tuple[models.AdviseJob, bool]:
    """Same user + same hash: a done job is a cache hit, a queued/running one is
    returned as-is (no duplicate run on reload). Failed jobs are never reused."""
    v = versions.current()
    h = input_hash(req, v)
    existing = (db.query(models.AdviseJob)
                .filter(models.AdviseJob.user_id == user_id, models.AdviseJob.input_hash == h,
                        models.AdviseJob.status.in_(("done", "queued", "running")))
                .order_by(models.AdviseJob.created_at.desc()).first())
    if existing:
        return existing, existing.status == "done"
    # ponytail: two simultaneous identical POSTs can both miss and insert; harmless (two runs).
    job_id = uuid.uuid4().hex
    db.add(models.AdviseJob(id=job_id, user_id=user_id, status="queued", input_hash=h,
                            request_json=req.model_dump_json(), events_json="[]",
                            versions_json=json.dumps(v)))
    db.commit()
    submit(job_id)
    return db.get(models.AdviseJob, job_id, populate_existing=True), False


def submit(job_id: str) -> None:
    _executor.submit(run_job, job_id)


def _readable_error(e: Exception) -> str:
    if isinstance(e, LLMUnavailable):
        return f"The local AI model is not responding. Is Ollama running? ({e})"
    if isinstance(e, TimeoutError):
        return "Analysis took longer than 5 minutes and was stopped."
    if isinstance(e, ValueError):
        return str(e)
    log.error("advise job crashed", exc_info=e)
    return f"Unexpected error: {type(e).__name__}"


def _raise_if_llm_failed(fails: list) -> None:
    if fails:
        raise LLMUnavailable(f"Ollama stopped responding during the analysis: {fails[0]}")


def run_job(job_id: str) -> None:
    db = SessionLocal()
    try:
        job = db.get(models.AdviseJob, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        db.commit()
        req = AdviseRequest.model_validate_json(job.request_json)
        started = time.monotonic()
        events: list[dict] = []

        def on_event(stage: str, msg: str) -> None:
            t = round(time.monotonic() - started, 2)
            if t > JOB_TIMEOUT_S:
                raise TimeoutError
            _raise_if_llm_failed(fails)  # fail fast, not after a degraded run or the timeout
            events.append({"t": t, "stage": stage, "msg": msg})
            job.events_json = json.dumps(events)
            db.commit()

        try:
            # per job: a failure on another thread (quiz, repo chat) never lands here
            with track_llm_failures() as fails:
                result = stream_advisor(req, on_event)
            # agents degrade instead of raising; a degraded run must not be cached as done
            _raise_if_llm_failed(fails)
            _write_success(db, job, req, result)  # commits everything at once
        except Exception as e:
            db.rollback()  # discards any half-written journey/steps/history
            job.status, job.error = "failed", _readable_error(e)
            job.finished_at = datetime.datetime.utcnow()
            db.commit()
    except Exception:
        log.exception("advise job %s: could not record its outcome", job_id)
    finally:
        db.close()


def _write_success(db: Session, job: models.AdviseJob, req: AdviseRequest,
                   result: AdvisorResult) -> None:
    if result.path:
        user = db.get(models.User, job.user_id)
        rows = _competency_rows(user, result)
        # one transaction from here: nothing below commits until the final db.commit()
        journey = crud.create_learning_journey(
            db, user.id, result.path.target_role,
            gap_report_json=result.gap_report.model_dump_json(),
            hours_per_week=req.hours_per_week, commit=False)
        crud.create_path_steps(db, journey.id, result.path.steps, commit=False)
        crud.create_competency_history_batch(db, rows, commit=False)
        job.journey_id = journey.id
    job.result_json = result.model_dump_json()
    job.status = "done"
    job.finished_at = datetime.datetime.utcnow()
    db.commit()


def _competency_rows(user: models.User, result: AdvisorResult) -> list[dict]:
    """Deterministic score per profile skill; one batched LLM rationale call,
    only for skills with LeetCode evidence (the rest keep the template)."""
    rows, rationale_items = [], []
    lc_snapshot = crud.get_leetcode_snapshot(user)
    for skill in result.profile.skills:
        lc_depth = leetcode.depth_for_skill(skill.skill_id, lc_snapshot)
        depth, rationale = assess_competency(
            skill.name, skill.depth_score, None, None, False, leetcode_depth=lc_depth)
        rows.append({"user_id": user.id, "skill_id": skill.skill_id, "depth_score": depth,
                     "quiz_score": None, "confidence_rating": None,
                     "has_github_evidence": False, "leetcode_depth": lc_depth,
                     "rationale": rationale})
        if lc_depth is not None:
            rationale_items.append({"skill_id": skill.skill_id, "skill_name": skill.name,
                                    "depth": depth,
                                    "signals": signals_str(skill.depth_score, None, None, False, lc_depth)})
    texts = explain_competencies(rationale_items)
    for r in rows:
        r["rationale"] = texts.get(r["skill_id"], r["rationale"])
    return rows


def fail_interrupted(db: Session) -> int:
    """Startup: jobs a previous process left queued/running will never finish."""
    n = (db.query(models.AdviseJob)
         .filter(models.AdviseJob.status.in_(("queued", "running")))
         .update({"status": "failed", "error": "interrupted by restart",
                  "finished_at": datetime.datetime.utcnow()}, synchronize_session=False))
    db.commit()
    return n


def to_view(job: models.AdviseJob, cached: bool = False) -> AdviseJobView:
    return AdviseJobView(
        job_id=job.id, status=job.status, cached=cached,
        events=json.loads(job.events_json or "[]"),
        result=AdvisorResult.model_validate_json(job.result_json) if job.result_json else None,
        error=job.error, journey_id=job.journey_id)
