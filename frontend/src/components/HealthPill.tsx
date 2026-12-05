import { useQuery } from '@tanstack/react-query'

// Plain fetch on purpose: /api/health is public, so no auth header and no 401 handling.
// A network failure (backend down) is its own amber state, "Backend offline".
async function fetchHealth(): Promise<{ status: string }> {
  const res = await fetch('/api/health')
  if (!res.ok) throw new Error(res.statusText)
  return res.json()
}

export default function HealthPill() {
  const { data, isError, isPending } = useQuery({
    queryKey: ['health'], queryFn: fetchHealth, refetchInterval: 15000,
  })
  if (isPending) return null
  const ready = !isError && data?.status === 'ok'
  const label = ready ? 'AI ready' : isError ? 'Backend offline' : 'AI offline — start Ollama'
  return (
    <span role="status" style={{
      display: 'inline-block', padding: '0.15rem 0.6rem', borderRadius: 999, fontSize: '0.8rem',
      color: '#fff', background: ready ? '#2e7d32' : '#b26a00',
    }}>
      <span aria-hidden>{ready ? '● ' : '▲ '}</span>
      <span>{label}</span>
    </span>
  )
}
