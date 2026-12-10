import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import {
  Card,
  Chip,
  CompiledRule,
  DecisionBadge,
  DECISIONS,
  Drawer,
  Empty,
  ErrorNote,
  JsonBlock,
  LiveChip,
  Meter,
  Notice,
  PageHead,
  ResponseBadge,
  RuleStatusBadge,
  Segmented,
  Stat,
  Stats,
  Tabs,
  Trace,
} from '../components'
import { clock, factValue, ms, num, plural, taka } from '../format'
import { nightHref, usePoll, type NightTab } from '../hooks'
import { Icon } from '../icons'
import NightPanel from '../NightPanel'
import type { EventRow, NightDetail, RuleRow, Ruleset } from '../types'

type Tab = NightTab

const Dash = () => <span className="muted">–</span>

export default function NightPage({ sessionId, tab, openSeq, live }: { sessionId: string; tab: Tab; openSeq: number | null; live: boolean }) {
  const detail = usePoll(() => api.night(sessionId), `night:${sessionId}`, 2000, live)
  // Tab and opened event live in the URL, so any view can be linked: #/night/S-1/rules, #/night/S-1/event/5
  const setTab = (t: Tab) => (window.location.hash = nightHref(sessionId, t))
  const setOpenSeq = (seq: number | null) => (window.location.hash = nightHref(sessionId, seq === null ? tab : `event/${seq}`))
  const d = detail.data

  const crumb = (
    <a href="#/" className="crumb">
      <Icon name="left" size={14} /> All nights
    </a>
  )

  if (!d) {
    return (
      <div className="page">
        <PageHead crumb={crumb} title={<span className="mono">{sessionId}</span>} />
        <ErrorNote error={detail.error} />
        {!detail.error && <Empty>Loading this night…</Empty>}
      </div>
    )
  }

  const s = d.summary
  const open = openSeq !== null ? d.events.find((e) => e.seq === openSeq) : undefined
  const liveRuleset = d.rulesets.find((r) => r.live)

  return (
    <div className="page">
      <PageHead
        crumb={crumb}
        title={<span className="mono">{s.session_id}</span>}
        sub={`${clock(s.night_start).slice(0, 5)} to ${clock(s.night_end).slice(0, 5)} in Dhaka. Next expected event is seq ${s.next_seq}.`}
        actions={
          <div className="chips">
            {liveRuleset && <Chip>Ruleset {liveRuleset.version}</Chip>}
            {s.ended ? <Chip>Ended</Chip> : <LiveChip />}
          </div>
        }
      />
      <ErrorNote error={detail.error} />

      {s.buffered.length > 0 && (
        <Notice tone="warning" icon="clock">
          <strong>Waiting for seq {s.next_seq}.</strong> Seq {s.buffered.join(', ')} arrived early and will be answered when it comes, or when
          the night's gap timer runs out.
        </Notice>
      )}
      {d.given_up.length > 0 && (
        <Notice tone="serious" icon="alert">
          <strong>Skipped seq {d.given_up.slice(0, 40).join(', ')}{d.given_up.length > 40 && ' …'}.</strong> It didn't arrive in time, so late
          copies get <code>409 STALE_SEQ</code>.
        </Notice>
      )}

      <Card>
        <NightPanel summary={s} events={d.events} onOpen={setOpenSeq} />
      </Card>

      <Stats>
        <Stat label="Events answered" value={num(s.events)} />
        <Stat label="Accounts" value={num(s.accounts)} sub={s.frozen ? `${s.frozen} frozen` : 'none frozen'} />
        <Stat label="Open holds" value={num(s.open_holds)} sub={`of ${num(d.holds.length)} placed`} />
        <Stat label="Duplicates" value={num(s.counters.duplicates)} sub="same event again" />
        <Stat
          label="Mismatches"
          value={num(s.counters.mismatches)}
          tone={s.counters.mismatches ? 'serious' : undefined}
          sub="same seq, other content"
        />
        <Stat label="Late" value={num(s.counters.stale)} tone={s.given_up ? 'serious' : undefined} sub={`${s.given_up} seq skipped`} />
      </Stats>

      <div className="tabbed">
        <Tabs<Tab>
          active={tab}
          onChange={setTab}
          tabs={[
            { id: 'timeline', label: 'Timeline', count: d.events.length },
            { id: 'rules', label: 'Rules', count: liveRuleset?.rules.length },
            { id: 'accounts', label: 'Accounts', count: d.accounts.length },
            { id: 'holds', label: 'Holds and capacity', count: d.holds.length },
          ]}
        />

        {tab === 'timeline' && <Timeline detail={d} onOpen={setOpenSeq} />}
        {tab === 'rules' && <RulesTab rulesets={d.rulesets} />}
        {tab === 'accounts' && <AccountsTab detail={d} />}
        {tab === 'holds' && <HoldsTab detail={d} />}
      </div>

      {open && <EventDrawer row={open} events={d.events} rulesets={d.rulesets} onOpen={setOpenSeq} onClose={() => setOpenSeq(null)} />}
    </div>
  )
}

// ---------------------------------------------------------------- timeline

const outcomeOf = (e: EventRow) => (e.status === 200 ? (e.response.decision ?? '') : 'ERROR')

function Timeline({ detail, onOpen }: { detail: NightDetail; onOpen: (seq: number) => void }) {
  const [type, setType] = useState('')
  const [outcome, setOutcome] = useState('')
  const [query, setQuery] = useState('')
  const types = useMemo(() => [...new Set(detail.events.map((e) => e.type).filter(Boolean))].sort() as string[], [detail.events])

  // Everything except the outcome filter, so the outcome buttons can show how many each would leave.
  const scoped = detail.events.filter((e) => {
    if (type && e.type !== type) return false
    if (query) {
      const hay = JSON.stringify([e.seq, e.account_id, e.response.reason_codes, e.response.matched_rules, e.response.error]).toLowerCase()
      if (!hay.includes(query.toLowerCase())) return false
    }
    return true
  })
  const rows = outcome ? scoped.filter((e) => outcomeOf(e) === outcome) : scoped
  const count = (o: string) => scoped.filter((e) => outcomeOf(e) === o).length

  return (
    <>
      <div className="filters">
        <Segmented
          label="Outcome"
          value={outcome}
          onChange={setOutcome}
          options={[
            { id: '', label: 'All', count: scoped.length },
            ...['APPROVE', 'HOLD', 'DECLINE', 'ACK'].map((o) => ({ id: o, label: DECISIONS[o].label, count: count(o) })),
            { id: 'ERROR', label: 'Error', count: count('ERROR') },
          ]}
        />
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Event type">
          <option value="">All event types</option>
          {types.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <label className="search">
          <Icon name="search" />
          <input
            type="search"
            aria-label="Search events"
            placeholder="Seq, account, rule or reason"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>
      <Card flush={rows.length > 0}>
        {rows.length === 0 ? (
          <Empty icon="search" title="No events match">
            Try another outcome, event type or search.
          </Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Seq</th>
                  <th>Time</th>
                  <th>Event</th>
                  <th>Outcome</th>
                  <th>Why</th>
                  <th>Account</th>
                  <th className="num">Amount</th>
                  <th className="num">Balance after</th>
                  <th className="num">Answered in</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((e) => (
                  <EventTableRow key={e.seq} e={e} sessionId={detail.summary.session_id} onOpen={onOpen} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  )
}

function EventTableRow({ e, sessionId, onOpen }: { e: EventRow; sessionId: string; onOpen: (seq: number) => void }) {
  const reasons = (e.response.reason_codes ?? []).filter((r) => r !== 'NONE')
  const matched = e.response.matched_rules ?? []
  const slow = e.ms !== null && e.ms > 7000 ? 'critical' : e.ms !== null && e.ms > 3000 ? 'warning' : null
  return (
    <tr className="row-link" onClick={() => onOpen(e.seq)}>
      <td className="tabular">
        <a href={nightHref(sessionId, `event/${e.seq}`)} className="seq" aria-label={`Open event ${e.seq}`}>
          {e.seq}
        </a>
      </td>
      <td className="tabular">{clock(e.ts)}</td>
      <td>{e.type ? <code>{e.type}</code> : <Dash />}</td>
      <td>
        <ResponseBadge status={e.status} decision={e.response.decision} error={e.response.error} />
      </td>
      <td>
        {reasons.length === 0 && matched.length === 0 ? (
          <Dash />
        ) : (
          <div className="two-line">
            <code>{reasons.join(', ') || 'No reason given'}</code>
            {matched.length > 0 && <span className="muted">{matched.join(', ')}</span>}
          </div>
        )}
      </td>
      <td>{e.account_id ? <code>{e.account_id}</code> : <Dash />}</td>
      <td className="num">{e.amount !== null ? taka(e.amount) : <Dash />}</td>
      <td className="num">{e.response.balance_after !== undefined ? taka(e.response.balance_after) : <Dash />}</td>
      <td className="num">
        {slow ? (
          <Chip tone={slow} icon="clock">
            {ms(e.ms)}
          </Chip>
        ) : (
          <span className="muted">{ms(e.ms)}</span>
        )}
      </td>
    </tr>
  )
}

// ---------------------------------------------------------------- event drawer

function rulesetAt(rulesets: Ruleset[], seq: number): Ruleset | undefined {
  return [...rulesets].filter((r) => r.from_seq < seq).sort((a, b) => b.from_seq - a.from_seq)[0]
}

function EventDrawer({
  row,
  events,
  rulesets,
  onOpen,
  onClose,
}: {
  row: EventRow
  events: EventRow[]
  rulesets: Ruleset[]
  onOpen: (seq: number) => void
  onClose: () => void
}) {
  const r = row.response
  const ruleset = rulesetAt(rulesets, row.seq)
  const matched = new Set(r.matched_rules ?? [])
  const facts = r.facts
  const at = events.findIndex((e) => e.seq === row.seq)
  const previous = events[at - 1]?.seq
  const next = events[at + 1]?.seq

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, pre')) return
      if (e.key === 'ArrowLeft' && previous !== undefined) onOpen(previous)
      if (e.key === 'ArrowRight' && next !== undefined) onOpen(next)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [previous, next, onOpen])

  return (
    <Drawer
      label={`Event ${row.seq}`}
      title={
        <>
          <h2>
            <code>{row.type ?? 'Unknown event'}</code>
          </h2>
          <p className="muted">
            Seq {row.seq} at {clock(row.ts)}, answered in {ms(row.ms)}
          </p>
        </>
      }
      actions={
        <>
          <button className="btn icon-btn" disabled={previous === undefined} onClick={() => onOpen(previous)} aria-label="Previous event" title="Previous event (←)">
            <Icon name="left" />
          </button>
          <button className="btn icon-btn" disabled={next === undefined} onClick={() => onOpen(next)} aria-label="Next event" title="Next event (→)">
            <Icon name="right" />
          </button>
        </>
      }
      onClose={onClose}
    >
      <section className={`verdict verdict-${row.status === 200 ? (DECISIONS[r.decision ?? '']?.tone ?? 'neutral') : 'serious'}`}>
        <div className="chips">
          <ResponseBadge status={row.status} decision={r.decision} error={r.error} />
          {(r.reason_codes ?? [])
            .filter((c) => c !== 'NONE')
            .map((c) => (
              <Chip key={c} mono>
                {c}
              </Chip>
            ))}
          {(r.actions ?? []).map((a, i) => (
            <Chip key={i} tone="critical" icon="freeze">
              {a.type} {a.account_id}
            </Chip>
          ))}
        </div>
        {(row.amount !== null || row.account_id || r.balance_after !== undefined) && (
          <dl className="verdict-figs">
            {row.amount !== null && (
              <div>
                <dt>Amount</dt>
                <dd>{taka(row.amount)}</dd>
              </div>
            )}
            {r.balance_after !== undefined && (
              <div>
                <dt>Balance after</dt>
                <dd>{taka(r.balance_after)}</dd>
              </div>
            )}
            {row.account_id && (
              <div>
                <dt>Account</dt>
                <dd>{row.account_id}</dd>
              </div>
            )}
          </dl>
        )}
        {r.explanation && <p className="explanation">{r.explanation}</p>}
      </section>

      {facts && Object.keys(facts).length > 0 && (
        <section>
          <h3>Facts the rules read</h3>
          <dl className="facts">
            {Object.entries(facts).map(([k, v]) => (
              <div key={k}>
                <dt>
                  <code>{k}</code>
                </dt>
                <dd>
                  <code>{factValue(v)}</code>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {ruleset && facts !== undefined && (
        <section>
          <h3>
            Rules in force{' '}
            <span className="muted">
              ruleset {ruleset.version}, {(DECISIONS[ruleset.default.decision]?.label ?? ruleset.default.decision).toLowerCase()} by default
            </span>
          </h3>
          {ruleset.rules.map((rule) => (
            <details key={`${row.seq}:${rule.id}`} className={`rule-mini ${matched.has(rule.id) ? 'rule-matched' : ''}`} open={matched.has(rule.id)}>
              <summary>
                <Icon name="right" size={14} />
                <strong>{rule.id}</strong>
                {matched.has(rule.id) ? (
                  <Chip tone="good" icon="check">
                    Matched
                  </Chip>
                ) : rule.status === 'compiled' ? (
                  <Chip>Not matched</Chip>
                ) : (
                  <RuleStatusBadge status={rule.status} />
                )}
                <span className="muted small">Priority {rule.priority}</span>
              </summary>
              {rule.compiled ? (
                <CompiledRule compiled={rule.compiled} facts={{ ...facts, ...(row.event ? eventFacts(row.event) : {}) }} />
              ) : (
                <p className="muted">{rule.text}</p>
              )}
            </details>
          ))}
        </section>
      )}

      <section>
        <h3>Event as received</h3>
        {row.event ? <JsonBlock value={row.event} /> : <p className="muted">Not stored, because the event failed while processing.</p>}
      </section>
      <section>
        <h3>
          Stored response <span className="muted">duplicates get exactly this</span>
        </h3>
        <JsonBlock value={{ status: row.status, body: r }} />
      </section>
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
  if (!rulesets.length) return <Empty title="No ruleset yet" />
  return (
    <div className="stack">
      {[...rulesets].reverse().map((rs) => (
        <Card
          key={rs.from_seq}
          flush
          title={`Ruleset ${rs.version}`}
          sub={`In force from seq ${rs.from_seq}`}
          actions={
            <>
              <span className="muted small">Otherwise</span>
              <DecisionBadge decision={rs.default.decision} />
              {rs.live ? <LiveChip>In force</LiveChip> : <Chip>Replaced</Chip>}
            </>
          }
          className={rs.live ? '' : 'card-dim'}
        >
          {rs.rules.length === 0 && <Empty title="No rules">Every money event gets the default decision.</Empty>}
          {rs.rules.map((rule) => (
            <RuleArticle key={rule.id} rule={rule} />
          ))}
        </Card>
      ))}
    </div>
  )
}

const RULE_WAITING: Record<string, string> = {
  compiling: 'Being translated now. Money events wait for it, within their 8 s limit.',
  disabled: 'Switched off, so it is never checked.',
}

function RuleArticle({ rule }: { rule: RuleRow }) {
  return (
    <article className="rule">
      <header className="rule-head">
        <h3>{rule.id}</h3>
        <RuleStatusBadge status={rule.status} />
        <span className="muted small">Priority {rule.priority}</span>
      </header>
      <div className="rule-cols">
        <div>
          <p className="rule-col-title">What the rule says</p>
          <p className="rule-text">{rule.text}</p>
        </div>
        <div>
          <p className="rule-col-title">
            How the engine reads it
            {rule.source && (
              <span className="muted">
                {' '}
                {rule.source === 'llm' ? <>translated by <code>{rule.model}</code></> : rule.source === 'seed' ? 'built-in translation' : rule.source === 'db' ? <>saved translation{rule.model && <> by <code>{rule.model}</code></>}</> : `translated by ${rule.source}`}
              </span>
            )}
          </p>
          {rule.compiled ? (
            <CompiledRule compiled={rule.compiled} />
          ) : (
            <p className="muted">{RULE_WAITING[rule.status] ?? 'Not translated yet, so it cannot match. The engine tries again after 30 s.'}</p>
          )}
          {rule.trace.length > 0 && (
            <details className="more">
              <summary>
                <Icon name="right" size={14} /> {plural(rule.trace.length, 'translation attempt')}
              </summary>
              <Trace steps={rule.trace} />
            </details>
          )}
        </div>
      </div>
    </article>
  )
}

// ---------------------------------------------------------------- accounts & holds

function AccountsTab({ detail }: { detail: NightDetail }) {
  return (
    <Card flush>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Account</th>
              <th>Customer</th>
              <th className="num">Opening balance</th>
              <th className="num">Change</th>
              <th className="num">Available now</th>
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
                  <td>
                    <code>{a.customer_id}</code>
                  </td>
                  <td className="num muted">{taka(a.opening)}</td>
                  <td className="num">{change === 0 ? <Dash /> : `${change > 0 ? '+' : '−'}${taka(Math.abs(change))}`}</td>
                  <td className="num">
                    <strong>{taka(a.available)}</strong>
                  </td>
                  <td>
                    {a.frozen_at_seq !== null ? (
                      <Chip tone="critical" icon="freeze">
                        Frozen at seq {a.frozen_at_seq}
                      </Chip>
                    ) : (
                      <Chip tone="good" icon="check">
                        Active
                      </Chip>
                    )}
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
      <Card title="Analyst capacity" sub="Holds placed in each Dhaka hour">
        {detail.hold_capacity.length === 0 ? (
          <Empty icon="pause" title="No holds placed yet" />
        ) : (
          <div className="meters">
            {detail.hold_capacity.map((c) => (
              <Meter key={c.bucket} {...c} />
            ))}
          </div>
        )}
      </Card>
      <Card title="Holds" sub="Payments waiting for, or settled by, an analyst" flush={detail.holds.length > 0}>
        {detail.holds.length === 0 ? (
          <Empty icon="pause" title="No holds" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Held at seq</th>
                  <th>Account</th>
                  <th className="num">Amount</th>
                  <th>Paid to if legit</th>
                  <th>Status</th>
                  <th className="num">Settled at seq</th>
                </tr>
              </thead>
              <tbody>
                {detail.holds.map((h) => (
                  <tr key={h.seq}>
                    <td className="tabular">
                      <a href={nightHref(detail.summary.session_id, `event/${h.seq}`)} className="seq">
                        {h.seq}
                      </a>
                    </td>
                    <td>
                      <code>{h.account_id}</code>
                    </td>
                    <td className="num">{taka(h.amount)}</td>
                    <td>{h.receiver ? <code>{h.receiver}</code> : <span className="muted">External payee</span>}</td>
                    <td>
                      {h.status === 'OPEN' ? (
                        <Chip tone="warning" icon="pause">
                          Open
                        </Chip>
                      ) : h.status === 'RELEASED' ? (
                        <Chip tone="critical" icon="undo">
                          Released (fraud)
                        </Chip>
                      ) : (
                        <Chip tone="good" icon="check">
                          Captured (legit)
                        </Chip>
                      )}
                    </td>
                    <td className="num">{h.resolved_by ?? <Dash />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Card title="Confirmed fraud payees" sub="Added when an analyst marks a transfer as fraud">
        {detail.fraud_payees.length === 0 ? (
          <p className="muted">None yet.</p>
        ) : (
          <div className="chips">
            {detail.fraud_payees.map((p) => (
              <Chip key={p} tone="critical" mono>
                {p}
              </Chip>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}
