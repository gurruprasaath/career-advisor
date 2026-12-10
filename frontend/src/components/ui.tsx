// Shared workspace primitives. Styles live in styles/index.css under
// "Shared page primitives". Pages compose these instead of re-inventing them.
import type { ReactNode } from 'react'

export type Tone = 'coral' | 'blue' | 'amber' | 'green' | 'grey'

export function PageHead({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  )
}

export interface Kpi {
  label: string
  value: ReactNode
  sub?: ReactNode
  subTone?: 'up' | 'down' | 'coral'
  dot?: Exclude<Tone, 'grey'>
}

export function KpiStrip({ items }: { items: Kpi[] }) {
  return (
    <div className="kpi-strip">
      {items.map((k) => (
        <div className="kpi" key={k.label}>
          <div className="kpi-label">{k.dot && <span className={`dot ${k.dot}`} aria-hidden />}{k.label}</div>
          <div className="kpi-value">
            <span className="kpi-num">{k.value}</span>
            {k.sub != null && <span className={`kpi-sub ${k.subTone ?? ''}`}>{k.sub}</span>}
          </div>
        </div>
      ))}
    </div>
  )
}

export function Chip({ tone = 'grey', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`chip ${tone === 'grey' ? '' : tone}`}>{children}</span>
}

/** Two-letter monogram in a tinted circle; stands in for photos. */
export function Monogram({ text, tone = 'grey', small }: { text: string; tone?: Tone; small?: boolean }) {
  const letters = text.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('') || '?'
  return <span className={`avatar ${small ? 'sm' : ''} ${tone}`} aria-hidden>{letters}</span>
}

export interface TabDef<K extends string> { key: K; label: string; count?: number }

export function Tabs<K extends string>({ tabs, active, onChange, label }: {
  tabs: TabDef<K>[]; active: K; onChange: (k: K) => void; label: string
}) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {tabs.map((t) => (
        <button key={t.key} role="tab" type="button" aria-selected={t.key === active}
          className={`tab ${t.key === active ? 'active' : ''}`} onClick={() => onChange(t.key)}>
          {t.label}
          {t.count != null && <span className="count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function SideCard({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="side-card">
      <div className="side-card-head"><h2>{title}</h2>{aside && <span>{aside}</span>}</div>
      {children}
    </section>
  )
}

export function Eyebrow({ children }: { children: ReactNode }) {
  return <div className="eyebrow">{children}</div>
}

export function Callout({ title, children, tone = 'coral' }: { title: string; children: ReactNode; tone?: 'coral' | 'blue' }) {
  return (
    <div className={`callout ${tone === 'blue' ? 'blue' : ''}`}>
      <strong>{title}</strong>
      {children}
    </div>
  )
}

export function KeyValues({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <div className="kv">
      {rows.map(([k, v]) => <div className="kv-row" key={k}><span>{k}</span><span>{v}</span></div>)}
    </div>
  )
}

/** Lollipop column chart: a rounded bar per item, optional coral cap marks emphasis. */
export function ColumnChart({ items, height = 120, label }: {
  items: { key: string; label: string; value: number; cap?: boolean; title?: string }[]
  height?: number
  label: string
}) {
  const max = Math.max(...items.map((i) => i.value), 0.0001)
  return (
    <div className="colchart" role="img" aria-label={label}>
      {items.map((i) => {
        const h = Math.max(10, Math.round((i.value / max) * height))
        return (
          <div className="colchart-col" key={i.key} title={i.title ?? `${i.label}: ${i.value}`}>
            <div className="colchart-track" style={{ height }}>
              <div className="colchart-bar" style={{ height: h }}>{i.cap && <span className="colchart-cap" />}</div>
            </div>
            <span className="colchart-label">{i.label}</span>
          </div>
        )
      })}
    </div>
  )
}
