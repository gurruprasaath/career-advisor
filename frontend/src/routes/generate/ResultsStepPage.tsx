import { useEffect } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAdviseJob } from '../../api/advise'
import Results from '../../components/Results'
import WizardSteps from './WizardSteps'
import { clearWizardState, loadWizardState } from './wizardStorage'

export default function ResultsStepPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const jobId = params.get('job') ?? loadWizardState().jobId ?? null
  const { data: job, error } = useAdviseJob(jobId)

  useEffect(() => {
    if (!jobId) navigate('/generate', { replace: true })
  }, [jobId, navigate])

  if (!jobId) return null
  if (error) return <div className="error-box">Could not load results: {error.message}</div>
  if (!job || !job.result) return <div className="spinner" />

  const restart = () => {
    clearWizardState()
    navigate('/generate/profile')
  }

  return (
    <>
      <WizardSteps current={3} />
      <Results result={job.result} journeyId={job.journey_id} onRestart={restart} />
    </>
  )
}
