import { useState } from 'react'
import { useLeetcodeSummary, useSyncLeetcode } from '../api/leetcode'
import type { LeetcodeInsights } from '../api/types'

export default function LeetcodeConnect() {
  const [username, setUsername] = useState('')
  const { data: summary } = useLeetcodeSummary()
  const syncLeetcode = useSyncLeetcode()

  const sync = () => {
    if (!username.trim()) return
    syncLeetcode.mutate(username.trim())
  }

  return (
    <div className="panel" style={{ marginBottom: '1.5rem' }}>
      <h2>Connect LeetCode</h2>
      <p className="hint">We read your public LeetCode stats as evidence of problem-solving skill. No login required.</p>
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <input className="input-field" placeholder="LeetCode username" value={username}
               onChange={(e) => setUsername(e.target.value)} style={{ maxWidth: 300 }} />
        <button className="primary-button" onClick={sync} disabled={syncLeetcode.isPending}>
          {syncLeetcode.isPending ? 'Syncing...' : 'Sync'}
        </button>
      </div>
      {syncLeetcode.error && <p className="hint">{syncLeetcode.error.message}</p>}
      {summary && (
        <div style={{ marginTop: '1rem' }}>
          <p style={{ margin: '0 0 0.3rem' }}><strong>{summary.username}</strong></p>
          <p style={{ margin: '0 0 0.3rem' }}>{`Easy ${summary.easy} · Medium ${summary.medium} · Hard ${summary.hard}`}</p>
          <p style={{ margin: '0 0 0.5rem', fontWeight: 600 }}>
            {summary.dsa_depth !== null ? `DSA depth ${summary.dsa_depth}/10` : 'No solved problems yet'}
          </p>
          {summary.insights && <Insights ins={summary.insights} />}
          {!summary.insights && summary.weak_topics.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem', alignItems: 'center' }}>
              <span className="hint" style={{ margin: 0 }}>Practice next:</span>
              {summary.weak_topics.map((t) => <span key={t} className="tag">{t}</span>)}
            </div>
          )}
          {summary.synced_at && (
            <p className="hint">Last synced {new Date(summary.synced_at).toLocaleString()}</p>
          )}
        </div>
      )}
    </div>
  )
}

const STATUS_COLOR = { weak: '#c0392b', building: '#d4a017', strong: '#2e7d32' }

function Insights({ ins }: { ins: LeetcodeInsights }) {
  const g = ins.growth
  return (
    <div style={{ marginTop: '0.8rem' }}>
      <p style={{ margin: '0 0 0.3rem' }}>
        {ins.readiness && <strong>{ins.readiness}</strong>}
        {ins.days_since_last_solve !== null && ` · last solve ${ins.days_since_last_solve} day(s) ago`}
        {` · ${ins.solved_last_7_days} solved in the last 7 days`}
      </p>
      {g && (
        <p className="hint" style={{ margin: '0 0 0.5rem' }}>
          {`+${g.since_last_sync} since your previous sync, +${g.since_first_sync} since your first (${g.totals.length} syncs)`}
        </p>
      )}
      <p className="hint" style={{ margin: '0 0 0.3rem' }}>
        {`Topic progress for ${ins.role ?? 'a typical interview'} (targets are guidelines, weakest first)`}
      </p>
      {ins.topics.slice(0, 6).map((t) => (
        <div key={t.name} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', margin: '0.15rem 0' }}>
          <span style={{ width: 130 }}>{t.name}</span>
          <progress value={Math.min(t.solved, t.target)} max={t.target} style={{ accentColor: STATUS_COLOR[t.status] }} />
          <span className="hint" style={{ margin: 0 }}>{`${t.solved}/${t.target}`}</span>
        </div>
      ))}
      {ins.next_steps.length > 0 && (
        <>
          <p style={{ margin: '0.6rem 0 0.2rem', fontWeight: 600 }}>Next steps</p>
          <ul style={{ margin: 0, paddingLeft: '1.2rem' }}>
            {ins.next_steps.map((s) => <li key={s}>{s}</li>)}
          </ul>
        </>
      )}
    </div>
  )
}
