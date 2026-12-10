import { useEffect, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { request, type Snapshot } from './api'
import './style.css'

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const number = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
const traceTeams = ['forecast', 'nlp', 'platform', 'speech', 'vision']

function elapsed(seconds: number) {
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  return [hours ? `${hours}h` : '', minutes ? `${minutes}m` : '', `${seconds % 60}s`].filter(Boolean).join(' ')
}

function App() {
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [key, setKey] = useState(() => crypto.randomUUID())
  const [showHistory, setShowHistory] = useState(false)

  async function update(action?: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await action?.()
      setSnapshot(await request<Snapshot>('/state'))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to reach the broker')
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => { void update() }, [])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void update(async () => {
      await request('/jobs', {
        team: values.get('team'),
        client_key: key,
        gpus: Number(values.get('gpus')),
        estimated_seconds: Number(values.get('minutes')) * 60,
        priority: values.get('priority'),
      })
      setKey(crypto.randomUUID())
    })
  }

  function clock(mode: string, seconds?: number) {
    void update(() => request('/clock', { mode, seconds }))
  }

  const jobs = snapshot?.jobs.filter(job => showHistory || ['queued', 'running'].includes(job.status)) ?? []
  const teams = Object.entries(snapshot?.cost.teams ?? {})

  return (
    <>
      <header className="topbar">
        <div className="container topbar-content">
          <h1>Shared GPU Job Broker</h1>
          <button className="secondary" disabled={busy} onClick={() => void update()}>Refresh</button>
        </div>
      </header>
      <main className="container">
        <div aria-live="polite" className="feedback">
          {error && <p role="alert" className="error">{error}</p>}
          {busy && (
            <p className={snapshot ? 'visually-hidden' : undefined}>
              {snapshot ? 'Updating simulation…' : 'Loading broker…'}
            </p>
          )}
        </div>
        {snapshot && (
          <>
            <section className="summary" aria-label="Broker summary">
              {[
                ['Queued jobs', snapshot.queued],
                ['Running jobs', snapshot.running],
                ['Active nodes', snapshot.nodes.length],
                ['GPU utilization', `${Math.round(snapshot.utilization * 100)}%`],
                ['Total cost', dollars.format(snapshot.cost.total_cost_usd)],
              ].map(([label, value]) => (
                <div className="card metric" key={label}>
                  <span>{label}</span><strong>{value}</strong>
                </div>
              ))}
            </section>

            <div className="controls">
              <section className="card panel">
                <h2>Simulated clock</h2>
                <p className="clock">{elapsed(snapshot.now)}</p>
                <p className="muted">{snapshot.next_event === null ? 'No pending events' : `Next event at ${elapsed(snapshot.next_event)}`}</p>
                <div className="actions">
                  <button disabled={busy || snapshot.next_event === null} onClick={() => clock('step')}>Next event</button>
                  <button className="secondary" disabled={busy} onClick={() => clock('advance', 600)}>+10 minutes</button>
                  <button className="secondary" disabled={busy || snapshot.next_event === null} onClick={() => clock('drain')}>Run to idle</button>
                </div>
              </section>
              <section className="card panel">
                <h2>Submit a job</h2>
                <form onSubmit={submit}>
                  <label>
                    <span id="team-label">Team</span>
                    <select name="team" aria-labelledby="team-label" defaultValue="" required>
                      <option value="" disabled>Select a team</option>
                      {traceTeams.map(team => <option key={team} value={team}>{team}</option>)}
                    </select>
                  </label>
                  <label><span id="gpu-label">GPUs</span><select name="gpus" aria-labelledby="gpu-label">{[1, 2, 4, 8].map(gpu => <option key={gpu}>{gpu}</option>)}</select></label>
                  <label>Estimated minutes<input name="minutes" type="number" min="1" max="525600" defaultValue="30" required /></label>
                  <label><span id="priority-label">Priority</span><select name="priority" aria-labelledby="priority-label" defaultValue="normal">
                    <option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option>
                  </select></label>
                  <button disabled={busy}>Submit job</button>
                </form>
              </section>
            </div>

            <section className="card panel">
              <div className="section-heading">
                <h2>Jobs</h2>
                <label className="checkbox"><input type="checkbox" checked={showHistory} onChange={event => setShowHistory(event.target.checked)} /> Include finished jobs</label>
              </div>
              {jobs.length ? <div className="table-wrap"><table>
                <thead><tr><th>ID</th><th>Team</th><th>GPUs</th><th>Priority</th><th>Status</th><th>Wait</th><th>Action</th></tr></thead>
                <tbody>{jobs.map(job => (
                  <tr key={job.id}>
                    <td>#{job.id}</td><td>{job.team}</td><td>{job.gpus}</td><td>{job.priority}</td>
                    <td><span className={`status ${job.status}`}>{job.status}</span>
                      {job.reserved_node !== null && <small>Reserved on #{job.reserved_node}</small>}</td>
                    <td>{elapsed(job.wait_seconds)}</td>
                    <td>{['queued', 'running'].includes(job.status) && (
                      <button className="secondary compact" disabled={busy} aria-label={`Cancel job ${job.id}`}
                        onClick={() => void update(() => request(`/jobs/${job.id}/cancel`, {}))}>Cancel</button>
                    )}</td>
                  </tr>
                ))}</tbody>
              </table></div> : <p className="empty">{showHistory ? 'No jobs submitted yet.' : 'No queued or running jobs.'}</p>}
            </section>

            <section className="card panel">
              <h2>Node inventory</h2>
              {snapshot.nodes.length ? <div className="table-wrap"><table>
                <thead><tr><th>ID</th><th>Capacity</th><th>Occupied</th><th>Reserved</th><th>Team</th><th>Status</th></tr></thead>
                <tbody>{snapshot.nodes.map(node => (
                  <tr key={node.id}>
                    <td>#{node.id}</td><td>{node.capacity}</td><td>{node.occupied}</td><td>{node.reserved}</td>
                    <td>{node.team}</td><td><span className={`status ${node.status}`}>{node.status}</span></td>
                  </tr>
                ))}</tbody>
              </table></div> : <p className="empty">No active nodes.</p>}
            </section>

            <section className="card panel">
              <h2>Team costs</h2>
              {teams.length ? <div className="table-wrap"><table>
                <thead><tr><th>Team</th><th>GPU-hours</th><th>Startup</th><th>Running</th><th>Idle</th><th>Minimum adjustment</th><th>Total</th></tr></thead>
                <tbody>{teams.map(([team, cost]) => (
                  <tr key={team}>
                    <td>{team}</td><td>{number.format(cost.gpu_hours)}</td>
                    {['startup', 'running', 'idle', 'minimum'].map(phase => <td key={phase}>{dollars.format(cost.phases[phase] ?? 0)}</td>)}
                    <td><strong>{dollars.format(cost.cost_usd)}</strong></td>
                  </tr>
                ))}</tbody>
              </table></div> : <p className="empty">No charges accrued yet.</p>}
            </section>
          </>
        )}
      </main>
    </>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
