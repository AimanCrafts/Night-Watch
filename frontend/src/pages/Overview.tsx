import { api } from '../api'
import { Card, Chip, DecisionBar, Empty, ErrorNote, StatTile } from '../components'
import { duration, wallTime } from '../format'
import { nightHref, usePoll } from '../hooks'

export default function OverviewPage({ live }: { live: boolean }) {
  const overview = usePoll(api.overview, 'overview', 2000, live)
  const nights = usePoll(api.nights, 'nights', 2000, live)
  const o = overview.data

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Engine overview</h1>
          <p className="muted">Live state of the /decide engine in this process. Read-only.</p>
        </div>
      </header>
      <ErrorNote error={overview.error} />

      {o && (
        <>
          <div className="tiles">
            <StatTile label="Nights in memory" value={o.nights} />
            <StatTile label="Events answered" value={o.events.toLocaleString()} />
            <StatTile label="Rule translations cached" value={o.compile_cache} />
            <StatTile
              label="Compiling now"
              value={o.compiling}
              tone={o.compiling ? 'warning' : undefined}
              sub={o.failed_compiles ? `${o.failed_compiles} failed (retrying)` : 'no failures'}
            />
            <StatTile label="Uptime" value={duration(o.uptime_s)} sub={o.journal ? 'Postgres journal on' : 'in memory only'} />
          </div>

          <div className="grid-2">
            <Card title="Rule compiler (LLM)">
              <dl className="kv">
                <dt>Status</dt>
                <dd>
                  {o.llm.enabled ? (
                    <Chip tone="good">✓ enabled</Chip>
                  ) : (
                    <Chip tone="serious">! off: only cached / seeded rules compile</Chip>
                  )}
                </dd>
                <dt>Provider</dt>
                <dd>{o.llm.provider}</dd>
                <dt>Primary model</dt>
                <dd>
                  <code>{o.llm.model}</code>
                </dd>
                <dt>Fallback model</dt>
                <dd>
                  <code>{o.llm.fallback ?? '–'}</code>
                  {o.llm.race_after_s > 0 && <span className="muted"> · raced after {o.llm.race_after_s}s</span>}
                </dd>
                <dt>Per-call timeout</dt>
                <dd>{o.llm.timeout_s}s · thinking: {o.llm.effort}</dd>
              </dl>
            </Card>
            <Card title="Time budgets (grader limit: 8 s per request)">
              <dl className="kv">
                <dt>SESSION_START / RULES_UPDATE</dt>
                <dd>wait up to {o.budgets.compile_wait_s}s for compiles, then ACK</dd>
                <dt>Money event</dt>
                <dd>waits up to {o.budgets.rule_wait_s}s (from arrival) for a pending compile</dd>
                <dt>Hard request timeout</dt>
                <dd>{o.budgets.request_timeout_s}s → 503 TIMEOUT</dd>
                <dt>Storage</dt>
                <dd>
                  {o.journal ? (
                    <Chip tone="good">✓ Postgres journal: survives restarts</Chip>
                  ) : (
                    <Chip tone="warning">⚠ memory only: lost on restart</Chip>
                  )}
                </dd>
              </dl>
            </Card>
          </div>
        </>
      )}

      <Card title="Nights" actions={<span className="muted small">newest first · refreshes every 2 s</span>}>
        <ErrorNote error={nights.error} />
        {nights.data && nights.data.length === 0 && (
          <Empty>
            No nights yet. Send a <code>SESSION_START</code> to <code>/decide</code>, or use <a href="#/replay">Replay</a>{' '}
            with the Night 0 file.
          </Empty>
        )}
        {nights.data && nights.data.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Session</th>
                  <th>Started</th>
                  <th className="num">Events</th>
                  <th>Decisions</th>
                  <th>Ruleset</th>
                  <th>State</th>
                  <th className="num">Idle</th>
                </tr>
              </thead>
              <tbody>
                {nights.data.map((n) => (
                  <tr key={n.session_id} className="row-link" onClick={() => (window.location.hash = nightHref(n.session_id))}>
                    <td>
                      <a href={nightHref(n.session_id)}>
                        <code>{n.session_id}</code>
                      </a>
                    </td>
                    <td className="tabular">{wallTime(n.created_at)}</td>
                    <td className="num">{n.events}</td>
                    <td className="cell-bar">
                      <DecisionBar counts={n.decisions} compact />
                      <span className="small muted tabular">
                        {n.decisions.APPROVE}/{n.decisions.HOLD}/{n.decisions.DECLINE}
                      </span>
                    </td>
                    <td>{n.ruleset ?? '–'}</td>
                    <td className="chips">
                      {n.ended ? <Chip>ended</Chip> : <Chip tone="good">● live</Chip>}
                      {n.buffered.length > 0 && <Chip tone="warning">waiting for seq {n.next_seq}</Chip>}
                      {n.given_up > 0 && <Chip tone="serious">{n.given_up} given up</Chip>}
                      {n.frozen > 0 && <Chip tone="critical">{n.frozen} frozen</Chip>}
                      {n.open_holds > 0 && <Chip tone="warning">{n.open_holds} open hold{n.open_holds === 1 ? '' : 's'}</Chip>}
                    </td>
                    <td className="num">{duration(n.idle_s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
