import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAdviseJob, useStartAdvise } from '../../api/advise'
import AgentTerminal from '../../components/AgentTerminal'
import WizardSteps from './WizardSteps'
import { loadWizardState, saveWizardState } from './wizardStorage'

export default function AnalysisStepPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const jobId = params.get('job')
  const start = useStartAdvise()
  const started = useRef(false)
  const [cached, setCached] = useState(false) // only the POST response carries the real flag
  const { profileInput, role } = loadWizardState()
  const { data: job, error } = useAdviseJob(jobId)

  const fail = (message: string) => {
    saveWizardState({ jobId: undefined }) // a stale id must not resume into a dead job
    navigate('/generate/role', { replace: true, state: { error: message } })
  }

  useEffect(() => {
    if (jobId) return
    if (!profileInput || !role) {
      navigate('/generate/profile', { replace: true })
      return
    }
    if (started.current) return // guards against StrictMode's dev-mode double-invoke
    started.current = true
    start.mutateAsync({ ...profileInput, target_role: role })
      .then((j) => {
        setCached(j.cached)
        saveWizardState({ jobId: j.job_id })
        navigate(`/generate/analysis?job=${j.job_id}`, { replace: true })
      })
      .catch((e) => fail(e instanceof Error ? e.message : String(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  useEffect(() => {
    if (job?.status === 'done') navigate(`/generate/results?job=${job.job_id}`, { replace: true })
    else if (job?.status === 'failed') fail(job.error ?? 'Analysis failed')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status])

  useEffect(() => {
    if (error) fail(error.message)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [error])

  if (!jobId && (!profileInput || !role)) return null

  return (
    <>
      <WizardSteps current={2} />
      <AgentTerminal events={job?.events ?? []} status={job?.status ?? 'queued'} cached={cached} />
    </>
  )
}
