import { useState } from 'react'
import { Card, Chip, Empty, ErrorNote, JsonBlock, ResponseBadge, StatTile } from '../components'
import { ms } from '../format'
import { nightHref } from '../hooks'
import { parseNightFile, replay, withSession, type NightFile, type ReplayOutcome } from '../replay'

export default function ReplayPage() {
  const [night, setNight] = useState<NightFile | null>(null)
  const [fileName, setFileName] = useState('')
  const [fresh, setFresh] = useState(true)
  const [stagger, setStagger] = useState(30)
  const [running, setRunning] = useState(false)
  const [results, setResults] = useState<ReplayOutcome[]>([])
  const [sessionId, setSessionId] = useState('')
  const [error, setError] = useState<Error | null>(null)
  const [open, setOpen] = useState<number | null>(null)

  const load = async (file: File) => {
    setError(null)
    setResults([])
    try {
      setNight(parseNightFile(await file.text()))
      setFileName(file.name)
    } catch (e) {
      setNight(null)
      setError(e as Error)
    }
  }

  const run = async () => {
    if (!night) return
    setRunning(true)
    setError(null)
    setResults([])
    const sid = fresh ? `S-console-${Math.random().toString(36).slice(2, 10)}` : String(night.deliveries[0]?.event.session_id ?? '')
    const toSend = fresh ? withSession(night, sid) : night
    setSessionId(sid)
    try {
      await replay(toSend, stagger, setResults)
    } catch (e) {
      setError(e as Error)
    } finally {
      setRunning(false)
    }
  }

  const failed = results.filter((r) => r.problems.length > 0).length
  const total = night?.deliveries.length ?? 0

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Replay a night file</h1>
          <p className="muted">
            Sends every delivery to <code>/decide</code> the way the grader does (seq waves in order, out-of-order blocks fired together)
            and diffs each answer against the file's expected status and body.
          </p>
        </div>
      </header>

      <Card>
        <div className="row wrap">
          <label className="file">
            <input type="file" accept=".json,application/json" onChange={(e) => e.target.files?.[0] && load(e.target.files[0])} />
            <span className="btn">Choose night JSON…</span>
          </label>
          {fileName && (
            <span className="small">
              <code>{fileName}</code> · {total} deliveries{night?.night ? ` · night ${night.night}` : ''}
            </span>
          )}
        </div>
        <div className="row wrap">
          <label className="check">
            <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> Use a fresh session id (safe to
            replay again and again)
          </label>
          <label className="check">
            Burst stagger
            <input type="number" min={0} max={1000} value={stagger} onChange={(e) => setStagger(Number(e.target.value))} /> ms
          </label>
          <button className="btn primary" disabled={!night || running} onClick={run}>
            {running ? 'Replaying…' : 'Replay'}
          </button>
        </div>
        <ErrorNote error={error} />
      </Card>

      {results.length > 0 && (
        <>
          <div className="tiles">
            <StatTile label="Delivered" value={`${results.length} / ${total}`} />
            <StatTile label="Match the expected answer" value={results.length - failed} tone={failed === 0 && !running ? 'good' : undefined} />
            <StatTile label="Differ" value={failed} tone={failed ? 'critical' : undefined} />
            <StatTile label="Slowest answer" value={ms(Math.max(...results.map((r) => r.ms)))} />
          </div>
          {sessionId && (
            <p>
              Inspect this run: <a href={nightHref(sessionId)}>{sessionId} →</a>
            </p>
          )}
          <Card>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Result</th>
                    <th className="num">Seq</th>
                    <th>Type</th>
                    <th>Wave</th>
                    <th>Answer</th>
                    <th className="num">Time</th>
                    <th>Differences</th>
                  </tr>
                </thead>
                <tbody>
                  {results.map((r) => (
                    <tr key={r.index} className="row-link" onClick={() => setOpen(open === r.index ? null : r.index)}>
                      <td>{r.problems.length === 0 ? <Chip tone="good">✓ match</Chip> : <Chip tone="critical">✕ differs</Chip>}</td>
                      <td className="num">{r.seq}</td>
                      <td>
                        <code className="type">{r.type}</code>
                      </td>
                      <td className="small">{r.wave}</td>
                      <td>
                        <ResponseBadge status={r.status} decision={r.body.decision} error={r.body.error} />
                      </td>
                      <td className="num">{ms(r.ms)}</td>
                      <td className="small">{r.problems.join(' · ') || <span className="muted">–</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          {open !== null && night && (
            <div className="grid-2">
              <Card title="Expected">
                <JsonBlock value={{ status: night.deliveries[open].status, body: night.deliveries[open].body }} />
              </Card>
              <Card title="Got">
                <JsonBlock value={(() => { const r = results.find((x) => x.index === open); return { status: r?.status, body: r?.body } })()} />
              </Card>
            </div>
          )}
        </>
      )}
      {!night && results.length === 0 && <Empty>Choose a night file, e.g. backend/tests/data/night0.json.</Empty>}
    </div>
  )
}
