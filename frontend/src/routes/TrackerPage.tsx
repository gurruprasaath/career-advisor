import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useCompetencyHistory, useJourneys, useRecalculateJourney } from '../api/tracker'
import type { TrackerStep, TrackerStepStatus } from '../api/types'
import GithubConnect from '../components/GithubConnect'
import LeetcodeConnect from '../components/LeetcodeConnect'
import CompetencyChart from '../components/CompetencyChart'
import SubtopicList, { CurriculumAttribution } from '../components/SubtopicList'
import StepTracker from '../components/StepTracker'
import { Callout, Chip, Eyebrow, KeyValues, KpiStrip, PageHead, Tabs, type Tone } from '../components/ui'
import Icon from '../components/icons'
import '../styles/tracker.css'

const STATUS: Record<TrackerStepStatus, { label: string; tone: Tone }> = {
  pending: { label: 'Not started', tone: 'grey' },
  in_progress: { label: 'In progress', tone: 'blue' },
  struggling: { label: 'Struggling', tone: 'coral' },
  completed: { label: 'Completed', tone: 'green' },
}

type Filter = 'all' | 'in_progress' | 'struggling' | 'completed'

function formatMinutes(m: number) {
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`
}

export default function TrackerPage() {
  const { data: journeys, isLoading, error } = useJourneys()
  const { data: historyData } = useCompetencyHistory()
  const recalculate = useRecalculateJourney()
  const [journeyId, setJourneyId] = useState<number | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  // undefined = user hasn't touched it yet, so the first active step opens by default.
  const [openId, setOpenId] = useState<number | null | undefined>(undefined)
  const [recalcError, setRecalcError] = useState('')

  if (isLoading) return <p className="hint">Loading your learning paths...</p>
  if (error) return <div className="error-box">{error instanceof Error ? error.message : String(error)}</div>

  const skillNames: Record<string, string> = {}
  journeys?.forEach((j) => j.steps.forEach((s) => { skillNames[s.skill_id] = s.skill_name }))

  // Journeys arrive newest first.
  const journey = journeys?.find((j) => j.id === journeyId) ?? journeys?.[0]
  // The API's joinedload doesn't order steps; display them in path order.
  const steps = [...(journey?.steps ?? [])].sort((a, b) => a.order - b.order)
  const count = (st: TrackerStepStatus) => steps.filter((s) => s.status === st).length
  const done = count('completed')
  const minutes = steps.reduce((n, s) => n + (s.time_spent_minutes || 0), 0)
  const firstActive = ['struggling', 'in_progress', 'pending']
    .map((st) => steps.find((s) => s.status === st)).find(Boolean)
  const activeOpenId = openId === undefined ? firstActive?.id : openId
  const recalculating = recalculate.isPending

  const runRecalculate = async (id: number) => {
    setRecalcError('')
    try {
      await recalculate.mutateAsync(id)
    } catch (e) {
      setRecalcError('Recalculate failed: ' + (e instanceof Error ? e.message : String(e)))
    }
  }

  const side = (
    <aside>
      <CompetencyChart historyData={historyData ?? {}} skillNames={skillNames} />
      <GithubConnect />
      <LeetcodeConnect />
    </aside>
  )

  if (!journey) {
    return (
      <div className="tracker">
        <PageHead title="Your learning tracker" subtitle="Track time, confidence and quiz scores for each step of your path." />
        <div className="workspace">
          <div className="list-card tracker-empty">
            <h2>No learning paths yet</h2>
            <p>Generate a path from your resume, then come back here to log progress on each step.</p>
            <Link className="primary-button" to="/generate">Generate a path <Icon name="chevronRight" size={16} /></Link>
          </div>
          {side}
        </div>
      </div>
    )
  }

  const tabs: { key: Filter; label: string; count: number }[] = [
    { key: 'all', label: 'All', count: steps.length },
    { key: 'in_progress', label: 'In progress', count: count('in_progress') },
    { key: 'struggling', label: 'Struggling', count: count('struggling') },
    { key: 'completed', label: 'Completed', count: done },
  ]
  const matches = (s: TrackerStep) => filter === 'all' || s.status === filter
  const shown = steps.filter(matches).length

  return (
    <div className="tracker">
      <PageHead
        title="Your learning tracker"
        subtitle={`${done} of ${steps.length} steps complete · ${journey.target_role}`}
        actions={<>
          {journeys && journeys.length > 1 && (
            <select aria-label="Learning path" value={journey.id}
                    onChange={(e) => { setJourneyId(Number(e.target.value)); setOpenId(undefined) }}>
              {journeys.map((j) => (
                <option key={j.id} value={j.id}>{j.target_role} · {new Date(j.created_at).toLocaleDateString()}</option>
              ))}
            </select>
          )}
          {count('struggling') > 0 && (
            <button type="button" className="secondary-button" disabled={recalculating}
                    onClick={() => runRecalculate(journey.id)}>
              <Icon name="refresh" size={16} />
              {recalculating ? 'Recalculating...' : 'Recalculate path'}
            </button>
          )}
        </>}
      />
      {recalcError && <div className="error-box">{recalcError}</div>}

      <KpiStrip items={[
        { label: 'Steps complete', dot: 'green', value: done, sub: `of ${steps.length}` },
        { label: 'In progress', dot: 'blue', value: count('in_progress') },
        { label: 'Struggling', dot: 'coral', value: count('struggling') },
        { label: 'Time logged', value: formatMinutes(minutes), sub: `${journey.hours_per_week} h/week plan` },
      ]} />

      <div className="workspace">
        <div>
          <Tabs tabs={tabs} active={filter} onChange={setFilter} label="Filter steps by status" />
          <div className="list-card">
            {shown === 0 && <p className="muted-note">No steps with this status yet.</p>}
            {steps.map((s) => {
              const open = s.id === activeOpenId
              const st = STATUS[s.status] ?? STATUS.pending
              const panelId = `step-${s.id}-panel`
              // Every step stays mounted (hidden when filtered out or collapsed)
              // so a running StepTracker timer survives tab switches.
              return (
                <div key={s.id} className={`step-item ${open ? 'row-open' : ''}`} hidden={!matches(s)}>
                  <button type="button" className="row" aria-expanded={open} aria-controls={panelId}
                          onClick={() => setOpenId(open ? null : s.id)}>
                    <span className={`avatar sm ${st.tone}`} aria-hidden>{s.order}</span>
                    <span>
                      <span className="row-title">
                        {s.skill_name}
                        {s.time_spent_minutes > 0 && <small>{formatMinutes(s.time_spent_minutes)} logged</small>}
                      </span>
                      <span className="row-desc">{s.objective}</span>
                    </span>
                    <Chip tone={st.tone}>{st.label}</Chip>
                    <span className="row-meta">{s.estimated_weeks} wk</span>
                    <span className="row-caret"><Icon name="chevronDown" size={18} /></span>
                  </button>
                  <div id={panelId} hidden={!open}>
                    <StepBody step={s} />
                    <StepTracker step={s} hoursPerWeek={journey.hours_per_week} />
                  </div>
                </div>
              )
            })}
          </div>
          <p className="list-foot">Showing {shown} of {steps.length} steps</p>
          <CurriculumAttribution />
        </div>
        {side}
      </div>
    </div>
  )
}

function StepBody({ step: s }: { step: TrackerStep }) {
  const evidence = s.github_evidence.map((e) => e.repo_name).join(', ')
  return (
    <div className="row-open-grid">
      <div>
        <Eyebrow>Milestone</Eyebrow>
        <p className="step-milestone">{s.milestone}</p>
        <SubtopicList subtopics={s.subtopics ?? []} roadmapUrl={s.roadmap_url ?? ''} />
      </div>
      <div>
        <Eyebrow>Resources</Eyebrow>
        {s.resources.length === 0 ? <p className="muted-note">No resources linked to this step.</p> : (
          <div className="step-resources">
            {s.resources.map((r) => (
              <a key={r.course_id} className="step-resource" href={r.url} target="_blank" rel="noreferrer">
                <span>{r.title}</span>
                <Icon name="external" size={14} />
                <small>{r.provider}{r.free ? ' · Free' : ''}</small>
              </a>
            ))}
          </div>
        )}
      </div>
      <div>
        <Eyebrow>Signals</Eyebrow>
        <KeyValues rows={[
          ['Estimate', `${s.estimated_weeks} wk`],
          ['Last quiz', s.quiz_score != null ? `${s.quiz_score}%` : 'Not taken'],
          ['Confidence', s.confidence_rating != null ? `${s.confidence_rating} of 5` : 'Not rated'],
          ['GitHub evidence', evidence || 'None yet'],
        ]} />
        {s.status === 'struggling' && (
          <div className="step-callout">
            <Callout title="Why this is flagged">
              A quiz score under 50% or a confidence rating of 2 or lower marks a step as struggling.
              Recalculate the path to re-plan the remaining steps around it.
            </Callout>
          </div>
        )}
      </div>
    </div>
  )
}
