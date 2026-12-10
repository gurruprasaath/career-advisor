import Icon from './icons'

export default function RolePicker({ roles, selected, onSelect, onBack, onAnalyse, loadError }: {
  roles: string[]
  selected: string
  onSelect: (role: string) => void
  onBack: () => void
  onAnalyse: () => void
  loadError: string
}) {
  return (
    <div className="panel wizard-card">
      {loadError && <div className="error-box">Could not load roles: {loadError}</div>}
      <div className="role-grid">
        {roles.map((r) => (
          <button
            key={r}
            type="button"
            className={`role-card ${selected === r ? 'selected' : ''}`}
            aria-pressed={selected === r}
            onClick={() => onSelect(r)}
          >
            <Icon name="briefcase" size={18} />
            <span className="role-name">{r}</span>
            {selected === r && <Icon name="check" size={16} />}
          </button>
        ))}
      </div>
      <div className="wizard-actions">
        <button type="button" className="secondary-button" onClick={onBack}>Back</button>
        <button type="button" className="primary-button" disabled={!selected} onClick={onAnalyse}>
          Run the advisor
          <Icon name="chevronRight" size={16} />
        </button>
      </div>
    </div>
  )
}
