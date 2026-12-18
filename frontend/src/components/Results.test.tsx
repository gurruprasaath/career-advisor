import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import Results from './Results'
import type { AdvisorResult } from '../api/types'

const RESULT: AdvisorResult = {
  profile: { raw_text: 'x', skills: [], education: '', interests: [], hours_per_week: 10, target_role: 'Data Engineer' },
  demand: { target_role: 'Data Engineer', postings_analysed: 0, skills: [], source: 'snapshot', as_of: '2026-10-08' },
  gap_report: { target_role: 'Data Engineer', gaps: [], strengths: [] },
  path: null,
  critique: null,
  resume_review: null,
  revisions_used: 0,
  notes: [],
}

function renderResults(result: AdvisorResult = RESULT) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <Results result={result} journeyId={null} onRestart={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

// Results renders both RecommendedJobsView and InterviewTipsView at once,
// so every test's mock must answer BOTH endpoints correctly — a single
// blanket mockResolvedValue would hand the jobs array to useInterviewTips()
// too, and InterviewTipsView would crash calling .map on the missing
// focus_topics field. Route by URL instead, with sane defaults for
// whichever endpoint a given test isn't focused on.
function mockBothEndpoints(overrides: { jobs?: Response; tips?: Response } = {}) {
  const defaultJobs = { ok: true, status: 200, json: async () => ([]) } as Response
  const defaultTips = {
    ok: true, status: 200,
    json: async () => ({ role: 'Data Engineer', focus_topics: [], common_questions: [], advice: '' }),
  } as Response
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url.includes('/api/jobs/recommendations')) return Promise.resolve(overrides.jobs ?? defaultJobs)
    if (url.includes('/api/interview-tips')) return Promise.resolve(overrides.tips ?? defaultTips)
    throw new Error(`unexpected fetch in test: ${url}`)
  }))
}

const step = (n: number) => ({
  order: n, skill_id: `s${n}`, skill_name: `Skill ${n}`, objective: 'obj', resources: [],
  estimated_weeks: 2, milestone: 'ms',
})

function withCritique(extra: Partial<AdvisorResult> = {}, passed = true): AdvisorResult {
  return {
    ...RESULT,
    path: { target_role: 'Data Engineer', steps: [step(1), step(2)], total_weeks: 4, rationale: '' },
    critique: { feasibility: 4, groundedness: 3.5, coverage: 4.5, realism: 4, passed, issues: [], revision_request: '' },
    ...extra,
  }
}

describe('Results', () => {
  beforeEach(() => vi.unstubAllGlobals())

  it('renders recommended jobs once the job-recommendations request resolves', async () => {
    mockBothEndpoints({
      jobs: {
        ok: true, status: 200,
        json: async () => ([
          { posting_id: 'job-a', title: 'Data Engineer', company: 'Acme', location: 'Remote',
            url: 'https://example.com/job-a', score: 0.7, matched_skills: ['Python'] },
        ]),
      } as Response,
    })

    renderResults()

    await waitFor(() => expect(screen.getByText(/Data Engineer — Acme/)).toBeInTheDocument())
    expect(screen.getByRole('link', { name: /Apply for Data Engineer at Acme/ })).toHaveAttribute('href', 'https://example.com/job-a')
  })

  it('renders interview tips once the interview-tips request resolves', async () => {
    mockBothEndpoints({
      tips: {
        ok: true, status: 200,
        json: async () => ({
          role: 'Data Engineer', focus_topics: ['ETL / Data Pipelines'],
          common_questions: ['Describe an ETL pipeline you built.'],
          advice: 'Review ETL fundamentals before your interview.',
        }),
      } as Response,
    })

    renderResults()

    await waitFor(() => expect(screen.getByText('Describe an ETL pipeline you built.')).toBeInTheDocument())
    expect(screen.getByText('Review ETL fundamentals before your interview.')).toBeInTheDocument()
  })

  it('shows a quiet note instead of an error box when jobs or tips fail to load', async () => {
    const notFound = {
      ok: false, status: 404, statusText: 'Not Found',
      json: async () => ({ detail: 'Generate a learning path first.' }),
    } as Response
    mockBothEndpoints({ jobs: notFound, tips: notFound })

    renderResults()

    await waitFor(() => expect(screen.getByText(/No job matches available/)).toBeInTheDocument())
    expect(screen.getByText(/No interview tips available/)).toBeInTheDocument()
  })

  describe('verifier', () => {
    beforeEach(() => mockBothEndpoints())

    it('shows the number of steps that pass all rule checks', () => {
      renderResults(withCritique())
      expect(screen.getByText('Checked').parentElement).toHaveTextContent('2 steps pass all rule checks')
      expect(screen.getByText('Rules passed')).toBeInTheDocument()
    })

    it('lists repairs when present and omits the list when absent', () => {
      renderResults(withCritique({ repairs: ['Moved Docker before Kubernetes'] }))
      expect(screen.getByText('Repaired')).toBeInTheDocument()
      expect(screen.getByText('Moved Docker before Kubernetes')).toBeInTheDocument()
    })

    it('omits the Repaired list when there are no repairs', () => {
      renderResults(withCritique({ repairs: [] }))
      expect(screen.queryByText('Repaired')).toBeNull()
    })

    it("labels the four scores as the reviewer's opinion (advice)", () => {
      renderResults(withCritique())
      expect(screen.getByText("Reviewer's opinion (advice)")).toBeInTheDocument()
      expect(screen.getByText("Reviewer's score")).toBeInTheDocument()
      expect(screen.getByText('advice')).toBeInTheDocument()
      expect(screen.getByText('Feasibility').parentElement).toHaveTextContent('4.0 / 5')
    })

    it('shows a Set aside card with reason and roadmap link only when steps were set aside', () => {
      const { unmount } = renderResults(withCritique())
      expect(screen.queryByText('Set aside')).toBeNull()
      unmount()
      renderResults(withCritique({
        set_aside: [
          { skill_id: 'k8s', skill_name: 'Kubernetes', reason: 'Needs Docker first', roadmap_url: 'https://roadmap.sh/kubernetes' },
          { skill_id: 'x', skill_name: 'Rust', reason: 'No resources found', roadmap_url: '' },
        ],
      }))
      expect(screen.getByText('Set aside')).toBeInTheDocument()
      expect(screen.getByText('Kubernetes')).toBeInTheDocument()
      expect(screen.getByText('Needs Docker first')).toBeInTheDocument()
      expect(screen.getByText('No resources found')).toBeInTheDocument()
      const links = screen.getAllByRole('link', { name: /Roadmap/ })
      expect(links).toHaveLength(1)
      expect(links[0]).toHaveAttribute('href', 'https://roadmap.sh/kubernetes')
      expect(links[0]).toHaveAttribute('target', '_blank')
      expect(links[0]).toHaveAttribute('rel', 'noreferrer')
    })

    it('never says "issues remain"', () => {
      renderResults(withCritique())
      expect(screen.queryByText(/issues remain/i)).toBeNull()
    })

    it('renders a result with no repairs or set_aside fields', () => {
      renderResults(withCritique())
      expect(screen.getByText('Verifier')).toBeInTheDocument()
      expect(screen.queryByText('Repaired')).toBeNull()
      expect(screen.queryByText('Set aside')).toBeNull()
    })
  })
})
