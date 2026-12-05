import { StrictMode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import AnalysisStepPage from './AnalysisStepPage'
import { loadWizardState, saveWizardState } from './wizardStorage'
import { ADVISOR_RESULT_FIXTURE } from '../../test/fixtures'
import type { AdviseJobView } from '../../api/types'

const job = (over: Partial<AdviseJobView>): AdviseJobView => ({
  job_id: 'j1', status: 'queued', cached: false, events: [], result: null, error: null, journey_id: null, ...over,
})

let getResponses: AdviseJobView[] = []
const fetchMock = vi.fn()

function stubFetch(post: AdviseJobView) {
  fetchMock.mockReset()
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const body = (b: unknown, ok = true) => Promise.resolve({ ok, status: ok ? 200 : 500, statusText: 'x', json: async () => b } as Response)
    if (url === '/api/advise' && init?.method === 'POST') return body(post)
    if (url.startsWith('/api/advise/jobs/')) {
      const next = getResponses.length > 1 ? getResponses.shift()! : getResponses[0]
      return body(next)
    }
    throw new Error(`unexpected fetch in test: ${url}`)
  })
  vi.stubGlobal('fetch', fetchMock)
}
const posts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').length

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function renderPage(entry = '/generate/analysis') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[entry]}>
          <Where />
          <Routes>
            <Route path="/generate/profile" element={<p>Profile Step</p>} />
            <Route path="/generate/role" element={<p>Role Step</p>} />
            <Route path="/generate/analysis" element={<AnalysisStepPage />} />
            <Route path="/generate/results" element={<p>Results Step</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </StrictMode>
  )
}

const seed = () =>
  saveWizardState({ profileInput: { resume_text: 'x', education: '', hours_per_week: 10 }, role: 'Data Engineer' })

describe('AnalysisStepPage', () => {
  beforeEach(() => {
    sessionStorage.clear()
    vi.unstubAllGlobals()
    getResponses = [job({ status: 'running' })]
  })

  it('redirects to the profile step when the profile or role is missing', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText('Profile Step')).toBeInTheDocument())
  })

  it('posts once and puts the job id in the URL', async () => {
    seed()
    stubFetch(job({ status: 'queued' }))
    renderPage()

    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/generate/analysis?job=j1'))
    expect(posts()).toBe(1)
    expect(loadWizardState().jobId).toBe('j1')
  })

  it('resumes polling from ?job= without posting again', async () => {
    stubFetch(job({}))
    getResponses = [job({ status: 'running', events: [{ t: 0.2, stage: 'profile', msg: 'done' }] })]
    renderPage('/generate/analysis?job=j1')

    expect(await screen.findByText(/\[profile\] done/)).toBeInTheDocument()
    expect(posts()).toBe(0)
  })

  it('renders real events and navigates to results when done', async () => {
    seed()
    stubFetch(job({ status: 'queued' }))
    getResponses = [
      job({ status: 'running', events: [{ t: 0.2, stage: 'profile', msg: '12 skills found' }] }),
      job({ status: 'done', result: ADVISOR_RESULT_FIXTURE, journey_id: 7, events: [{ t: 0.2, stage: 'profile', msg: '12 skills found' }] }),
    ]
    renderPage()

    expect(await screen.findByText(/\[profile\] 12 skills found/)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Results Step')).toBeInTheDocument(), { timeout: 4000 })
    expect(screen.getByTestId('where')).toHaveTextContent('/generate/results?job=j1')
    expect(posts()).toBe(1)
  })

  it('returns to the role step with the server error when failed and clears jobId', async () => {
    saveWizardState({ jobId: 'j1' })
    stubFetch(job({}))
    getResponses = [job({ status: 'failed', error: 'advisor exploded' })]
    renderPage('/generate/analysis?job=j1')

    await waitFor(() => expect(screen.getByText('Role Step')).toBeInTheDocument())
    expect(loadWizardState().jobId).toBeUndefined()
  })

  it('returns to the role step with the error when the POST fails', async () => {
    seed()
    fetchMock.mockReset()
    fetchMock.mockResolvedValue({ ok: false, status: 422, statusText: 'Unprocessable', json: async () => ({ detail: 'bad role' }) } as Response)
    vi.stubGlobal('fetch', fetchMock)
    renderPage()

    await waitFor(() => expect(screen.getByText('Role Step')).toBeInTheDocument())
    expect(posts()).toBe(1)
  })
})
