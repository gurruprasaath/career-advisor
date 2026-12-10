import type { AdviseJobView, JobEvent } from '../api/types'
import { SideCard } from './ui'

export default function AgentTerminal({ events, status, cached }: {
  events: JobEvent[]
  status: AdviseJobView['status']
  cached: boolean
}) {
  const active = status === 'queued' || status === 'running'
  return (
    <SideCard title="Agent activity" aside={active ? 'Running' : 'Finished'}>
      <div className="run-feed" aria-live="polite">
        {cached && <div className="run-cached">Loaded instantly from a previous identical analysis</div>}
        {events.map((e, i) => (
          <div className="run-event" key={i}>
            <span className="feed-time">{e.t.toFixed(1)}s</span>
            <span>[{e.stage}] {e.msg}</span>
          </div>
        ))}
        {active && (
          <div className="run-busy">
            <div className="spinner" />
            Agents are working
          </div>
        )}
      </div>
    </SideCard>
  )
}
