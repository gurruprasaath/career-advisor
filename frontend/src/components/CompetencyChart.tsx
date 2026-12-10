import { useState } from 'react'
import type { CompetencyHistory } from '../api/types'
import { SideCard } from './ui'

export default function CompetencyChart({ historyData, skillNames }: {
  historyData: CompetencyHistory
  skillNames: Record<string, string>
}) {
  const [selectedSkill, setSelectedSkill] = useState('')

  const skillIds = Object.keys(historyData || {})
  if (skillIds.length === 0) return null

  const activeSkill = selectedSkill || skillIds[0]
  const data = historyData[activeSkill] || []

  const width = 300
  const height = 150
  const pad = 22

  const mapY = (val: number) => height - pad - ((val - 1) / 9) * (height - 2 * pad)
  const minTime = data.length > 0 ? new Date(data[0].recorded_at).getTime() : 0
  const maxTime = data.length > 0 ? new Date(data[data.length - 1].recorded_at).getTime() : 0
  const timeRange = maxTime - minTime || 1
  const mapX = (time: number) => pad + ((time - minTime) / timeRange) * (width - 2 * pad)

  const points = data.map((d) => `${mapX(new Date(d.recorded_at).getTime())},${mapY(d.depth_score)}`).join(' ')

  return (
    <SideCard title="Competency growth" aside={
      <select className="compact-select" aria-label="Skill" value={activeSkill} onChange={(e) => setSelectedSkill(e.target.value)}>
        {skillIds.map((id) => <option key={id} value={id}>{skillNames[id] || id}</option>)}
      </select>
    }>
      {data.length > 0 && (
        <>
          <svg className="competency-svg" width="100%" viewBox={`0 0 ${width} ${height}`} role="img"
               aria-label={`Depth score history for ${skillNames[activeSkill] || activeSkill}, scale 1 to 10`}>
            {[1, 5, 10].map((val) => (
              <g key={val}>
                <line x1={pad} y1={mapY(val)} x2={width - pad} y2={mapY(val)} style={{ stroke: 'var(--panel-border)' }} strokeDasharray="3 4" />
                <text x={pad - 6} y={mapY(val) + 3} fontSize="9" textAnchor="end" style={{ fill: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>{val}</text>
              </g>
            ))}
            <polyline points={points} fill="none" style={{ stroke: 'var(--chart-bar)' }} strokeWidth="2" strokeLinejoin="round" />
            {data.map((d, i) => {
              const cx = mapX(new Date(d.recorded_at).getTime())
              const cy = mapY(d.depth_score)
              const last = i === data.length - 1
              return (
                <g key={i}>
                  <circle cx={cx} cy={cy} r={last ? 5 : 3.5}
                          style={{ fill: last ? 'var(--chart-cap)' : 'var(--chart-bar)', stroke: 'var(--surface-sunk)' }} strokeWidth="2" />
                  <title>Depth: {d.depth_score}&#10;{d.rationale}</title>
                </g>
              )
            })}
          </svg>
          <p className="competency-note">
            Latest assessment: {data[data.length - 1].rationale}
          </p>
        </>
      )}
    </SideCard>
  )
}
