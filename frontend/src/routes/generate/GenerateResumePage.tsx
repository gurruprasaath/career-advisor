import { Navigate } from 'react-router-dom'
import { loadWizardState } from './wizardStorage'

export default function GenerateResumePage() {
  const { profileInput, jobId } = loadWizardState()
  if (jobId) return <Navigate to={`/generate/results?job=${jobId}`} replace />
  if (profileInput) return <Navigate to="/generate/role" replace />
  return <Navigate to="/generate/profile" replace />
}
