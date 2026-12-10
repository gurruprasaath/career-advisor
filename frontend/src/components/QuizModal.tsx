import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useGenerateQuiz, useSubmitQuiz } from '../api/tracker'
import type { QuizView, TrackerStep } from '../api/types'
import { Chip, Eyebrow } from './ui'

export default function QuizModal({ step, onClose, onScored }: {
  step: TrackerStep
  onClose: () => void
  onScored?: (score: number) => void
}) {
  const [quiz, setQuiz] = useState<QuizView | null>(null)
  const [answers, setAnswers] = useState<Record<number, number>>({})
  const [score, setScore] = useState<number | null>(null)
  const [error, setError] = useState('')
  const started = useRef(false)
  const dialogRef = useRef<HTMLDivElement>(null)
  const generateQuiz = useGenerateQuiz()
  const submitQuiz = useSubmitQuiz()
  const queryClient = useQueryClient()

  useEffect(() => {
    if (started.current) return // one generate call per open, even under StrictMode's double-invoke
    started.current = true
    generateQuiz.mutate(step.id, {
      onSuccess: setQuiz,
      onError: (e) => setError(e instanceof Error ? e.message : String(e)),
    })
    // step.id is stable for the lifetime of this modal; re-running on every
    // generateQuiz identity change would re-request a fresh quiz on rerender.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step.id])

  const closeRef = useRef(onClose)
  closeRef.current = onClose
  // Modal behaviour: background inert (keeps Tab inside the dialog), Escape
  // closes from anywhere, focus returns to the opener on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    const root = document.getElementById('root')
    root?.setAttribute('inert', '')
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeRef.current() }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      root?.removeAttribute('inert')
      opener?.focus()
    }
  }, [])
  // Re-focus on the result screen too: the focused Submit button unmounts there.
  useEffect(() => { dialogRef.current?.focus() }, [score])

  const submit = async () => {
    if (!quiz) return
    setError('')
    try {
      const orderedAnswers = quiz.questions.map((_, i) => answers[i])
      const { score } = await submitQuiz.mutateAsync({ quizId: quiz.quiz_id, answers: orderedAnswers })
      setScore(score)
      onScored?.(score)
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e)
      // 409: already submitted elsewhere; the server has the score, so just close (journeys refetch below).
      if (/already submitted/i.test(msg)) {
        queryClient.invalidateQueries({ queryKey: ['journeys'] })
        onClose()
      } else setError(msg)
    }
  }

  const total = quiz?.questions.length ?? 0
  const answered = Object.keys(answers).length
  // Same thresholds the server uses to derive step status (>=70 counts toward completed, <50 struggling).
  const scoreTone = score == null ? 'grey' : score >= 70 ? 'green' : score >= 50 ? 'amber' : 'coral'

  return createPortal(
    <div className="quiz-overlay">
      <div className="quiz-dialog" role="dialog" aria-modal="true" aria-labelledby="quiz-title" tabIndex={-1} ref={dialogRef}>
        <div className="quiz-head">
          <div>
            <Eyebrow>Quiz</Eyebrow>
            <h2 id="quiz-title">{step.skill_name}</h2>
          </div>
          {quiz && score == null && <span className="quiz-progress">{answered} of {total} answered</span>}
        </div>

        {generateQuiz.isPending && !quiz && <p className="muted-note">Generating questions...</p>}
        {error && <div className="error-box">{error}</div>}

        {score != null ? (
          <div className="quiz-result">
            <Chip tone={scoreTone}>Score {score}%</Chip>
            <p>Your step status updates from this score together with your confidence rating.</p>
            <button type="button" className="primary-button" onClick={onClose}>Close</button>
          </div>
        ) : (
          <>
            {quiz?.questions.map((q, i) => (
              <fieldset key={i} className="quiz-q">
                <legend>
                  <span className="quiz-q-num">Question {i + 1} of {total}</span>
                  <span className="quiz-q-text">{q.question}</span>
                </legend>
                {q.options.map((opt, oi) => (
                  <label key={oi} className="quiz-option">
                    <input type="radio" name={`q${i}`} checked={answers[i] === oi}
                           onChange={() => setAnswers({ ...answers, [i]: oi })} />
                    <span>{opt}</span>
                  </label>
                ))}
              </fieldset>
            ))}
            <div className="quiz-foot">
              <button type="button" className="link-button" onClick={onClose}>Cancel</button>
              {quiz && (
                <button type="button" className="primary-button" onClick={submit}
                        disabled={submitQuiz.isPending || answered !== total}>
                  {submitQuiz.isPending ? 'Submitting...' : 'Submit'}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>,
    document.body,
  )
}
