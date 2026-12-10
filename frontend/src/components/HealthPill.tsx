import { useQuery } from '@tanstack/react-query'

// Plain fetch on purpose: /api/health is public, so no auth header and no 401 handling.
// A network failure (backend down) is its own amber state, "Backend offline".
export interface Health {
  status: string
  catalog?: { as_of: string | null }
}

async function fetchHealth(): Promise<Health> {
  const res = await fetch('/api/health')
  if (!res.ok) throw new Error(res.statusText)
  return res.json()
}

export const useHealth = () => useQuery({ queryKey: ['health'], queryFn: fetchHealth, refetchInterval: 15000 })

export default function HealthPill() {
  const { data, isError, isPending } = useHealth()
  if (isPending) return null
  const ready = !isError && data?.status === 'ok'
  const label = ready ? 'AI ready' : isError ? 'Backend offline' : 'AI offline — start Ollama'
  return (
    <span role="status" className={`health-pill ${ready ? 'ready' : ''}`}>
      <span>{label}</span>
    </span>
  )
}
