import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useGenerateQuiz, useSubmitQuiz } from '../api/tracker'
import type { QuizView, TrackerStep } from '../api/types'

export default function QuizModal({ step, onClose, onScored }: {
  step: TrackerStep
  onClose: () => void
  onScored: (score: number) => void
}) {
  const [quiz, setQuiz] = useState<QuizView | null>(null)
  const [answers, setAnswers] = useState<Record<number, number>>({})
  const [error, setError] = useState('')
  const started = useRef(false)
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

  const submit = async () => {
    if (!quiz) return
    setError('')
    try {
      const orderedAnswers = quiz.questions.map((_, i) => answers[i])
      const { score } = await submitQuiz.mutateAsync({ quizId: quiz.quiz_id, answers: orderedAnswers })
      onScored(score)
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e)
      // 409: already submitted elsewhere; the server has the score, so just close (journeys refetch below).
      if (/already submitted/i.test(msg)) {
        queryClient.invalidateQueries({ queryKey: ['journeys'] })
        onClose()
      } else setError(msg)
    }
  }

  return (
    <div className="card" style={{ maxWidth: 600, margin: '2rem auto' }}>
      <h2>Quiz: {step.skill_name}</h2>
      {generateQuiz.isPending && !quiz && <p>Generating questions...</p>}
      {error && <div className="error-box">{error}</div>}
      {quiz && quiz.questions.map((q, i) => (
        <div key={i} style={{ marginBottom: '1rem' }}>
          <p><strong>{i + 1}. {q.question}</strong></p>
          {q.options.map((opt, oi) => (
            <label key={oi} style={{ display: 'block', marginLeft: '1rem' }}>
              <input type="radio" name={`q${i}`} checked={answers[i] === oi}
                     onChange={() => setAnswers({ ...answers, [i]: oi })} /> {opt}
            </label>
          ))}
        </div>
      ))}
      {quiz && (
        <button className="primary-button" onClick={submit}
                disabled={submitQuiz.isPending || Object.keys(answers).length !== quiz.questions.length}>
          {submitQuiz.isPending ? 'Submitting...' : 'Submit'}
        </button>
      )}
      <button className="secondary-button" style={{ marginLeft: '0.5rem' }} onClick={onClose}>Cancel</button>
    </div>
  )
}
