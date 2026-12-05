import logging
from ..core.llm import LLMUnavailable, chat_json
from ..schemas import ResumeReviewResult

log = logging.getLogger(__name__)

REVIEW_PROMPT = """You are an expert career coach and resume reviewer. Review the following resume text against the target role "{role}".

Provide a structured, qualitative review highlighting:
- Strengths: What the candidate is doing well (e.g. strong impact statements, good tech stack).
- Weaknesses: Areas lacking depth, missing keywords, or weak formatting.
- Formatting feedback: How they can structure or write the resume better.
- Overall impression: A short concluding paragraph.

Resume Text:
\"\"\"{text}\"\"\"
"""

def review_resume(resume_text: str, target_role: str) -> tuple[ResumeReviewResult | None, list[str]]:
    notes: list[str] = []
    try:
        return chat_json(REVIEW_PROMPT.format(text=resume_text, role=target_role), ResumeReviewResult), notes
    except LLMUnavailable as e:
        notes.append(f"Review agent skipped due to LLM unavailability: {e}")
        return None, notes
    except Exception as e:
        log.warning("review LLM extraction failed: %s", e)
        notes.append("Resume feedback wasn't available for this run — please try again.")
        return None, notes
