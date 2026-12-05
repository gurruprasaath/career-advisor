import { StrictMode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import QuizModal from './QuizModal'
import type { TrackerStep } from '../api/types'

const STEP = { id: 5, skill_name: 'Python' } as TrackerStep
const QUIZ = { quiz_id: 77, questions: [{ question: 'Q1?', options: ['a', 'b'] }] }
const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response

function renderModal(onClose = vi.fn(), onScored = vi.fn()) {
  const queryClient = new QueryClient()
  const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
  render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <QuizModal step={STEP} onClose={onClose} onScored={onScored} />
      </QueryClientProvider>
    </StrictMode>
  )
  return { onClose, onScored, invalidate }
}

describe('QuizModal', () => {
  beforeEach(() => vi.unstubAllGlobals())

  it('QuizModal generates once under StrictMode and submits by quiz_id', async () => {
    const f = vi.fn().mockResolvedValueOnce(ok(QUIZ)).mockResolvedValueOnce(ok({ score: 100 }))
    vi.stubGlobal('fetch', f)
    const { onScored } = renderModal()

    fireEvent.click(await screen.findByLabelText('b'))
    fireEvent.click(screen.getByText('Submit'))

    await waitFor(() => expect(onScored).toHaveBeenCalledWith(100))
    expect(f).toHaveBeenCalledTimes(2)
    expect(f.mock.calls[0][0]).toBe('/api/tracker/step/5/quiz')
    expect(f.mock.calls[1][0]).toBe('/api/tracker/quiz/77/submit')
    expect(f.mock.calls[1][1]).toMatchObject({ method: 'POST', body: JSON.stringify({ answers: [1] }) })
  })

  it('shows the generator-unavailable message readably', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 502, statusText: 'Bad Gateway',
      json: async () => ({ detail: 'Quiz generator unavailable — is Ollama running?' }),
    } as Response))
    renderModal()
    expect(await screen.findByText('Quiz generator unavailable — is Ollama running?')).toBeInTheDocument()
  })

  it('treats 409 already-submitted as done: closes and refreshes journeys', async () => {
    const f = vi.fn().mockResolvedValueOnce(ok(QUIZ)).mockResolvedValueOnce({
      ok: false, status: 409, statusText: 'Conflict', json: async () => ({ detail: 'Quiz already submitted' }),
    } as Response)
    vi.stubGlobal('fetch', f)
    const { onClose, invalidate } = renderModal()

    fireEvent.click(await screen.findByLabelText('a'))
    fireEvent.click(screen.getByText('Submit'))

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['journeys'] })
  })
})
