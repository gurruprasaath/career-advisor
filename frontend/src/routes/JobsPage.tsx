import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useJobRecommendations } from '../api/jobs'
import { Chip, KpiStrip, Monogram, PageHead, type Tone } from '../components/ui'
import Icon from '../components/icons'
import '../styles/pages.css'

const PAGE_SIZE = 10

function scoreTone(pct: number): Tone {
  return pct >= 70 ? 'green' : pct >= 40 ? 'blue' : 'grey'
}

export default function JobsPage() {
  const { data: jobs, isLoading, error } = useJobRecommendations()
  const [page, setPage] = useState(0)

  if (isLoading) return <PageHead title="Job matches" subtitle="Finding job matches..." />

  if (error) {
    return (
      <>
        <PageHead title="Job matches" />
        <div className="panel">
          <p className="hint">{error instanceof Error ? error.message : String(error)}</p>
          <Link to="/generate" className="primary-button">Generate path <Icon name="chevronRight" size={16} /></Link>
        </div>
      </>
    )
  }

  const list = jobs ?? []
  const totalPages = Math.ceil(list.length / PAGE_SIZE)
  const currentPage = Math.min(page, Math.max(0, totalPages - 1))
  const start = currentPage * PAGE_SIZE
  const pageJobs = list.slice(start, start + PAGE_SIZE)
  const pct = (score: number) => Math.round(score * 100)
  const best = list.length ? Math.max(...list.map((j) => pct(j.score))) : 0
  const bestTone = scoreTone(best)

  return (
    <>
      <PageHead
        title="Job matches"
        subtitle={`${list.length} ${list.length === 1 ? 'posting' : 'postings'} ranked by overlap with your current skills and what you're learning`}
      />
      {list.length > 0 && (
        <KpiStrip items={[
          { label: 'Matches', value: list.length },
          { label: 'Best match', value: `${best}%`, dot: bestTone === 'grey' ? undefined : bestTone },
          { label: 'Strong matches', value: list.filter((j) => pct(j.score) >= 70).length, sub: '70% or higher' },
          { label: 'Companies', value: new Set(list.map((j) => j.company)).size },
        ]} />
      )}
      <div className="list-card">
        {list.length === 0 && <p className="hint" style={{ margin: 6 }}>No matching postings found right now. Try again later.</p>}
        {pageJobs.map((job) => (
          <div className="row job-row" key={job.posting_id}>
            <Monogram text={job.company} small />
            <div style={{ minWidth: 0 }}>
              <div className="row-title">{job.title} <small>{job.company}</small></div>
              <div className="row-desc">{job.location}</div>
              {job.matched_skills.length > 0 && (
                <div className="skill-list">
                  {job.matched_skills.map((s) => <span key={s} className="tag good">{s}</span>)}
                </div>
              )}
            </div>
            <Chip tone={scoreTone(pct(job.score))}>{pct(job.score)}% match</Chip>
            {job.url && (
              <a className="soft-button" href={job.url} target="_blank" rel="noreferrer">
                Apply <Icon name="arrowUpRight" size={15} />
              </a>
            )}
          </div>
        ))}
        {list.length > 0 && (
          <div className="list-foot">
            <span>Showing {start + 1}–{start + pageJobs.length} of {list.length}</span>
            {totalPages > 1 && (
              <div className="pager">
                <span style={{ alignSelf: 'center' }}>Page {currentPage + 1} of {totalPages}</span>
                <button className="secondary-button" onClick={() => setPage(currentPage - 1)} disabled={currentPage === 0}>Previous</button>
                <button className="secondary-button" onClick={() => setPage(currentPage + 1)} disabled={currentPage >= totalPages - 1}>Next</button>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  )
}
