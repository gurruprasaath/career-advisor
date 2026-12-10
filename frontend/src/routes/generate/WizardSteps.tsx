import Icon from '../../components/icons'
import '../../styles/wizard.css'

const STEPS = ['Profile', 'Target role', 'Analysis', 'Learning path']

export default function WizardSteps({ current }: { current: number }) {
  return (
    <ol className="steps" aria-label="Wizard progress">
      {STEPS.map((s, i) => (
        <li key={s} className={`step-chip ${i === current ? 'active' : ''} ${i < current ? 'done' : ''}`}
          aria-current={i === current ? 'step' : undefined}>
          <span className="step-num">{String(i + 1).padStart(2, '0')}</span>
          {i < current && <Icon name="check" size={15} />}
          {s}
          {i < current && <span className="sr-only"> (done)</span>}
        </li>
      ))}
    </ol>
  )
}
