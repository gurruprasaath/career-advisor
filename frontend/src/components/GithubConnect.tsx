import { useState } from 'react'
import { useSyncGithub } from '../api/github'
import { SideCard } from './ui'

export default function GithubConnect() {
  const [username, setUsername] = useState('')
  const [status, setStatus] = useState('')
  const syncGithub = useSyncGithub()

  const sync = () => {
    if (!username.trim()) return
    setStatus('Syncing...')
    syncGithub.mutate(username.trim(), {
      onSuccess: (res) => setStatus(`Matched ${res.matched_skills.length} skill(s) from ${res.evidence_count} repo entries.`),
      onError: (e) => setStatus(e instanceof Error ? e.message : String(e)),
    })
  }

  return (
    <SideCard title="GitHub">
      <p className="connect-hint">We read your public repos' languages as evidence you've practiced a skill. No login required.</p>
      <form className="connect-form" onSubmit={(e) => { e.preventDefault(); sync() }}>
        <input className="input-field" placeholder="GitHub username" aria-label="GitHub username" value={username}
               onChange={(e) => setUsername(e.target.value)} />
        <button type="submit" className="secondary-button" disabled={syncGithub.isPending}>Sync</button>
      </form>
      {status && <p className="connect-status" role="status">{status}</p>}
    </SideCard>
  )
}
