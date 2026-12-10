import { useEffect, useRef, useState } from 'react'
import { useRecordProgress } from '../api/tracker'
import type { TrackerStep } from '../api/types'
import QuizModal from './QuizModal'
import Icon from './icons'
import { Eyebrow } from './ui'

export default function StepTracker({ step, hoursPerWeek }: {
  step: TrackerStep
  hoursPerWeek: number
}) {
  const [running, setRunning] = useState(false)
  const [elapsedSec, setElapsedSec] = useState(0)
  const [quizOpen, setQuizOpen] = useState(false)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  // How much of elapsedSec has already been sent to the server as a
  // minutes_delta — a pause/resume must keep the visible clock running and
  // only save the NEW time since the last save, not resend (and double-
  // count) the whole elapsed total on every subsequent pause.
  const savedSecRef = useRef(0)
  const recordProgress = useRecordProgress()

  useEffect(() => {
    if (running) {
      intervalRef.current = setInterval(() => setElapsedSec((s) => s + 1), 1000)
    } else if (intervalRef.current) {
      clearInterval(intervalRef.current)
    }
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current)
    }
  }, [running])

  const stopAndSave = async () => {
    setRunning(false)
    const deltaSec = elapsedSec - savedSecRef.current
    if (deltaSec > 0) {
      const minutes = Math.max(1, Math.round(deltaSec / 60))
      try {
        await recordProgress.mutateAsync({ stepId: step.id, update: { minutes_delta: minutes } })
        savedSecRef.current = elapsedSec
      } catch {
        // Surfaced below via recordProgress.error; unsaved time is retried on the next stop.
      }
    }
  }

  const rateConfidence = (rating: number) => {
    recordProgress.mutate({ stepId: step.id, update: { confidence_rating: rating } })
  }

  const budgetMinutes = step.estimated_weeks * (hoursPerWeek || 10) * 60
  const pct = Math.min(100, Math.round(((step.time_spent_minutes || 0) / Math.max(budgetMinutes, 1)) * 100))

  return (
    <div className="step-controls">
      <div>
        <Eyebrow>Study timer</Eyebrow>
        <div className="step-inline">
          {!running ? (
            <button type="button" className="secondary-button" onClick={() => setRunning(true)}>Start timer</button>
          ) : (
            <button type="button" className="soft-button" onClick={stopAndSave}>Stop ({Math.floor(elapsedSec / 60)}m{elapsedSec % 60}s)</button>
          )}
          <span className="step-note">{step.time_spent_minutes || 0}m logged · {pct}% of budget</span>
        </div>
      </div>

      <div>
        <Eyebrow>Confidence</Eyebrow>
        <div className="confidence-row" role="group" aria-label="Confidence rating, 1 to 5">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" aria-pressed={step.confidence_rating === n}
                    className={`secondary-button confidence-btn ${step.confidence_rating === n ? 'active' : ''}`}
                    onClick={() => rateConfidence(n)}>{n}</button>
          ))}
        </div>
      </div>

      <button type="button" className="primary-button step-quiz" onClick={() => setQuizOpen(true)}>
        <Icon name="checklist" size={16} /> Take quiz
      </button>

      {recordProgress.error && (
        <p className="step-error" role="alert">Could not save progress: {recordProgress.error.message}</p>
      )}

      {quizOpen && <QuizModal step={step} onClose={() => setQuizOpen(false)} />}
    </div>
  )
}
