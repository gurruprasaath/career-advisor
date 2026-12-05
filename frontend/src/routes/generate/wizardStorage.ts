import type { ProfileFormValues } from '../../components/ProfileForm'

const KEY = 'generate-wizard-state'

export interface WizardState {
  profileInput: ProfileFormValues | null
  role: string
  jobId?: string
}

const EMPTY_STATE: WizardState = { profileInput: null, role: '' }

export function loadWizardState(): WizardState {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return EMPTY_STATE
    const { result: _legacy, ...rest } = JSON.parse(raw) // drop pre-job-flow `result`
    return { ...EMPTY_STATE, ...rest }
  } catch {
    return EMPTY_STATE // sessionStorage unavailable or corrupted — start fresh
  }
}

export function saveWizardState(partial: Partial<WizardState>): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ ...loadWizardState(), ...partial }))
  } catch {
    // sessionStorage unavailable — the wizard still works for this page load
  }
}

export function clearWizardState(): void {
  try {
    sessionStorage.removeItem(KEY)
  } catch {
    // ignore
  }
}
