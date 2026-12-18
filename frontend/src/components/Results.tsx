import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import PathGraph from './PathGraph'
import SubtopicList, { CurriculumAttribution } from './SubtopicList'
import Icon from './icons'
import { useHealth } from './HealthPill'
import {
  Callout, Chip, ColumnChart, Eyebrow, KeyValues, KpiStrip, Monogram, PageHead, SideCard, Tabs,
  type Kpi, type Tone,
} from './ui'
import { useJobRecommendations } from '../api/jobs'
import { useInterviewTips } from '../api/interview'
import type {
  AdvisorResult, FGCRCritique, JobEvent, LearningPath, MarketDemandProfile, PathStep,
  ResumeReviewResult, SetAsideStep, SkillGap, StudentProfile,
} from '../api/types'
import '../styles/results.css'

const GAP_LIMIT = 8
const EVENT_LIMIT = 6

const pctOf = (share: number) => Math.round(share * 100)
const passText = (n: number) => `${n} steps pass all rule checks`
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

type Tier = { label: string; tone: Tone }
function tierOf(priority: number, maxP: number): Tier {
  if (priority >= 0.66 * maxP) return { label: 'High priority', tone: 'coral' }
  if (priority >= 0.33 * maxP) return { label: 'Medium', tone: 'amber' }
  return { label: 'Low', tone: 'grey' }
}

/** Expandable list row: header is a real button, body is the raised card under it. */
function ExpandRow({ id, open, onToggle, avatar, title, desc, chip, meta, children }: {
  id: string; open: boolean; onToggle: () => void
  avatar: ReactNode; title: ReactNode; desc: ReactNode; chip: ReactNode; meta?: ReactNode; children: ReactNode
}) {
  return (
    <div className={`res-item ${open ? 'row-open' : ''}`}>
      <button type="button" className="row" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        {avatar}
        <span>
          <span className="row-title">{title}</span>
          <span className="row-desc">{desc}</span>
        </span>
        {chip}
        <span className="row-meta">{meta}</span>
        <span className="row-caret"><Icon name="chevronDown" size={18} /></span>
      </button>
      {open && <div id={id}>{children}</div>}
    </div>
  )
}

function ResourceLinks({ step, trackerLink }: { step: PathStep | undefined; trackerLink: boolean }) {
  const resources = step?.resources ?? []
  if (resources.length === 0 && !trackerLink) return null
  return (
    <div className="row-open-actions">
      {resources.map((r, i) => (
        <a key={r.course_id} className={`${i === 0 ? 'soft-button' : 'secondary-button'} res-btn`}
          href={r.url} target="_blank" rel="noreferrer">
          {r.title}{r.free ? ' (free)' : ''}
          <Icon name="external" size={16} />
          <span className="sr-only">(opens in a new tab)</span>
        </a>
      ))}
      {trackerLink && (
        <Link to="/tracker" className="link-button res-btn res-push">
          Open in tracker <Icon name="chevronRight" size={16} />
        </Link>
      )}
    </div>
  )
}

type GapSort = 'priority' | 'demand'

function GapsTab({ result, trackerLink, sort }: { result: AdvisorResult; trackerLink: boolean; sort: GapSort }) {
  const { gap_report: report, demand, path } = result
  const base = useId()
  const byPriority = [...report.gaps].sort((a, b) => b.priority - a.priority)
  const [open, setOpen] = useState<string | null>(byPriority[0]?.skill_id ?? null)
  const [showAll, setShowAll] = useState(false)

  if (report.gaps.length === 0) {
    return <p className="res-empty">No skill gaps: every role skill is already at market level.</p>
  }

  const maxP = Math.max(...report.gaps.map((g) => g.priority), 0.001)
  const sorted = sort === 'priority' ? byPriority : [...report.gaps].sort((a, b) => b.demand_share - a.demand_share)
  const shown = showAll ? sorted : sorted.slice(0, GAP_LIMIT)
  const role = report.target_role || result.profile.target_role

  const body = (g: SkillGap) => {
    const step = path?.steps.find((s) => s.skill_id === g.skill_id)
    const postings = demand.skills.find((s) => s.skill_id === g.skill_id)?.frequency
    const rows: [string, ReactNode][] = [['Demand share', `${pctOf(g.demand_share)}%`]]
    if (postings != null) rows.push(['Postings mentioning it', postings])
    rows.push(['Your level', cap(g.current_level)], ['Required level', cap(g.required_level)],
      ['Priority score', g.priority.toFixed(2)])
    return (
      <>
        <div className="row-open-grid">
          <div>
            <Eyebrow>Planned step</Eyebrow>
            {step ? (
              <>
                <p className="res-big">{step.objective}</p>
                <p className="res-milestone"><Icon name="flag" size={16} />{step.milestone}</p>
                <p className="res-muted">{step.estimated_weeks} weeks, step {step.order} of {path!.steps.length}</p>
              </>
            ) : <p className="res-big">Not covered in this plan</p>}
          </div>
          <div>
            <Eyebrow>Market evidence</Eyebrow>
            <KeyValues rows={rows} />
          </div>
          <div>
            <Callout title="Why this matters">
              {pctOf(g.demand_share)}% of {role} postings ask for {g.name} and you're {g.gap_size}{' '}
              level{g.gap_size === 1 ? '' : 's'} short.
            </Callout>
            <p className="res-muted res-gap-top">Priority = market demand × size of your gap.</p>
          </div>
        </div>
        <ResourceLinks step={step} trackerLink={trackerLink} />
      </>
    )
  }

  return (
    <>
      {shown.map((g, i) => {
        const tier = tierOf(g.priority, maxP)
        const step = path?.steps.find((s) => s.skill_id === g.skill_id)
        return (
          <ExpandRow key={g.skill_id} id={`${base}-gap-${i}`} open={open === g.skill_id}
            onToggle={() => setOpen(open === g.skill_id ? null : g.skill_id)}
            avatar={<Monogram text={g.name} tone={tier.tone} />}
            title={<>{g.name}<small>{g.current_level} → {g.required_level}</small></>}
            desc={step?.objective ?? 'Not covered in this plan'}
            chip={<Chip tone={tier.tone}>{tier.label}</Chip>}
            meta={`${pctOf(g.demand_share)}% of postings`}>
            {body(g)}
          </ExpandRow>
        )
      })}
      {sorted.length > GAP_LIMIT && (
        <div className="res-foot">
          <span>Showing {shown.length} of {sorted.length}</span>
          <button type="button" className="link-button" onClick={() => setShowAll(!showAll)}>
            {showAll ? 'Show fewer' : 'Show all gaps'}
          </button>
        </div>
      )}
    </>
  )
}

function PathTab({ path }: { path: LearningPath | null }) {
  const base = useId()
  const [open, setOpen] = useState<string | null>(null)
  if (!path) return <p className="res-empty">No learning path was generated for this run.</p>
  return (
    <>
      {path.steps.map((s, i) => (
        <ExpandRow key={s.skill_id} id={`${base}-step-${i}`} open={open === s.skill_id}
          onToggle={() => setOpen(open === s.skill_id ? null : s.skill_id)}
          avatar={<span className="avatar grey res-order" aria-hidden>{s.order}</span>}
          title={s.skill_name}
          desc={s.objective}
          chip={<Chip tone="blue">{s.estimated_weeks} wk</Chip>}
          meta={`${s.resources.length} resource${s.resources.length === 1 ? '' : 's'}`}>
          <div className="row-open-grid">
            <div>
              <Eyebrow>Milestone</Eyebrow>
              <p className="res-milestone res-big"><Icon name="flag" size={18} />{s.milestone}</p>
            </div>
            <div>
              <Eyebrow>Sub-topics</Eyebrow>
              {(s.subtopics?.length || s.roadmap_url)
                ? <SubtopicList subtopics={s.subtopics ?? []} roadmapUrl={s.roadmap_url ?? ''} />
                : <p className="res-muted">None listed for this skill.</p>}
            </div>
            <div>
              <Eyebrow>Resources</Eyebrow>
              {s.resources.length > 0 ? (
                <ul className="res-links">
                  {s.resources.map((r) => (
                    <li key={r.course_id}>
                      <a href={r.url} target="_blank" rel="noreferrer">
                        {r.title} <Icon name="external" size={14} />
                        <span className="sr-only">(opens in a new tab)</span>
                      </a>
                      <span className="res-muted"> {r.provider}{r.free ? ', free' : ''}</span>
                    </li>
                  ))}
                </ul>
              ) : s.roadmap_url ? (
                <p className="res-muted">
                  No checked course in the catalog yet.{' '}
                  <a href={s.roadmap_url} target="_blank" rel="noreferrer">
                    Follow the roadmap.sh guide <Icon name="external" size={14} />
                    <span className="sr-only">(opens in a new tab)</span>
                  </a>
                </p>
              ) : <p className="res-muted">None listed for this skill.</p>}
            </div>
          </div>
        </ExpandRow>
      ))}
      <div className="res-attrib"><CurriculumAttribution /><CatalogDate /></div>
    </>
  )
}

function CatalogDate() {
  const asOf = useHealth().data?.catalog?.as_of
  return (
    <p className="hint">
      {asOf ? `Course catalog as of ${asOf}` : 'Course catalog: hand-picked list'}. Courses from
      Microsoft Learn, NPTEL (CC BY-NC-SA), freeCodeCamp, YouTube and the authors' picks; every
      link was checked when the catalog was built.
    </p>
  )
}

function StrengthsTab({ strengths, profile }: { strengths: string[]; profile: StudentProfile }) {
  return (
    <>
      {strengths.length === 0 && <p className="res-empty">No role skills at market level yet.</p>}
      {strengths.map((s) => (
        <div className="res-item" key={s}>
          <div className="row static">
            <Monogram text={s} tone="green" />
            <span className="row-title">{s}</span>
            <Chip tone="green">At market level</Chip>
          </div>
        </div>
      ))}
      {profile.skills.length > 0 && (
        <div className="res-profile">
          <Eyebrow>Skills extracted from your resume ({profile.skills.length})</Eyebrow>
          <div className="kv">
            {profile.skills.map((s) => (
              <div className="kv-row" key={s.skill_id} title={s.evidence}>
                <span>{s.name}</span>
                <span>{s.level} · {s.depth_score}/10</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

function DemandCard({ demand, gapIds }: { demand: MarketDemandProfile; gapIds: Set<string> }) {
  const top = demand.skills.slice(0, 7)
  return (
    <SideCard title="Market demand" aside={`${demand.postings_analysed} postings`}>
      {top.length > 0 ? (
        <>
          <div className="chart-legend">
            <span><i style={{ background: 'var(--chart-bar)' }} />Demand share</span>
            <span><i style={{ background: 'var(--chart-cap)' }} />You have a gap</span>
          </div>
          <ColumnChart label={`Share of ${demand.target_role} postings asking for each of the top skills`}
            items={top.map((s) => ({
              key: s.skill_id, label: s.name, value: s.share, cap: gapIds.has(s.skill_id),
              title: `${s.name}: ${pctOf(s.share)}% of postings. Evidence: ${s.posting_ids.join(', ')}`,
            }))} />
          <div className="kv res-demand">
            {top.map((s) => (
              <div className="kv-row" key={s.skill_id} title={`Evidence: ${s.posting_ids.join(', ')}`}>
                <span>{s.name}</span><span>{pctOf(s.share)}%</span>
              </div>
            ))}
          </div>
        </>
      ) : <p className="res-muted">No posting data for this role.</p>}
      <p className="res-muted res-gap-top">
        Job data: {demand.postings_analysed} postings, {demand.source}, as of {demand.as_of ?? 'unknown date'}
      </p>
    </SideCard>
  )
}

function ActivityCard({ events }: { events: JobEvent[] }) {
  if (events.length === 0) return null
  const latest = events.slice(-EVENT_LIMIT).reverse()
  return (
    <SideCard title="Agent activity" aside={`${events[events.length - 1].t.toFixed(1)}s total`}>
      <div className="feed">
        {latest.map((e, i) => (
          <div className="feed-item" key={i}>
            <Monogram text={e.stage} tone="blue" small />
            <div>
              <div className="feed-title">{cap(e.stage.replace(/_/g, ' '))}</div>
              <div className="feed-sub">{e.msg}</div>
            </div>
            <span className="feed-time">{e.t.toFixed(1)}s</span>
          </div>
        ))}
      </div>
      {events.length > latest.length && (
        <p className="res-muted res-gap-top">Latest {latest.length} of {events.length} events</p>
      )}
    </SideCard>
  )
}

function VerifierCard({ critique, revisions, steps, repairs }: {
  critique: FGCRCritique | null; revisions: number; steps: number; repairs: string[]
}) {
  if (!critique) return null
  return (
    <SideCard title="Verifier" aside={<Chip tone={critique.passed ? 'green' : 'coral'}>{critique.passed ? 'Rules passed' : 'Needs attention'}</Chip>}>
      <KeyValues rows={[
        ...(critique.passed ? [['Checked', passText(steps)] as [string, string]] : []),
        ['Revision loops', revisions],
      ]} />
      {repairs.length > 0 && (
        <><Eyebrow>Repaired</Eyebrow><ul className="res-list">{repairs.map((r, i) => <li key={i}>{r}</li>)}</ul></>
      )}
      <Eyebrow>Reviewer's opinion (advice)</Eyebrow>
      <KeyValues rows={[
        ['Feasibility', `${critique.feasibility.toFixed(1)} / 5`],
        ['Groundedness', `${critique.groundedness.toFixed(1)} / 5`],
        ['Coverage', `${critique.coverage.toFixed(1)} / 5`],
        ['Realism', `${critique.realism.toFixed(1)} / 5`],
      ]} />
      {critique.issues.length > 0 && (
        <ul className="res-list">{critique.issues.map((i, k) => <li key={k}>{i}</li>)}</ul>
      )}
    </SideCard>
  )
}

function SetAsideCard({ items }: { items: SetAsideStep[] }) {
  if (items.length === 0) return null
  return (
    <SideCard title="Set aside">
      {items.map((it) => (
        <div className="res-item" key={it.skill_id}>
          <div className="row-title">{it.skill_name}</div>
          <p className="res-muted">{it.reason}</p>
          {it.roadmap_url && (
            <a href={it.roadmap_url} target="_blank" rel="noreferrer">
              Roadmap <Icon name="external" size={14} />
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          )}
        </div>
      ))}
    </SideCard>
  )
}

function ResumeCard({ review }: { review: ResumeReviewResult | null }) {
  if (!review) return null
  return (
    <SideCard title="Resume feedback">
      <p className="res-quote">{review.overall_impression}</p>
      {review.strengths.length > 0 && (
        <><Eyebrow>Strengths</Eyebrow><ul className="res-list">{review.strengths.map((s, i) => <li key={i}>{s}</li>)}</ul></>
      )}
      {review.weaknesses.length > 0 && (
        <><Eyebrow>Areas to improve</Eyebrow><ul className="res-list">{review.weaknesses.map((s, i) => <li key={i}>{s}</li>)}</ul></>
      )}
      {review.formatting_feedback && <p className="res-muted"><strong>Formatting:</strong> {review.formatting_feedback}</p>}
    </SideCard>
  )
}

function InterviewTipsCard({ journeyId }: { journeyId?: number }) {
  const { data: tips, error } = useInterviewTips(journeyId)
  const empty = tips && !tips.focus_topics.length && !tips.common_questions.length && !tips.advice
  return (
    <SideCard title="Interview tips">
      {(error || empty) && <p className="res-muted">No interview tips available for this path yet.</p>}
      {tips && !empty && (
        <>
          {tips.focus_topics.length > 0 && (
            <div className="res-chips">{tips.focus_topics.map((t) => <Chip key={t} tone="blue">{t}</Chip>)}</div>
          )}
          {tips.common_questions.length > 0 && (
            <ul className="res-list">{tips.common_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
          )}
          {tips.advice && <p className="res-advice">{tips.advice}</p>}
        </>
      )}
    </SideCard>
  )
}

function RecommendedJobsCard({ journeyId }: { journeyId?: number }) {
  const { data: jobs, error } = useJobRecommendations(journeyId)
  return (
    <SideCard title="Recommended jobs">
      {error && <p className="res-muted">No job matches available for this path yet.</p>}
      {jobs && jobs.length === 0 && <p className="res-muted">No matching postings found right now.</p>}
      {jobs && jobs.length > 0 && (
        <div className="feed">
          {jobs.slice(0, 5).map((job) => (
            <div className="feed-item" key={job.posting_id}>
              <Monogram text={job.company} small />
              <div>
                <div className="feed-title">{job.title} — {job.company}</div>
                <div className="feed-sub">{job.location}</div>
              </div>
              <div className="res-feed-right">
                <Chip tone="green">{Math.round(job.score * 100)}% match</Chip>
                {job.url && (
                  <a className="res-apply" href={job.url} target="_blank" rel="noreferrer"
                    aria-label={`Apply for ${job.title} at ${job.company} (opens in a new tab)`}>
                    Apply <Icon name="external" size={14} />
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      <Link to="/jobs" className="link-button res-btn res-gap-top">
        See all matches <Icon name="chevronRight" size={16} />
      </Link>
    </SideCard>
  )
}

type TabKey = 'gaps' | 'path' | 'strengths'

export default function Results({ result, journeyId, onRestart, events = [] }: {
  result: AdvisorResult; journeyId?: number | null; onRestart: () => void; events?: JobEvent[]
}) {
  const jid = journeyId ?? undefined
  const [tab, setTab] = useState<TabKey>('gaps')
  const [sort, setSort] = useState<GapSort>('priority')
  const { gap_report: report, path, critique, profile } = result

  const matched = report.strengths.length
  const gaps = report.gaps.length
  const total = matched + gaps
  const pct = total > 0 ? Math.round((matched / total) * 100) : 0
  const maxP = Math.max(...report.gaps.map((g) => g.priority), 0.001)
  const high = report.gaps.filter((g) => g.priority >= 0.66 * maxP).length
  const role = report.target_role || profile.target_role

  const kpis: Kpi[] = [{ label: 'Skills found', value: profile.skills.length }]
  if (total > 0) kpis.push({ label: 'At market level', dot: 'green', value: `${pct}%`, sub: `${matched} of ${total}` })
  kpis.push({
    label: 'Gaps to close', dot: 'coral', value: gaps,
    ...(gaps > 0 && { sub: `${high} high priority`, subTone: 'coral' as const }),
  })
  if (path) kpis.push({ label: 'Plan length', value: `${path.total_weeks} wk`, sub: `${path.steps.length} steps` })
  if (critique) {
    const avg = (critique.feasibility + critique.groundedness + critique.coverage + critique.realism) / 4
    kpis.push({
      label: "Reviewer's score", value: `${avg.toFixed(1)}/5`, sub: 'advice',
    })
  }

  const subtitle = [
    total > 0 && `${matched} of ${total} role skills already at market level`,
    critique && critique.passed && passText(path?.steps.length ?? 0),
  ].filter(Boolean).join(' · ')

  const tabs = [
    { key: 'gaps' as const, label: 'Skill gaps', count: gaps },
    { key: 'path' as const, label: 'Learning path', count: path?.steps.length ?? 0 },
    { key: 'strengths' as const, label: 'Strengths', count: matched },
  ]

  return (
    <div className="results">
      <PageHead
        title={`Your ${role} path`}
        subtitle={subtitle}
        actions={
          <>
            <button type="button" className="secondary-button" onClick={onRestart}>↺ Start over</button>
            {jid != null && (
              <Link to="/tracker" className="primary-button res-btn">
                Track this path <Icon name="arrowUpRight" size={16} />
              </Link>
            )}
          </>
        }
      />
      {result.notes.map((n, i) => <div className="note" key={i}><Icon name="alert" size={18} />{n}</div>)}
      <KpiStrip items={kpis} />

      <div className="workspace">
        <div>
          <div className="res-tabrow">
            <Tabs label="Results sections" tabs={tabs} active={tab} onChange={setTab} />
            {tab === 'gaps' && gaps > 1 && (
              <select aria-label="Sort skill gaps" value={sort} onChange={(e) => setSort(e.target.value as GapSort)}>
                <option value="priority">By priority</option>
                <option value="demand">By market demand</option>
              </select>
            )}
          </div>
          <div className="list-card res-panel" role="tabpanel" aria-label={tabs.find((t) => t.key === tab)!.label}>
            {tab === 'gaps' && <GapsTab result={result} trackerLink={jid != null} sort={sort} />}
            {tab === 'path' && <PathTab path={path} />}
            {tab === 'strengths' && <StrengthsTab strengths={report.strengths} profile={profile} />}
          </div>
          {tab === 'path' && <PathGraph path={path} />}
        </div>
        <aside>
          <DemandCard demand={result.demand} gapIds={new Set(report.gaps.map((g) => g.skill_id))} />
          <ActivityCard events={events} />
          <VerifierCard critique={critique} revisions={result.revisions_used}
            steps={path?.steps.length ?? 0} repairs={result.repairs ?? []} />
          <SetAsideCard items={result.set_aside ?? []} />
          <ResumeCard review={result.resume_review} />
          <InterviewTipsCard journeyId={jid} />
          <RecommendedJobsCard journeyId={jid} />
        </aside>
      </div>
    </div>
  )
}
