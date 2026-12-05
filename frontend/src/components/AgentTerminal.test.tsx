import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import AgentTerminal from './AgentTerminal'

describe('AgentTerminal', () => {
  it('shows cached label and no spinner when done', () => {
    const { container } = render(
      <AgentTerminal
        events={[{ t: 0.04, stage: 'profile', msg: 'done' }, { t: 1.5, stage: 'market', msg: '48 postings from snapshot as of 2026-10-08' }]}
        status="done"
        cached
      />,
    )
    expect(screen.getByText(/\[profile\] done/)).toBeInTheDocument()
    expect(screen.getByText('0.0s')).toBeInTheDocument()
    expect(screen.getByText('1.5s')).toBeInTheDocument()
    expect(screen.getByText(/Loaded instantly from a previous identical analysis/)).toBeInTheDocument()
    expect(container.querySelector('.spinner')).toBeNull()
  })

  it('shows a spinner while running and no cached label', () => {
    const { container } = render(<AgentTerminal events={[]} status="running" cached={false} />)
    expect(container.querySelector('.spinner')).not.toBeNull()
    expect(screen.queryByText(/Loaded instantly/)).toBeNull()
  })
})
