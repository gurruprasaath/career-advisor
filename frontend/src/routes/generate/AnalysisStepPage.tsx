import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAdviseJob, useStartAdvise } from '../../api/advise'
import type { AdviseJobView, JobEvent } from '../../api/types'
import AgentTerminal from '../../components/AgentTerminal'
import { Chip, Monogram, PageHead, type Tone } from '../../components/ui'
import WizardSteps from './WizardSteps'
import { loadWizardState, saveWizardState } from './wizardStorage'

// Mirrors the node order in backend/app/core/graph.py (verify may loop back to plan).
const STAGES = [
  { key: 'profile', label: 'Profile agent', about: 'Extracts and levels your skills' },
  { key: 'review', label: 'Resume review', about: 'Reviews your resume against the role' },
  { key: 'market', label: 'Market demand', about: 'Analyses job postings for the role' },
  { key: 'gap', label: 'Skill gaps', about: 'Compares your levels with what the role needs' },
  { key: 'plan', label: 'Learning plan', about: 'Drafts your learning path' },
  { key: 'verify', label: 'Verifier', about: 'Checks the plan and can send it back for revision' },
]
const PLAN_IDX = STAGES.findIndex((s) => s.key === 'plan')

type StageState = 'done' | 'running' | 'waiting'
const TONE: Record<StageState, Tone> = { done: 'green', running: 'blue', waiting: 'grey' }

/** Each graph node emits its own progress messages, then "<node> done" once it returns. */
function stageStates(events: JobEvent[], status: AdviseJobView['status']): StageState[] {
  const last = events[events.length - 1]
  const lastIdx = last ? STAGES.findIndex((s) => s.key === last.stage) : -1
  // after a node's "done" the next node is the one working
  let runIdx = !last ? (status === 'running' ? 0 : -1) : last.msg === 'done' ? lastIdx + 1 : lastIdx
  // verify emits "revision N requested" then "verify done"; the graph then loops back to plan
  if (last?.stage === 'verify' && last.msg === 'done'
      && /^revision \d+ requested$/.test(events[events.length - 2]?.msg ?? '')) runIdx = PLAN_IDX
  const active = status === 'queued' || status === 'running'
  return STAGES.map((_, i) =>
    status === 'done' || i < runIdx ? 'done' : i === runIdx && active ? 'running' : 'waiting')
}

export default function AnalysisStepPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const jobId = params.get('job')
  const start = useStartAdvise()
  const started = useRef(false)
  const [cached, setCached] = useState(false) // only the POST response carries the real flag
  const { profileInput, role } = loadWizardState()
  const { data: job, error } = useAdviseJob(jobId)

  const fail = (message: string) => {
    saveWizardState({ jobId: undefined }) // a stale id must not resume into a dead job
    navigate('/generate/role', { replace: true, state: { error: message } })
  }

  useEffect(() => {
    if (jobId) return
    if (!profileInput || !role) {
      navigate('/generate/profile', { replace: true })
      return
    }
    if (started.current) return // guards against StrictMode's dev-mode double-invoke
    started.current = true
    start.mutateAsync({ ...profileInput, target_role: role })
      .then((j) => {
        setCached(j.cached)
        saveWizardState({ jobId: j.job_id })
        navigate(`/generate/analysis?job=${j.job_id}`, { replace: true })
      })
      .catch((e) => fail(e instanceof Error ? e.message : String(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  useEffect(() => {
    if (job?.status === 'done') navigate(`/generate/results?job=${job.job_id}`, { replace: true })
    else if (job?.status === 'failed') fail(job.error ?? 'Analysis failed')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status])

  useEffect(() => {
    if (error) fail(error.message)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [error])

  if (!jobId && (!profileInput || !role)) return null

  const events = job?.events ?? []
  const status = job?.status ?? 'queued'
  const states = stageStates(events, status)

  return (
    <>
      <WizardSteps current={2} />
      <PageHead title="Analysing your profile"
        subtitle={`Six stages run in order${role ? ` for ${role}` : ''}; the verifier can send the plan back for revision.`} />
      <div className="workspace">
        <ol className="list-card stage-list" aria-label="Pipeline stages">
          {STAGES.map((s, i) => {
            const own = events.filter((e) => e.stage === s.key)
            const news = own.filter((e) => e.msg !== 'done')
            return (
              <li className="row" key={s.key}>
                <Monogram text={s.label} tone={TONE[states[i]]} />
                <div>
                  <div className="row-title">{s.label}</div>
                  <div className="row-desc">{news.length ? news[news.length - 1].msg : s.about}</div>
                </div>
                <Chip tone={TONE[states[i]]}>{states[i]}</Chip>
                <span className="row-meta">{own.length ? `${own[own.length - 1].t.toFixed(1)}s` : ''}</span>
              </li>
            )
          })}
        </ol>
        <AgentTerminal events={events} status={status} cached={cached} />
      </div>
    </>
  )
}
