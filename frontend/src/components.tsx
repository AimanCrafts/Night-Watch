import { useEffect, useState, type ReactNode } from 'react'
import { hourRange, ms as fmtMs } from './format'
import { MONEY_DECISIONS, type Compiled, type Cond, type MoneyDecision, type RuleStatus, type TraceStep } from './types'

// ---------------------------------------------------------------- decisions & status

const DECISION_ICON: Record<string, string> = { APPROVE: '✓', HOLD: '⏸', DECLINE: '✕', ACK: '·' }
const DECISION_TONE: Record<string, string> = { APPROVE: 'good', HOLD: 'warning', DECLINE: 'critical', ACK: 'neutral' }

/** Decision = state, so it uses the reserved status colors, always with an icon and the word. */
export function DecisionBadge({ decision }: { decision?: string | null }) {
  if (!decision) return <span className="muted">–</span>
  return (
    <span className={`badge tone-${DECISION_TONE[decision] ?? 'neutral'}`}>
      <span aria-hidden="true">{DECISION_ICON[decision] ?? '•'}</span>
      {decision}
    </span>
  )
}

export function ResponseBadge({ status, decision, error }: { status: number; decision?: string; error?: string }) {
  if (status === 200) return <DecisionBadge decision={decision} />
  const tone = status >= 500 ? 'critical' : 'serious'
  return (
    <span className={`badge tone-${tone}`}>
      <span aria-hidden="true">!</span>
      {status} {error ?? ''}
    </span>
  )
}

const RULE_STATUS_TONE: Record<RuleStatus, string> = {
  compiled: 'good',
  compiling: 'warning',
  failed: 'critical',
  missing: 'serious',
  disabled: 'neutral',
}
const RULE_STATUS_ICON: Record<RuleStatus, string> = {
  compiled: '✓',
  compiling: '…',
  failed: '✕',
  missing: '?',
  disabled: '–',
}

export function RuleStatusBadge({ status }: { status: RuleStatus }) {
  return (
    <span className={`badge tone-${RULE_STATUS_TONE[status]}`}>
      <span aria-hidden="true">{RULE_STATUS_ICON[status]}</span>
      {status}
    </span>
  )
}

export function Chip({ children, tone = 'neutral', title }: { children: ReactNode; tone?: string; title?: string }) {
  return (
    <span className={`chip tone-${tone}`} title={title}>
      {children}
    </span>
  )
}

// ---------------------------------------------------------------- figures

export function StatTile({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className={`tile ${tone ? `tile-${tone}` : ''}`}>
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub !== undefined && <div className="tile-sub">{sub}</div>}
    </div>
  )
}

/** One whole (money decisions) split into parts. Thin bar + legend with counts; hover shows share. */
export function DecisionBar({ counts, compact = false }: { counts: Record<MoneyDecision, number>; compact?: boolean }) {
  const total = MONEY_DECISIONS.reduce((s, d) => s + (counts[d] ?? 0), 0)
  if (total === 0) return <span className="muted small">no money events yet</span>
  return (
    <div className={`dbar ${compact ? 'dbar-compact' : ''}`}>
      <div className="dbar-track" role="img" aria-label={MONEY_DECISIONS.map((d) => `${d} ${counts[d]}`).join(', ')}>
        {MONEY_DECISIONS.filter((d) => counts[d] > 0).map((d) => (
          <div
            key={d}
            className={`dbar-seg fill-${DECISION_TONE[d]}`}
            style={{ flexGrow: counts[d] }}
            title={`${d}: ${counts[d]} of ${total} (${Math.round((counts[d] / total) * 100)}%)`}
          />
        ))}
      </div>
      {!compact && (
        <div className="dbar-legend">
          {MONEY_DECISIONS.map((d) => (
            <span key={d} className="legend-item">
              <span className={`legend-swatch fill-${DECISION_TONE[d]}`} aria-hidden="true" />
              {d} <strong>{counts[d] ?? 0}</strong>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

export function Meter({ bucket, used, cap }: { bucket: string; used: number; cap: number }) {
  const full = cap > 0 && used >= cap
  const pct = cap > 0 ? Math.min(100, (used / cap) * 100) : 100
  return (
    <div className="meter" title={`${hourRange(bucket)} Dhaka: ${used} of ${cap} analyst holds used`}>
      <div className="meter-head">
        <span>{hourRange(bucket)}</span>
        <span className="tabular">
          {used} / {cap}
          {full && (
            <span className="badge tone-serious meter-flag">
              <span aria-hidden="true">!</span>full
            </span>
          )}
        </span>
      </div>
      <div className="meter-track">
        <div className={`meter-fill ${full ? 'fill-serious' : 'fill-seq'}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- rule conditions

const OP_TEXT: Record<string, string> = {
  eq: '=',
  neq: '≠',
  gt: '>',
  gte: '≥',
  lt: '<',
  lte: '≤',
  in: 'in',
  not_in: 'not in',
  contains_any: 'contains any of',
  is_missing: 'is missing',
}

function valueText(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map((x) => (typeof x === 'string' ? `"${x}"` : JSON.stringify(x))).join(', ')}]`
  if (typeof v === 'string') return `"${v}"`
  return JSON.stringify(v)
}

export function ConditionTree({ cond, facts }: { cond: Cond; facts?: Record<string, unknown> }) {
  if ('all' in cond || 'any' in cond) {
    const isAll = 'all' in cond
    const children = isAll ? (cond as { all: Cond[] }).all : (cond as { any: Cond[] }).any
    return (
      <div className="cond-group">
        <span className={`cond-kw ${isAll ? 'kw-all' : 'kw-any'}`}>
          {isAll ? 'ALL of' : 'ANY of'}
          {children.length === 0 && <em className="muted"> (empty → {isAll ? 'always true' : 'never true'})</em>}
        </span>
        <ul>
          {children.map((c, i) => (
            <li key={i}>
              <ConditionTree cond={c} facts={facts} />
            </li>
          ))}
        </ul>
      </div>
    )
  }
  if ('not' in cond) {
    return (
      <div className="cond-group">
        <span className="cond-kw kw-not">NOT</span>
        <ul>
          <li>
            <ConditionTree cond={cond.not} facts={facts} />
          </li>
        </ul>
      </div>
    )
  }
  const leaf = cond as { fact: string; op: string; value?: unknown }
  const undefinedFact = leaf.fact.startsWith('UNDEFINED:')
  const actual = facts && leaf.fact in facts ? facts[leaf.fact] : undefined
  return (
    <span className="cond-leaf">
      <code className={undefinedFact ? 'fact-undefined' : 'fact'}>{leaf.fact}</code>{' '}
      <span className="op">{OP_TEXT[leaf.op] ?? leaf.op}</span>
      {leaf.op !== 'is_missing' && <code className="val"> {valueText(leaf.value)}</code>}
      {actual !== undefined && <span className="actual">now: {valueText(actual)}</span>}
    </span>
  )
}

export function CompiledRule({ compiled, facts }: { compiled: Compiled; facts?: Record<string, unknown> }) {
  const [raw, setRaw] = useState(false)
  return (
    <div className="compiled">
      <div className="compiled-then">
        <span className="muted small">then</span> <DecisionBadge decision={compiled.then.decision} />
        <Chip>{compiled.then.reason}</Chip>
        {compiled.then.freeze && <Chip tone="critical">freeze account</Chip>}
        <Chip tone={compiled.stop ? 'warning' : 'neutral'}>{compiled.stop ? 'stop: no further rules' : 'keep checking'}</Chip>
        <button className="link small" onClick={() => setRaw((r) => !r)}>
          {raw ? 'tree' : 'JSON'}
        </button>
      </div>
      {raw ? <JsonBlock value={compiled} /> : <ConditionTree cond={compiled.when} facts={facts} />}
    </div>
  )
}

export function Trace({ steps }: { steps: TraceStep[] }) {
  if (!steps.length) return null
  return (
    <ol className="trace">
      {steps.map((s, i) => (
        <li key={i}>
          <span className={`badge tone-${s.ok ? 'good' : 'critical'}`}>
            <span aria-hidden="true">{s.ok ? '✓' : '✕'}</span>
            {s.step}
          </span>{' '}
          <code>{s.model}</code> <span className="muted tabular">{fmtMs(s.ms)}</span>
          {s.errors.length > 0 && (
            <ul className="trace-errors">
              {s.errors.map((e, j) => (
                <li key={j}>{e}</li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ol>
  )
}

// ---------------------------------------------------------------- layout bits

export function JsonBlock({ value }: { value: unknown }) {
  const [copied, setCopied] = useState(false)
  const text = JSON.stringify(value, null, 2)
  return (
    <div className="json">
      <button
        className="json-copy"
        onClick={() => {
          navigator.clipboard?.writeText(text)
          setCopied(true)
          setTimeout(() => setCopied(false), 1200)
        }}
      >
        {copied ? 'copied' : 'copy'}
      </button>
      <pre>{text}</pre>
    </div>
  )
}

export function Tabs<T extends string>({
  tabs,
  active,
  onChange,
}: {
  tabs: { id: T; label: string; count?: number }[]
  active: T
  onChange: (id: T) => void
}) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          aria-selected={active === t.id}
          className={`tab ${active === t.id ? 'tab-active' : ''}`}
          onClick={() => onChange(t.id)}
        >
          {t.label}
          {t.count !== undefined && <span className="tab-count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Drawer({ title, onClose, children }: { title: ReactNode; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="details">
        <header className="drawer-head">
          <h2>{title}</h2>
          <button className="btn ghost" onClick={onClose} aria-label="close">
            ✕
          </button>
        </header>
        <div className="drawer-body">{children}</div>
      </aside>
    </div>
  )
}

export function Card({ title, actions, children, className = '' }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h3>{title}</h3>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function ErrorNote({ error }: { error: Error | null }) {
  if (!error) return null
  return (
    <div className="notice tone-critical" role="alert">
      <span aria-hidden="true">!</span> {error.message}
    </div>
  )
}
