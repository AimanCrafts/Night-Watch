import { useMemo, useState } from 'react'
import { api } from '../api'
import {
  Card,
  Chip,
  CompiledRule,
  DecisionBadge,
  DecisionBar,
  Drawer,
  Empty,
  ErrorNote,
  JsonBlock,
  Meter,
  ResponseBadge,
  RuleStatusBadge,
  StatTile,
  Tabs,
  Trace,
} from '../components'
import { clock, factValue, ms, taka } from '../format'
import { nightHref, usePoll, type NightTab } from '../hooks'
import type { EventRow, NightDetail, Ruleset } from '../types'

type Tab = NightTab

export default function NightPage({ sessionId, tab, openSeq, live }: { sessionId: string; tab: Tab; openSeq: number | null; live: boolean }) {
  const detail = usePoll(() => api.night(sessionId), `night:${sessionId}`, 2000, live)
  // Tab and opened event live in the URL, so any view can be linked: #/night/S-1/rules, #/night/S-1/event/5
  const setTab = (t: Tab) => (window.location.hash = nightHref(sessionId, t))
  const setOpenSeq = (seq: number | null) => (window.location.hash = nightHref(sessionId, seq === null ? tab : `event/${seq}`))
  const d = detail.data

  if (!d) {
    return (
      <div className="page">
        <a href="#/" className="back">
          ← all nights
        </a>
        <ErrorNote error={detail.error} />
        {!detail.error && <Empty>Loading {sessionId}…</Empty>}
      </div>
    )
  }

  const s = d.summary
  const open = openSeq !== null ? d.events.find((e) => e.seq === openSeq) : undefined
  const liveRuleset = d.rulesets.find((r) => r.live)

  return (
    <div className="page">
      <a href="#/" className="back">
        ← all nights
      </a>
      <header className="page-head">
        <div>
          <h1>
            <code>{s.session_id}</code>
          </h1>
          <p className="muted">
            Night {clock(s.night_start)} → {clock(s.night_end)} Dhaka · next expected seq <strong>{s.next_seq}</strong>
          </p>
        </div>
        <div className="chips">
          {s.ended ? <Chip>ended</Chip> : <Chip tone="good">● live</Chip>}
          {liveRuleset && <Chip>ruleset {liveRuleset.version}</Chip>}
        </div>
      </header>
      <ErrorNote error={detail.error} />

      <div className="tiles">
        <StatTile label="Events answered" value={s.events} sub={`${s.accounts} account${s.accounts === 1 ? '' : 's'}`} />
        <StatTile label="Approved" value={s.decisions.APPROVE} />
        <StatTile label="Held" value={s.decisions.HOLD} sub={`${s.open_holds} still open`} />
        <StatTile label="Declined" value={s.decisions.DECLINE} sub={`${s.frozen} account${s.frozen === 1 ? '' : 's'} frozen`} />
        <StatTile
          label="Duplicates · mismatches · stale"
          value={`${s.counters.duplicates} · ${s.counters.mismatches} · ${s.counters.stale}`}
          sub={s.given_up ? `${s.given_up} seq given up` : 'no gaps given up'}
          tone={s.given_up || s.counters.mismatches ? 'serious' : undefined}
        />
      </div>

      <Card title="Decision mix (money events)">
        <DecisionBar counts={s.decisions} />
      </Card>

      {(s.buffered.length > 0 || d.given_up.length > 0) && (
        <div className="notices">
          {s.buffered.length > 0 && (
            <div className="notice tone-warning">
              <span aria-hidden="true">⏸</span> Waiting for seq {s.next_seq}; buffered: {s.buffered.join(', ')} (the gap timer gives
              up after the night's gap_timeout_ms)
            </div>
          )}
          {d.given_up.length > 0 && (
            <div className="notice tone-serious">
              <span aria-hidden="true">!</span> Given up (never arrived in time, later copies get 409 STALE_SEQ):{' '}
              {d.given_up.slice(0, 40).join(', ')}
              {d.given_up.length > 40 && ' …'}
            </div>
          )}
        </div>
      )}

      <Tabs<Tab>
        active={tab}
        onChange={setTab}
        tabs={[
          { id: 'timeline', label: 'Timeline', count: d.events.length },
          { id: 'rules', label: 'Rules', count: liveRuleset?.rules.length },
          { id: 'accounts', label: 'Accounts', count: d.accounts.length },
          { id: 'holds', label: 'Holds & capacity', count: d.holds.length },
        ]}
      />

      {tab === 'timeline' && <Timeline detail={d} onOpen={setOpenSeq} />}
      {tab === 'rules' && <RulesTab rulesets={d.rulesets} />}
      {tab === 'accounts' && <AccountsTab detail={d} />}
      {tab === 'holds' && <HoldsTab detail={d} />}

      {open && <EventDrawer row={open} rulesets={d.rulesets} onClose={() => setOpenSeq(null)} />}
    </div>
  )
}

// ---------------------------------------------------------------- timeline

function Timeline({ detail, onOpen }: { detail: NightDetail; onOpen: (seq: number) => void }) {
  const [type, setType] = useState('')
  const [decision, setDecision] = useState('')
  const [query, setQuery] = useState('')
  const types = useMemo(() => [...new Set(detail.events.map((e) => e.type).filter(Boolean))] as string[], [detail.events])

  const rows = detail.events.filter((e) => {
    if (type && e.type !== type) return false
    const dec = e.status === 200 ? e.response.decision : 'ERROR'
    if (decision && dec !== decision) return false
    if (query) {
      const hay = JSON.stringify([e.seq, e.account_id, e.response.reason_codes, e.response.matched_rules, e.response.error]).toLowerCase()
      if (!hay.includes(query.toLowerCase())) return false
    }
    return true
  })

  return (
    <Card>
      <div className="filters">
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="event type">
          <option value="">All types</option>
          {types.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <select value={decision} onChange={(e) => setDecision(e.target.value)} aria-label="decision">
          <option value="">All decisions</option>
          {['APPROVE', 'HOLD', 'DECLINE', 'ACK', 'ERROR'].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <input
          type="search"
          placeholder="Search seq, account, rule, reason…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <span className="muted small">
          {rows.length} of {detail.events.length}
        </span>
      </div>
      {rows.length === 0 ? (
        <Empty>No events match.</Empty>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th className="num">Seq</th>
                <th>Time</th>
                <th>Type</th>
                <th>Account</th>
                <th className="num">Amount</th>
                <th>Decision</th>
                <th>Reasons</th>
                <th>Matched rules</th>
                <th className="num">Balance after</th>
                <th className="num">Answered in</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.seq} className="row-link" onClick={() => onOpen(e.seq)}>
                  <td className="num">{e.seq}</td>
                  <td className="tabular">{clock(e.ts)}</td>
                  <td>
                    <code className="type">{e.type ?? '–'}</code>
                  </td>
                  <td>{e.account_id ?? <span className="muted">–</span>}</td>
                  <td className="num">{e.amount !== null ? taka(e.amount) : <span className="muted">–</span>}</td>
                  <td>
                    <ResponseBadge status={e.status} decision={e.response.decision} error={e.response.error} />
                  </td>
                  <td className="small">{(e.response.reason_codes ?? []).filter((r) => r !== 'NONE').join(', ') || <span className="muted">–</span>}</td>
                  <td className="small">{(e.response.matched_rules ?? []).join(', ') || <span className="muted">–</span>}</td>
                  <td className="num">{e.response.balance_after !== undefined ? taka(e.response.balance_after) : <span className="muted">–</span>}</td>
                  <td className={`num ${e.ms !== null && e.ms > 7000 ? 'text-critical' : e.ms !== null && e.ms > 3000 ? 'text-warning' : ''}`}>{ms(e.ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

function rulesetAt(rulesets: Ruleset[], seq: number): Ruleset | undefined {
  return [...rulesets].filter((r) => r.from_seq < seq).sort((a, b) => b.from_seq - a.from_seq)[0]
}

function EventDrawer({ row, rulesets, onClose }: { row: EventRow; rulesets: Ruleset[]; onClose: () => void }) {
  const r = row.response
  const ruleset = rulesetAt(rulesets, row.seq)
  const matched = new Set(r.matched_rules ?? [])
  const facts = r.facts
  return (
    <Drawer
      title={
        <>
          seq {row.seq} · <code>{row.type}</code>
        </>
      }
      onClose={onClose}
    >
      <div className="drawer-summary">
        <ResponseBadge status={row.status} decision={r.decision} error={r.error} />
        {(r.reason_codes ?? []).map((c) => (
          <Chip key={c}>{c}</Chip>
        ))}
        {(r.actions ?? []).map((a, i) => (
          <Chip key={i} tone="critical">
            {a.type} {a.account_id}
          </Chip>
        ))}
        <span className="muted small">answered in {ms(row.ms)}</span>
      </div>
      {r.explanation && <p className="explanation">{r.explanation}</p>}

      <dl className="kv">
        <dt>Event time</dt>
        <dd className="tabular">{row.ts ?? '–'}</dd>
        {row.account_id && (
          <>
            <dt>Account</dt>
            <dd>{row.account_id}</dd>
          </>
        )}
        {row.amount !== null && (
          <>
            <dt>Amount</dt>
            <dd>{taka(row.amount)}</dd>
          </>
        )}
        {r.balance_after !== undefined && (
          <>
            <dt>Balance after</dt>
            <dd>{taka(r.balance_after)}</dd>
          </>
        )}
      </dl>

      {facts && Object.keys(facts).length > 0 && (
        <>
          <h4>Facts the rules read</h4>
          <table className="table compact">
            <tbody>
              {Object.entries(facts).map(([k, v]) => (
                <tr key={k}>
                  <td>
                    <code>{k}</code>
                  </td>
                  <td className="tabular">{factValue(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {ruleset && facts !== undefined && (
        <>
          <h4>
            Rules live at this event · ruleset {ruleset.version}{' '}
            <span className="muted small">(default {ruleset.default.decision})</span>
          </h4>
          {ruleset.rules.map((rule) => (
            <div key={rule.id} className={`rule-mini ${matched.has(rule.id) ? 'rule-matched' : ''}`}>
              <div className="rule-mini-head">
                <strong>{rule.id}</strong>
                <span className="muted small">priority {rule.priority}</span>
                {matched.has(rule.id) ? (
                  <Chip tone="good">✓ matched</Chip>
                ) : rule.status === 'compiled' ? (
                  <Chip>not matched</Chip>
                ) : (
                  <RuleStatusBadge status={rule.status} />
                )}
              </div>
              {rule.compiled && <CompiledRule compiled={rule.compiled} facts={{ ...facts, ...(row.event ? eventFacts(row.event) : {}) }} />}
            </div>
          ))}
        </>
      )}

      <h4>Event (as received)</h4>
      {row.event ? <JsonBlock value={row.event} /> : <p className="muted">not stored (the event failed while processing)</p>}
      <h4>Response (stored; duplicates get exactly this)</h4>
      <JsonBlock value={{ status: row.status, body: r }} />
    </Drawer>
  )
}

/** event.* values for the condition tree (they are never echoed in facts). */
function eventFacts(event: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  const walk = (obj: Record<string, unknown>, prefix: string) => {
    for (const [k, v] of Object.entries(obj)) {
      if (v && typeof v === 'object' && !Array.isArray(v)) walk(v as Record<string, unknown>, `${prefix}${k}.`)
      else out[`${prefix}${k}`] = v
    }
  }
  walk(event, 'event.')
  return out
}

// ---------------------------------------------------------------- rules

function RulesTab({ rulesets }: { rulesets: Ruleset[] }) {
  if (!rulesets.length) return <Empty>No ruleset yet.</Empty>
  return (
    <div className="stack">
      {[...rulesets].reverse().map((rs) => (
        <Card
          key={rs.from_seq}
          title={
            <>
              Ruleset {rs.version} <span className="muted small">from seq {rs.from_seq}</span>
            </>
          }
          actions={
            <>
              {rs.live ? <Chip tone="good">● live</Chip> : <Chip>replaced</Chip>}
              <span className="small muted">default</span> <DecisionBadge decision={rs.default.decision} />
            </>
          }
          className={rs.live ? '' : 'card-dim'}
        >
          {rs.rules.length === 0 && <Empty>No rules: every money event gets the default.</Empty>}
          {rs.rules.map((rule) => (
            <article key={rule.id} className="rule">
              <header className="rule-head">
                <strong>{rule.id}</strong>
                <span className="muted small">priority {rule.priority}</span>
                <RuleStatusBadge status={rule.status} />
                {rule.source && (
                  <span className="muted small">
                    translated by {rule.source === 'llm' ? <code>{rule.model}</code> : rule.source}
                  </span>
                )}
              </header>
              <blockquote>{rule.text}</blockquote>
              {rule.compiled ? (
                <CompiledRule compiled={rule.compiled} />
              ) : (
                <p className="muted small">
                  {rule.status === 'compiling'
                    ? 'Compiling now. Money events wait for it (bounded by their 8 s budget).'
                    : rule.status === 'disabled'
                      ? 'Disabled: never evaluated.'
                      : 'Not compiled, so it cannot match. Retried after 30 s.'}
                </p>
              )}
              {rule.trace.length > 0 && (
                <details>
                  <summary className="small">compile attempts ({rule.trace.length})</summary>
                  <Trace steps={rule.trace} />
                </details>
              )}
            </article>
          ))}
        </Card>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- accounts & holds

function AccountsTab({ detail }: { detail: NightDetail }) {
  return (
    <Card>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Account</th>
              <th>Customer</th>
              <th className="num">Opening</th>
              <th className="num">Available now</th>
              <th className="num">Change</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {detail.accounts.map((a) => {
              const change = a.available - a.opening
              return (
                <tr key={a.account_id}>
                  <td>
                    <code>{a.account_id}</code>
                  </td>
                  <td>{a.customer_id}</td>
                  <td className="num">{taka(a.opening)}</td>
                  <td className="num">
                    <strong>{taka(a.available)}</strong>
                  </td>
                  <td className="num">{change === 0 ? '–' : `${change > 0 ? '+' : '−'}${taka(Math.abs(change))}`}</td>
                  <td>
                    {a.frozen_at_seq !== null ? <Chip tone="critical">✕ frozen at seq {a.frozen_at_seq}</Chip> : <Chip tone="good">✓ active</Chip>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function HoldsTab({ detail }: { detail: NightDetail }) {
  return (
    <div className="stack">
      <Card title="Analyst hold capacity per Dhaka hour">
        {detail.hold_capacity.length === 0 ? (
          <Empty>No holds placed yet.</Empty>
        ) : (
          <div className="meters">
            {detail.hold_capacity.map((c) => (
              <Meter key={c.bucket} {...c} />
            ))}
          </div>
        )}
      </Card>
      <Card title="Holds">
        {detail.holds.length === 0 ? (
          <Empty>No holds.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th className="num">Held seq</th>
                  <th>Account</th>
                  <th className="num">Amount</th>
                  <th>Receiver on LEGIT</th>
                  <th>Status</th>
                  <th className="num">Resolved by</th>
                </tr>
              </thead>
              <tbody>
                {detail.holds.map((h) => (
                  <tr key={h.seq}>
                    <td className="num">{h.seq}</td>
                    <td>
                      <code>{h.account_id}</code>
                    </td>
                    <td className="num">{taka(h.amount)}</td>
                    <td>{h.receiver ?? <span className="muted">external</span>}</td>
                    <td>
                      {h.status === 'OPEN' ? (
                        <Chip tone="warning">⏸ open</Chip>
                      ) : h.status === 'RELEASED' ? (
                        <Chip>↩ released (FRAUD)</Chip>
                      ) : (
                        <Chip tone="good">✓ captured (LEGIT)</Chip>
                      )}
                    </td>
                    <td className="num">{h.resolved_by ?? '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Card title="Confirmed fraud payees">
        {detail.fraud_payees.length === 0 ? (
          <Empty>None. A FRAUD verdict on a transfer adds its payee here.</Empty>
        ) : (
          <div className="chips">
            {detail.fraud_payees.map((p) => (
              <Chip key={p} tone="critical">
                {p}
              </Chip>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}
