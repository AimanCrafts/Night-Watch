import { Fragment, useState, type DragEvent } from 'react'
import { Card, Chip, Empty, ErrorNote, JsonBlock, Notice, PageHead, ResponseBadge, Stat, Stats } from '../components'
import { ms, plural } from '../format'
import { nightHref } from '../hooks'
import { Icon } from '../icons'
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
  const [dragging, setDragging] = useState(false)

  const load = async (file: File) => {
    setError(null)
    setResults([])
    setOpen(null)
    try {
      setNight(parseNightFile(await file.text()))
      setFileName(file.name)
    } catch (e) {
      setNight(null)
      setError(new Error(`Can't read ${file.name}: ${(e as Error).message}`))
    }
  }

  const drop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file && !running) load(file)
  }

  const run = async () => {
    if (!night) return
    setRunning(true)
    setError(null)
    setResults([])
    setOpen(null)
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
  const finished = !running && results.length > 0 && results.length === total

  return (
    <div className="page">
      <PageHead title="Replay a night" sub="Send a night file to the engine the way the grader does, then compare every answer with the expected one." />

      <Card>
        <div className="replay-setup">
          <label
            className={`drop ${dragging ? 'drop-over' : ''} ${night ? 'drop-loaded' : ''}`}
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={drop}
          >
            <input
              type="file"
              accept=".json,application/json"
              disabled={running}
              onChange={(e) => {
                if (e.target.files?.[0]) load(e.target.files[0])
                e.target.value = '' // so choosing the same file again reloads it
              }}
            />
            <Icon name={night ? 'file' : 'upload'} size={24} />
            {night ? (
              <span>
                <strong>{fileName}</strong>
                <span className="muted">
                  {plural(total, 'delivery', 'deliveries')}
                  {night.night ? `, night ${night.night}` : ''}
                </span>
                <span className="drop-again">Choose another file</span>
              </span>
            ) : (
              <span>
                <strong>Choose a night file</strong>
                <span className="muted">
                  or drop it here, for example <code>night0.json</code>
                </span>
              </span>
            )}
          </label>

          <div className="replay-options">
            <label className="check">
              <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} />
              <span>
                Use a fresh session ID
                <span className="muted small">Lets you replay the same file again and again</span>
              </span>
            </label>
            <label className="field">
              <span>Gap between events in a burst</span>
              <span className="unit">
                <input type="number" min={0} max={1000} value={stagger} onChange={(e) => setStagger(Number(e.target.value))} /> ms
              </span>
            </label>
            <button className="btn primary" disabled={!night || running} onClick={run}>
              <Icon name="play" size={14} />
              {running ? `Replaying ${results.length} of ${total}…` : 'Replay night'}
            </button>
          </div>
        </div>
        <ErrorNote error={error} />
      </Card>

      {results.length > 0 && (
        <>
          {finished && (
            <Notice tone={failed ? 'critical' : 'good'} icon={failed ? 'x' : 'check'}>
              <strong>{failed ? `${failed} of ${total} answers differ.` : `All ${total} answers match.`}</strong>{' '}
              {sessionId && <a href={nightHref(sessionId)}>Open this night</a>}
            </Notice>
          )}
          <Stats>
            <Stat label="Delivered" value={`${results.length} of ${total}`} />
            <Stat label="Match" value={results.length - failed} />
            <Stat label="Differ" value={failed} tone={failed ? 'critical' : undefined} />
            <Stat label="Slowest answer" value={ms(Math.max(...results.map((r) => r.ms)))} />
          </Stats>
          <Card flush title="Answers" sub="Select a row to compare it with the expected answer">
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Result</th>
                    <th className="num">Seq</th>
                    <th>Event</th>
                    <th>Order</th>
                    <th>Answer</th>
                    <th className="num">Time</th>
                    <th>Differences</th>
                  </tr>
                </thead>
                <tbody>
                  {results.map((r) => {
                    const expanded = open === r.index
                    const expected = night?.deliveries[r.index]
                    return (
                      <Fragment key={r.index}>
                        <tr className={`row-link ${expanded ? 'row-open' : ''}`} onClick={() => setOpen(expanded ? null : r.index)}>
                          <td>
                            <button className="expander" aria-expanded={expanded} aria-label={`Compare seq ${r.seq}`}>
                              <Icon name="right" size={14} />
                            </button>
                            {r.problems.length === 0 ? (
                              <Chip tone="good" icon="check">
                                Match
                              </Chip>
                            ) : (
                              <Chip tone="critical" icon="x">
                                Differs
                              </Chip>
                            )}
                          </td>
                          <td className="num">{r.seq}</td>
                          <td>
                            <code>{r.type}</code>
                          </td>
                          <td className="muted">{r.wave === 'seq' ? 'In order' : r.wave === 'ooo' ? 'Out of order' : r.wave}</td>
                          <td>
                            <ResponseBadge status={r.status} decision={r.body.decision} error={r.body.error} />
                          </td>
                          <td className="num">{ms(r.ms)}</td>
                          <td className="wrap">{r.problems.join(' · ') || <span className="muted">–</span>}</td>
                        </tr>
                        {expanded && expected && (
                          <tr className="row-detail">
                            <td colSpan={7}>
                              <div className="grid-2">
                                <div>
                                  <h3>Expected</h3>
                                  <JsonBlock value={{ status: expected.status, body: expected.body }} />
                                </div>
                                <div>
                                  <h3>Got</h3>
                                  <JsonBlock value={{ status: r.status, body: r.body }} />
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
      {!night && results.length === 0 && !error && (
        <Empty icon="replay" title="No replay yet">
          The repo's sample night is at <code>backend/tests/data/night0.json</code>.
        </Empty>
      )}
    </div>
  )
}
