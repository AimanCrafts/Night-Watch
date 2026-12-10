import { api } from '../api'
import { Card, Chip, DecisionBar, Empty, ErrorNote, Gauge, LiveChip, PageHead, Stat, Stats } from '../components'
import { clock, duration, num, wallTime } from '../format'
import { nightHref, usePoll } from '../hooks'
import { Icon } from '../icons'
import NightPanel from '../NightPanel'
import type { NightSummary, Overview } from '../types'

const GRADER_LIMIT_S = 8

export default function OverviewPage({ live }: { live: boolean }) {
  const overview = usePoll(api.overview, 'overview', 2000, live)
  const nights = usePoll(api.nights, 'nights', 2000, live)
  const o = overview.data
  const latest = nights.data?.[0]

  return (
    <div className="page">
      <PageHead title="Overview" sub="What the fraud engine is deciding right now." />
      <ErrorNote error={overview.error ?? nights.error} />

      {latest && <LatestNight key={latest.session_id} night={latest} live={live} />}

      {o && (
        <Stats>
          <Stat label="Nights" value={num(o.nights)} sub="in memory" />
          <Stat label="Events answered" value={num(o.events)} sub="across all nights" />
          <Stat label="Rule translations" value={num(o.compile_cache)} sub="in the cache" />
          <Stat
            label="Compiling now"
            value={o.compiling}
            tone={o.failed_compiles ? 'serious' : undefined}
            sub={o.failed_compiles ? `${o.failed_compiles} failed, retrying` : 'no failures'}
          />
          <Stat label="Uptime" value={duration(o.uptime_s)} sub={o.journal ? 'saved to Postgres' : 'not saved, lost on restart'} />
        </Stats>
      )}

      {nights.data && (
        <Card title="All nights" sub="Newest first" flush={nights.data.length > 0}>
          {nights.data.length === 0 ? (
            <Empty title="No nights yet">
              <a href="#/replay">Replay a night file</a>, or <a href="#/send">send a SESSION_START event</a> to begin one.
            </Empty>
          ) : (
            <NightsTable nights={nights.data} />
          )}
        </Card>
      )}

      {o && <EngineSettings o={o} />}
    </div>
  )
}

function NightState({ n }: { n: NightSummary }) {
  return (
    <div className="chips">
      {n.ended ? <Chip>Ended</Chip> : <LiveChip />}
      {n.buffered.length > 0 && (
        <Chip tone="warning" icon="clock">
          Waiting for seq {n.next_seq}
        </Chip>
      )}
      {n.given_up > 0 && (
        <Chip tone="serious" icon="alert">
          {n.given_up} skipped
        </Chip>
      )}
      {n.frozen > 0 && (
        <Chip tone="critical" icon="freeze">
          {n.frozen} frozen
        </Chip>
      )}
      {n.open_holds > 0 && (
        <Chip tone="warning" icon="pause">
          {n.open_holds} open {n.open_holds === 1 ? 'hold' : 'holds'}
        </Chip>
      )}
    </div>
  )
}

function LatestNight({ night, live }: { night: NightSummary; live: boolean }) {
  const detail = usePoll(() => api.night(night.session_id), `night:${night.session_id}`, 2000, live)
  return (
    <Card
      title={
        <>
          Latest night <a href={nightHref(night.session_id)} className="mono">{night.session_id}</a>
        </>
      }
      sub={`${clock(night.night_start).slice(0, 5)} to ${clock(night.night_end).slice(0, 5)} in Dhaka`}
      actions={
        <>
          <NightState n={night} />
          <a className="btn" href={nightHref(night.session_id)}>
            Open night <Icon name="right" size={14} />
          </a>
        </>
      }
    >
      <NightPanel
        summary={night}
        events={detail.data?.events ?? []}
        onOpen={(seq) => (window.location.hash = nightHref(night.session_id, `event/${seq}`))}
      />
    </Card>
  )
}

function NightsTable({ nights }: { nights: NightSummary[] }) {
  return (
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
          </tr>
        </thead>
        <tbody>
          {nights.map((n) => (
            <tr key={n.session_id} className="row-link" onClick={() => (window.location.hash = nightHref(n.session_id))}>
              <td>
                <a href={nightHref(n.session_id)} className="mono">
                  {n.session_id}
                </a>
              </td>
              <td>
                <div className="two-line">
                  <span className="tabular">{wallTime(n.created_at)}</span>
                  <span className="muted">{n.idle_s === null ? 'quiet since restart' : `last event ${duration(n.idle_s)} ago`}</span>
                </div>
              </td>
              <td className="num">{num(n.events)}</td>
              <td>
                <div className="two-line decisions">
                  <DecisionBar counts={n.decisions} thin />
                  <span className="muted tabular">
                    {num(n.decisions.APPROVE)} approved, {num(n.decisions.HOLD)} held, {num(n.decisions.DECLINE)} declined
                  </span>
                </div>
              </td>
              <td>{n.ruleset ?? <span className="muted">–</span>}</td>
              <td>
                <NightState n={n} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function EngineSettings({ o }: { o: Overview }) {
  const limits = [
    { label: 'New rules: wait for translation', s: o.budgets.compile_wait_s },
    { label: 'Money event: wait for a pending rule', s: o.budgets.rule_wait_s },
    { label: 'Any request: give up with 503', s: o.budgets.request_timeout_s },
  ]
  return (
    <div className="grid-2">
      <Card
        title="Rule compiler"
        sub="Turns English rules into conditions"
        actions={
          o.llm.enabled ? (
            <Chip tone="good" icon="check">
              On
            </Chip>
          ) : (
            <Chip tone="serious" icon="alert" title="Only cached and seeded rules compile">
              Off
            </Chip>
          )
        }
      >
        <dl className="kv">
          <dt>Provider</dt>
          <dd className="cap">{o.llm.provider}</dd>
          <dt>Main model</dt>
          <dd>
            <code>{o.llm.model}</code>
          </dd>
          <dt>Backup model</dt>
          <dd>
            <code>{o.llm.fallback ?? '–'}</code>
            {o.llm.race_after_s > 0 && <span className="muted"> joins after {o.llm.race_after_s} s</span>}
          </dd>
          <dt>Time per call</dt>
          <dd>up to {o.llm.timeout_s} s</dd>
          <dt>Thinking</dt>
          <dd className="cap">{o.llm.effort}</dd>
        </dl>
      </Card>
      <Card title="Time limits" sub={`Each bar is a share of the grader's ${GRADER_LIMIT_S} s per request`}>
        <div className="stack-sm">
          {limits.map((l) => (
            <Gauge key={l.label} label={l.label} value={`${l.s} s`} fraction={l.s / GRADER_LIMIT_S} title={`${l.label}: ${l.s} s of ${GRADER_LIMIT_S} s`} />
          ))}
        </div>
      </Card>
    </div>
  )
}
