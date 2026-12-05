import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { getToken, setToken, apiRequest } from './client'
import { clearClientState } from './session'
import { loadWizardState, saveWizardState } from '../routes/generate/wizardStorage'

// This jsdom setup has no localStorage (see client.ts), so tests provide a minimal fake.
function fakeLocalStorage() {
  const m = new Map<string, string>()
  return {
    get length() { return m.size },
    key: (i: number) => [...m.keys()][i] ?? null,
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    clear: () => m.clear(),
  }
}

describe('clearClientState', () => {
  let ls: ReturnType<typeof fakeLocalStorage>
  beforeEach(() => {
    ls = fakeLocalStorage()
    vi.stubGlobal('localStorage', ls)
    sessionStorage.clear()
  })
  afterEach(() => { vi.unstubAllGlobals(); setToken(null) })

  it('clearClientState removes token, wizard state and repo-chat keys', () => {
    setToken('tok')
    saveWizardState({ role: 'Backend Engineer' })
    ls.setItem('repo-chat:a@b.c:octo/hello', '[]')
    ls.setItem('repo-chat:x@y.z:octo/hello', '[]')
    ls.setItem('unrelated', 'keep')
    const qc = new QueryClient()
    qc.setQueryData(['journeys'], [1])

    clearClientState(qc)

    expect(getToken()).toBeNull()
    expect(loadWizardState().role).toBe('')
    expect(ls.getItem('repo-chat:a@b.c:octo/hello')).toBeNull()
    expect(ls.getItem('repo-chat:x@y.z:octo/hello')).toBeNull()
    expect(ls.getItem('unrelated')).toBe('keep')
    expect(qc.getQueryData(['journeys'])).toBeUndefined()
  })

  describe('401 handling', () => {
    const reload = vi.fn()
    beforeEach(() => {
      reload.mockClear()
      vi.stubGlobal('location', { ...window.location, reload })
    })

    it('401 response clears client state', async () => {
      setToken('tok')
      saveWizardState({ role: 'X' })
      ls.setItem('repo-chat:a@b.c:o/r', '[]')
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 401, statusText: 'Unauthorized' } as Response))

      await apiRequest('/api/tracker/journeys')

      expect(getToken()).toBeNull()
      expect(loadWizardState().role).toBe('')
      expect(ls.getItem('repo-chat:a@b.c:o/r')).toBeNull()
      expect(reload).toHaveBeenCalledTimes(1)
    })

    it('a 401 without a token (bad login) is a normal error: no clear, no reload', async () => {
      setToken(null)
      saveWizardState({ role: 'X' })
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
        ok: false, status: 401, statusText: 'Unauthorized',
        json: async () => ({ detail: 'Incorrect email or password' }),
      } as Response))

      await expect(apiRequest('/api/auth/login', { method: 'POST' })).rejects.toThrow('Incorrect email or password')

      expect(loadWizardState().role).toBe('X')
      expect(reload).not.toHaveBeenCalled()
    })
  })
})
