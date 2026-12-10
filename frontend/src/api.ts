export type Job = {
  id: number
  team: string
  gpus: number
  priority: string
  status: string
  wait_seconds: number
  reserved_node: number | null
}

export type Node = {
  id: number
  capacity: number
  occupied: number
  reserved: number
  status: string
  team: string
}

export type TeamCost = {
  gpu_hours: number
  cost_usd: number
  phases: Record<string, number>
}

export type Snapshot = {
  now: number
  next_event: number | null
  queued: number
  running: number
  utilization: number
  jobs: Job[]
  nodes: Node[]
  cost: { total_cost_usd: number; teams: Record<string, TeamCost> }
}

export async function request<T>(path: string, body?: object): Promise<T> {
  const response = await fetch('/api' + path, body === undefined ? undefined : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const detail = payload?.detail
    const validation = Array.isArray(detail) ? detail.map(issue => issue.msg).join('. ') : null
    throw new Error(typeof detail === 'string' ? detail : validation || `Request failed (${response.status})`)
  }
  return response.json()
}
