import { useState } from 'react'
import { useLeetcodeSummary, useSyncLeetcode } from '../api/leetcode'
import type { LeetcodeInsights } from '../api/types'
import { Chip, Eyebrow, SideCard } from './ui'

export default function LeetcodeConnect() {
  const [username, setUsername] = useState('')
  const { data: summary } = useLeetcodeSummary()
  const syncLeetcode = useSyncLeetcode()

  const sync = () => {
    if (!username.trim()) return
    syncLeetcode.mutate(username.trim())
  }

  return (
    <SideCard title="LeetCode">
      <p className="connect-hint">We read your public LeetCode stats as evidence of problem-solving skill. No login required.</p>
      <form className="connect-form" onSubmit={(e) => { e.preventDefault(); sync() }}>
        <input className="input-field" placeholder="LeetCode username" aria-label="LeetCode username" value={username}
               onChange={(e) => setUsername(e.target.value)} />
        <button type="submit" className="secondary-button" disabled={syncLeetcode.isPending}>
          {syncLeetcode.isPending ? 'Syncing...' : 'Sync'}
        </button>
      </form>
      {syncLeetcode.error && <p className="connect-status error" role="alert">{syncLeetcode.error.message}</p>}
      {summary && (
        <div className="lc-summary">
          <div className="lc-user">
            <strong>{summary.username}</strong>
            <span className="lc-counts">{`Easy ${summary.easy} · Medium ${summary.medium} · Hard ${summary.hard}`}</span>
          </div>
          <p className="lc-depth">
            {summary.dsa_depth !== null ? `DSA depth ${summary.dsa_depth}/10` : 'No solved problems yet'}
          </p>
          {summary.insights && <Insights ins={summary.insights} />}
          {!summary.insights && summary.weak_topics.length > 0 && (
            <div className="lc-topics">
              <Eyebrow>Practice next</Eyebrow>
              <div className="lc-chips">
                {summary.weak_topics.map((t) => <Chip key={t}>{t}</Chip>)}
              </div>
            </div>
          )}
          {summary.synced_at && (
            <p className="connect-status">Last synced {new Date(summary.synced_at).toLocaleString()}</p>
          )}
        </div>
      )}
    </SideCard>
  )
}

const STATUS_COLOR = { weak: 'var(--danger)', building: 'var(--warning)', strong: 'var(--success)' }

function Insights({ ins }: { ins: LeetcodeInsights }) {
  const g = ins.growth
  return (
    <div className="lc-insights">
      <p className="lc-line">
        {ins.readiness && <><strong>{ins.readiness}</strong>{' · '}</>}
        {ins.days_since_last_solve !== null && `Last solve ${ins.days_since_last_solve} day(s) ago · `}
        {`${ins.solved_last_7_days} solved in the last 7 days`}
      </p>
      {g && (
        <p className="connect-status">
          {`+${g.since_last_sync} since your previous sync, +${g.since_first_sync} since your first (${g.totals.length} syncs)`}
        </p>
      )}
      <Eyebrow>{`Topic progress for ${ins.role ?? 'a typical interview'}`}</Eyebrow>
      <p className="connect-status">Targets are guidelines, weakest first.</p>
      {ins.topics.slice(0, 6).map((t) => (
        <div key={t.name} className="lc-topic">
          <span className="lc-topic-name">{t.name}</span>
          <div className="bar-track" role="progressbar" aria-label={t.name}
               aria-valuemin={0} aria-valuemax={t.target} aria-valuenow={Math.min(t.solved, t.target)}>
            <div className="bar-fill" style={{ width: `${Math.min(100, (t.solved / Math.max(t.target, 1)) * 100)}%`, background: STATUS_COLOR[t.status] }} />
          </div>
          <span className="lc-topic-num">{`${t.solved}/${t.target}`}</span>
        </div>
      ))}
      {ins.next_steps.length > 0 && (
        <>
          <Eyebrow>Next steps</Eyebrow>
          <ul className="lc-next">
            {ins.next_steps.map((s) => <li key={s}>{s}</li>)}
          </ul>
        </>
      )}
    </div>
  )
}
