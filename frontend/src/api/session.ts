import type { QueryClient } from '@tanstack/react-query'
import { clearWizardState } from '../routes/generate/wizardStorage'
import { getToken, setToken } from './client'

/** Email (JWT `sub`) of the logged-in user, or '' if not logged in / undecodable. */
export function currentUserEmail(): string {
  try {
    const payload = getToken()?.split('.')[1]
    if (!payload) return ''
    return JSON.parse(atob(payload.replace(/-/g, '+').replace(/_/g, '/'))).sub ?? ''
  } catch {
    return ''
  }
}

/** Wipe everything one user could leave behind for the next on a shared browser. */
export function clearClientState(queryClient?: QueryClient): void {
  setToken(null)
  queryClient?.clear()
  clearWizardState()
  if (typeof localStorage === 'undefined') return
  const stale: string[] = []
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i)
    if (k?.startsWith('repo-chat:')) stale.push(k)
  }
  stale.forEach((k) => localStorage.removeItem(k))
}
