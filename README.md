# Autonomous Career Advisor

A multi-agent LLM system for **skill gap analysis and learning path generation**.
Final year project — Education + Career Planning domain.

Base paper: *EduPlanner: LLM-Based Multiagent Systems for Customized and Intelligent
Instructional Design* (IEEE Transactions on Learning Technologies, 2025). See
`Career_Advisor_Project_Analysis.docx` for the full gap analysis and novelty argument.

## Architecture

```
             ┌─────────────────┐      ┌──────────────────┐
 resume ───► │ Profile Agent   │      │ Market Demand    │ ◄─── job postings
             │ (LLM extract +  │      │ Agent (RAG over  │      (sample / Adzuna)
             │  taxonomy map)  │      │  postings, with  │
             └────────┬────────┘      │  evidence trail) │
                      │               └────────┬─────────┘
                      ▼                        ▼
             ┌────────────────────────────────────┐
             │ Skill-Gap Engine (deterministic:   │
             │ taxonomy set-difference, priority  │
             │ = demand share × mastery gap)      │
             └────────────────┬───────────────────┘
                              ▼
             ┌─────────────────────────┐   revise    ┌──────────────────────┐
             │ Curriculum Planner      │ ◄────────── │ Verifier/Critic      │
             │ (LLM objectives over    │ ──────────► │ (FGCR rubric: Feasi- │
             │  retrieved courses +    │   verify    │ bility, Groundedness,│
             │  prerequisite topology) │             │ Coverage, Realism)   │
             └─────────────────────────┘             └──────────┬───────────┘
                                                          pass  ▼
                                                        learning path
```

Orchestrated with **LangGraph** (plan → verify → revise loop, max 1 revision).
LLM: local **Ollama** (`qwen2.5:7b-instruct`, one model for every agent).
Embeddings/RAG: **ChromaDB** with built-in ONNX MiniLM (no GPU, no key needed).

### Research contributions (vs. base paper & related work)

| Contribution | Gap it addresses |
|---|---|
| Live-capable Market Demand Agent with per-skill evidence (posting IDs) | EduPlanner has no market dimension; GenMentor uses a static LinkedIn snapshot |
| Deterministic taxonomy-anchored gap engine (auditable, not prompt-guessed) | GenMentor's LLM-judged gaps; EduPlanner's subject-locked Skill-Tree |
| Blocking verifier: FGCR rule checks decide and repair the plan in code; unrepairable steps are set aside with a reason; the LLM critique is advice only | We found no prior work in the cited systems that checks and repairs a generated plan before delivering it |
| Resources retrieved from a catalog — the LLM can never invent a course | Hallucinated-resource failure mode |
| Graceful no-LLM degradation (keyword extraction, rule-only verification) | Cost/robustness concerns raised in EduPlanner |

## Setup

Windows laptop, everything local (no cloud LLM).

1. Install Python 3.13, Node 18+, and [Ollama](https://ollama.com).
2. Pull the model: `ollama pull qwen2.5:7b-instruct`
3. Backend env and venv:

```powershell
cd backend
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env          # ports 8701 / 5173 live here
cd ..\frontend; npm install; cd ..
```

4. Start everything: `.\start.ps1` (add `-Ngrok` to also open a tunnel; needs `NGROK_DOMAIN` in `backend/.env`).

The script checks the venv, that Ollama is up with the model installed, and that
the backend (`PORT`, 8701) and frontend (`FRONTEND_PORT`, 5173) ports are free. If a
port is taken it names the owning process and stops; it never kills anything. It
starts the backend and frontend in their own windows, waits for `/api/health`, and
opens the browser. Close the two windows to stop.

### Tests (offline)

```bash
cd backend && .venv\Scripts\python -m pytest tests/ -v
cd frontend && npm test && npm run typecheck
```

## Health

`GET /api/health` always returns 200 with `status`: `ok` when Ollama is reachable with the model installed and the database
answers, `degraded` otherwise (the body shows which part, plus model, prompt/taxonomy
versions and snapshot info). Through the
dev proxy: `Invoke-RestMethod http://localhost:5173/api/health`.

## Data

- `backend/app/data/postings/` — the default job source (`JOB_PROVIDER=snapshot`):
  a frozen, dated snapshot of real postings (as of 2026-10-08), one file per role,
  so everything runs offline and results are reproducible. Live sources are
  optional: `JOB_PROVIDER=adzuna` (API keys in `.env`) or `JOB_PROVIDER=jobspy`.
- `backend/app/data/skills_taxonomy.json` and `skill_subtopics.json` — the skill
  list (aliases, category, prerequisite DAG) and each skill's ordered sub-topics.
  It grows from the postings: `skill_growth` proposes missing tools, you decide.
- `backend/app/data/catalog/` — dated course catalog snapshots built by
  `catalog_refresh` (Microsoft Learn, NPTEL, freeCodeCamp, YouTube), on top of
  `courses_sample.json`. Pin one for the demo with `CATALOG_PIN`.

### Keeping the data current (monthly, from `backend/`)

1. `python -m scripts.refresh_snapshot --force` — new postings snapshot.
2. `python -m app.core.skill_growth` — proposes skills the postings ask for and the
   list lacks (about 15 minutes on the local model). Proposals, with evidence, go to
   `app/data/skill_proposals.json`.
3. In that file set each proposal's `"decision"` to `"add"` or `"reject"`; edit the
   draft first if needed. Fix anything listed under `"problems"`.
4. `python -m app.core.skill_growth --apply` — adds the approved skills; rejected
   ones are remembered and never proposed again.
5. `python -m app.core.catalog_refresh` — finds courses for the new skills.
6. Restart the backend, run the tests, commit.

## API

- `GET /api/health` — status, LLM availability, collection counts
- `GET /api/roles` — roles the current job provider can serve
- `POST /api/advise` — `{resume_text, target_role, hours_per_week, education}`
  → full `AdvisorResult` (profile, demand with evidence, gap report, verified path, FGCR critique)
