import { useEffect } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAdviseJob } from '../../api/advise'
import Results from '../../components/Results'
import WizardSteps from './WizardSteps'
import { clearWizardState, loadWizardState, saveWizardState } from './wizardStorage'

export default function ResultsStepPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const jobId = params.get('job') ?? loadWizardState().jobId ?? null
  const { data: job, error } = useAdviseJob(jobId)

  useEffect(() => {
    if (!jobId || error) {
      saveWizardState({ jobId: undefined }) // stale/unknown job: forget it and start over
      navigate('/generate', { replace: true })
    } else if (job?.status === 'failed') {
      saveWizardState({ jobId: undefined })
      navigate('/generate/role', { replace: true, state: { error: job.error ?? 'Analysis failed' } })
    }
  }, [jobId, error, job, navigate])

  if (!jobId || error) return null
  if (!job || !job.result) return <div className="spinner" />

  const restart = () => {
    clearWizardState()
    navigate('/generate/profile')
  }

  return (
    <>
      <WizardSteps current={3} />
      <Results result={job.result} journeyId={job.journey_id} events={job.events} onRestart={restart} />
    </>
  )
}
