import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ResultsStepPage from './ResultsStepPage'
import { loadWizardState, saveWizardState } from './wizardStorage'
import { ADVISOR_RESULT_FIXTURE } from '../../test/fixtures'

const fetchMock = vi.fn()

function renderPage(entry = '/generate/results') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/generate" element={<p>Generate Home</p>} />
          <Route path="/generate/role" element={<p>Role Step</p>} />
          <Route path="/generate/profile" element={<p>Profile Step</p>} />
          <Route path="/generate/results" element={<ResultsStepPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('ResultsStepPage', () => {
  beforeEach(() => {
    sessionStorage.clear()
    vi.unstubAllGlobals()
    fetchMock.mockReset()
    const ok = (b: unknown) => Promise.resolve({ ok: true, status: 200, json: async () => b } as Response)
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith('/api/advise/jobs/missing')) {
        return Promise.resolve({ ok: false, status: 404, statusText: 'Not Found', json: async () => ({ detail: 'nope' }) } as Response)
      }
      if (url.startsWith('/api/advise/jobs/failed')) {
        return ok({ job_id: 'failed', status: 'failed', cached: false, events: [], result: null, error: 'boom', journey_id: null })
      }
      if (url.startsWith('/api/advise/jobs/')) {
        return ok({
          job_id: 'j1', status: 'done', cached: false, events: [],
          result: ADVISOR_RESULT_FIXTURE, error: null, journey_id: 7,
        })
      }
      if (url.includes('/api/jobs/recommendations')) return ok([])
      if (url.includes('/api/interview-tips')) {
        return ok({ role: 'Data Engineer', focus_topics: [], common_questions: [], advice: '' })
      }
      throw new Error(`unexpected fetch in test: ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)
  })

  it('redirects to /generate when there is no job id', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText('Generate Home')).toBeInTheDocument())
  })

  it('redirects a failed job to the role step and clears the job id', async () => {
    saveWizardState({ jobId: 'failed' })
    renderPage('/generate/results?job=failed')
    await waitFor(() => expect(screen.getByText('Role Step')).toBeInTheDocument())
    expect(loadWizardState().jobId).toBeUndefined()
  })

  it('redirects a 404 job to /generate and clears the job id', async () => {
    saveWizardState({ jobId: 'missing' })
    renderPage('/generate/results?job=missing')
    await waitFor(() => expect(screen.getByText('Generate Home')).toBeInTheDocument())
    expect(loadWizardState().jobId).toBeUndefined()
  })

  it('loads by ?job= and passes journey_id to jobs and tips', async () => {
    renderPage('/generate/results?job=j1')

    await screen.findByText('↺ Start over')
    expect(fetchMock).toHaveBeenCalledWith('/api/advise/jobs/j1', expect.anything())
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([u]) => u as string)
      expect(urls).toContain('/api/jobs/recommendations?journey_id=7')
      expect(urls).toContain('/api/interview-tips?journey_id=7')
    })
    expect(screen.getByText(/Job data: 0 postings, snapshot, as of 2026-10-08/)).toBeInTheDocument()
  })

  it('falls back to the wizard job id and clears state on restart', async () => {
    saveWizardState({ jobId: 'j1' })
    renderPage()

    fireEvent.click(await screen.findByText('↺ Start over'))

    await waitFor(() => expect(screen.getByText('Profile Step')).toBeInTheDocument())
    expect(loadWizardState().jobId).toBeUndefined()
  })
})
