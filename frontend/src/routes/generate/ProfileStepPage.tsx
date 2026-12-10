import { useNavigate } from 'react-router-dom'
import ProfileForm, { type ProfileFormValues } from '../../components/ProfileForm'
import { PageHead } from '../../components/ui'
import WizardSteps from './WizardSteps'
import { loadWizardState, saveWizardState } from './wizardStorage'

export default function ProfileStepPage() {
  const navigate = useNavigate()
  const { profileInput } = loadWizardState()

  const handleSubmit = (values: ProfileFormValues) => {
    saveWizardState({ profileInput: values })
    navigate('/generate/role')
  }

  return (
    <>
      <WizardSteps current={0} />
      <PageHead title="Tell us about yourself"
        subtitle="Paste your resume or describe your skills. The profile agent extracts and levels each skill." />
      <ProfileForm initialValues={profileInput} onSubmit={handleSubmit} />
    </>
  )
}
