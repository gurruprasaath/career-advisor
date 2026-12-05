import { beforeEach, describe, expect, it } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import GenerateResumePage from './GenerateResumePage'
import { saveWizardState } from './wizardStorage'

function renderPage() {
  render(
    <MemoryRouter initialEntries={['/generate']}>
      <Routes>
        <Route path="/generate" element={<GenerateResumePage />} />
        <Route path="/generate/profile" element={<p>Profile Step</p>} />
        <Route path="/generate/role" element={<p>Role Step</p>} />
        <Route path="/generate/results" element={<p>Results Step</p>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('GenerateResumePage', () => {
  beforeEach(() => sessionStorage.clear())

  it('resumes at the profile step when nothing is saved', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText('Profile Step')).toBeInTheDocument())
  })

  it('resumes at the role step when a profile is saved but no job yet', async () => {
    saveWizardState({ profileInput: { resume_text: 'x', education: '', hours_per_week: 10 } })
    renderPage()
    await waitFor(() => expect(screen.getByText('Role Step')).toBeInTheDocument())
  })

  it('resumes at the results step when a job id is saved', async () => {
    saveWizardState({ jobId: 'j1' })
    renderPage()
    await waitFor(() => expect(screen.getByText('Results Step')).toBeInTheDocument())
  })
})
