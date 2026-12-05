import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import HealthPill from './HealthPill'

function renderPill() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <HealthPill />
    </QueryClientProvider>
  )
}
const health = (status: string) => vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ status }) } as Response)

describe('HealthPill', () => {
  beforeEach(() => vi.unstubAllGlobals())

  it('shows ready when status is ok, without sending auth', async () => {
    const f = health('ok')
    vi.stubGlobal('fetch', f)
    renderPill()
    expect(await screen.findByText('AI ready')).toBeInTheDocument()
    expect(f.mock.calls[0][0]).toBe('/api/health')
    expect(JSON.stringify(f.mock.calls[0][1] ?? {})).not.toContain('Authorization')
  })

  it('HealthPill shows offline when status is degraded', async () => {
    vi.stubGlobal('fetch', health('degraded'))
    renderPill()
    expect(await screen.findByText('AI offline — start Ollama')).toBeInTheDocument()
  })

  it('shows Backend offline when the request fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderPill()
    expect(await screen.findByText('Backend offline')).toBeInTheDocument()
  })
})
