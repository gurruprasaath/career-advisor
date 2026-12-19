# Autonomous Career Advisor

Compares a resume with job postings, finds the missing skills and builds a learning plan. The main question behind it: **how do you know an LLM's plan is correct?** So the plan is checked and repaired by code before anyone sees it, and the whole system is measured against simpler alternatives.

**Stack:** Python, FastAPI, LangGraph, ChromaDB, SQLAlchemy, Ollama (qwen2.5 7B, runs locally), React, TypeScript

## Results

24 test cases (role and learner profile pairs), same cases for each system:

| | This system | Single LLM prompt | Popularity list |
|---|---|---|---|
| Top-5 skill gaps covered | **100%** | 42% | 94% |
| Plans that break prerequisite order | **0%** | 21% | 83% |
| Dead course links | 1.5% | 23% | 1.3% |
| Mean time per plan | 22.5 s | 18.0 s | under 0.1 s |

**Can the checker find mistakes?** Four kinds of fault were planted in correct plans. The rules caught 95 of 95 and raised no false alarms on 24 clean plans.

Full numbers, confidence intervals and ablations: [summary.md](backend/eval/results/summary.md).

### What these results do not show

- The cases use synthetic learner profiles, not real users. There is no user study.
- The planted faults match the rules that look for them, so 95 of 95 shows the rules work, not that every possible mistake is found.
- Turning the verifier off changed none of the plan-quality measures on 8 cases, because the planner's output was already clean there. The verifier is a safety net.
- The numbers come from a run on 9 October 2026. Later code changes have not been re-measured.

## How it works

```mermaid
flowchart LR
    R[Resume] --> P[Profile agent<br/>LLM extracts skills]
    J[Job postings] --> M[Market agent<br/>counts demand, keeps evidence]
    P --> G[Skill-gap engine<br/>plain code, no LLM]
    M --> G
    G --> C[Planner<br/>RAG over course catalogue]
    C --> V[Verifier<br/>rules check and repair]
    V -->|pass| L[Learning plan]
    V -->|revise once| C
```

Decisions worth reading the code for:

- **Gaps are calculated, not guessed.** A 111-skill taxonomy with prerequisites makes the result repeatable. [`gap_engine.py`](backend/app/core/gap_engine.py)
- **Rules decide, the LLM advises.** Rules check order, coverage, time and sources, then repair the plan or set a step aside. The LLM judge's scores are advice only. [`plan_rules.py`](backend/app/core/plan_rules.py), [`plan_repair.py`](backend/app/core/plan_repair.py), [`verifier_agent.py`](backend/app/agents/verifier_agent.py)
- **The LLM cannot add a course.** Courses come from a catalogue by vector search. [`vectorstore.py`](backend/app/core/vectorstore.py)
- **Slow LLM work runs as a job.** Progress is saved at each step, finished results are cached, and a failed run is never stored as a success. [`jobs.py`](backend/app/core/jobs.py)

## Run it

Needs Python 3.13, Node 20+ and [Ollama](https://ollama.com). No API key.

```powershell
ollama pull qwen2.5:7b-instruct
cd backend
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
cd ..\frontend
npm install
cd ..
.\start.ps1
```

Then open http://localhost:5173.

### Tests

```powershell
cd backend
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -q
```

The tests need no model and no network.

### Job data

The repository ships **synthetic** postings (`JOB_PROVIDER=sample`). The evaluation used a dated snapshot of 50 real postings per role. Those are other companies' adverts, so they are not included, which means the exact numbers above cannot be reproduced from this repository alone. To make your own snapshot, install `requirements-scrape.txt`, run `python -m scripts.refresh_snapshot` from `backend`, and set `JOB_PROVIDER=snapshot`. Check each job site's terms first.

## Background

Final-year B.Tech project. The starting point was *EduPlanner: LLM-Based Multiagent Systems for Customized and Intelligent Instructional Design* (IEEE Transactions on Learning Technologies, 2025).

Built with help from AI coding tools; the commit history shows where.
