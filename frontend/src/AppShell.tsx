import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { clearClientState, currentUserEmail } from './api/session'
import HealthPill from './components/HealthPill'
import Icon, { type IconName } from './components/icons'
import { Monogram } from './components/ui'

const LINKS: { to: string; label: string; icon: IconName }[] = [
  { to: '/generate', label: 'Generate path', icon: 'route' },
  { to: '/tracker', label: 'Learning tracker', icon: 'checklist' },
  { to: '/repo-analysis', label: 'GitHub analysis', icon: 'github' },
  { to: '/jobs', label: 'Job matches', icon: 'briefcase' },
]

export default function AppShell() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const email = currentUserEmail()

  const logout = () => {
    clearClientState(queryClient)
    navigate('/login', { replace: true })
  }

  return (
    <div className="shell">
      <aside className="rail">
        <div className="rail-logo" aria-label="Autonomous Career Advisor" role="img">C</div>
        <nav aria-label="Main" style={{ display: 'contents' }}>
          {LINKS.map((l) => (
            <NavLink key={l.to} to={l.to} aria-label={l.label} data-label={l.label}
              className={({ isActive }) => `rail-btn ${isActive ? 'active' : ''}`}>
              <Icon name={l.icon} />
            </NavLink>
          ))}
        </nav>
        <div className="rail-foot">
          <button className="rail-btn" onClick={logout} aria-label="Log out" data-label="Log out">
            <Icon name="logout" />
          </button>
        </div>
      </aside>

      <main className="content">
        <div className="content-inner">
          <div className="topbar">
            <div className="topbar-context">
              <strong>Autonomous Career Advisor</strong>
              <span aria-hidden>·</span>
              <span>Multi-agent skill gap analysis</span>
            </div>
            <div className="topbar-right">
              <HealthPill />
              {email && <span title={email}><Monogram text={email.split('@')[0]} /></span>}
            </div>
          </div>
          <Outlet />
        </div>
      </main>
    </div>
  )
}
