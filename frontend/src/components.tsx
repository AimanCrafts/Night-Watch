import { useEffect, useRef, useState, type ReactNode } from 'react'
import { hourRange, ms as fmtMs, share } from './format'
import { Icon, type IconName } from './icons'
import { MONEY_DECISIONS, type Compiled, type Cond, type MoneyDecision, type RuleStatus, type TraceStep } from './types'

export type Tone = 'neutral' | 'good' | 'warning' | 'serious' | 'critical'

// ---------------------------------------------------------------- decisions & status

export const DECISIONS: Record<string, { label: string; past: string; tone: Tone; icon: IconName }> = {
  APPROVE: { label: 'Approve', past: 'Approved', tone: 'good', icon: 'check' },
  HOLD: { label: 'Hold', past: 'Held', tone: 'warning', icon: 'pause' },
  DECLINE: { label: 'Decline', past: 'Declined', tone: 'critical', icon: 'x' },
  ACK: { label: 'Ack', past: 'Acknowledged', tone: 'neutral', icon: 'minus' },
}

export function Chip({
  children,
  tone = 'neutral',
  icon,
  mono = false,
  title,
}: {
  children: ReactNode
  tone?: Tone
  icon?: IconName
  mono?: boolean
  title?: string
}) {
  return (
    <span className={`chip tone-${tone} ${mono ? 'chip-mono' : ''}`} title={title}>
      {icon && <Icon name={icon} size={12} />}
      {children}
    </span>
  )
}

export function LiveChip({ children = 'Live' }: { children?: ReactNode }) {
  return (
    <span className="chip tone-good">
      <span className="pulse" aria-hidden="true" />
      {children}
    </span>
  )
}

/** Decision = state, so it uses the reserved status colors, always with an icon and the word. */
export function DecisionBadge({ decision }: { decision?: string | null }) {
  if (!decision) return <span className="muted">–</span>
  const d = DECISIONS[decision]
  return (
    <Chip tone={d?.tone} icon={d?.icon}>
      {d?.label ?? decision}
    </Chip>
  )
}

export function ResponseBadge({ status, decision, error }: { status: number; decision?: string; error?: string }) {
  if (status === 200) return <DecisionBadge decision={decision} />
  return (
    <Chip tone={status >= 500 ? 'critical' : 'serious'} icon="alert">
      {status} {error ?? ''}
    </Chip>
  )
}

const RULE_STATUS: Record<RuleStatus, { label: string; tone: Tone; icon: IconName }> = {
  compiled: { label: 'Compiled', tone: 'good', icon: 'check' },
  compiling: { label: 'Compiling', tone: 'warning', icon: 'clock' },
  failed: { label: 'Failed', tone: 'critical', icon: 'x' },
  missing: { label: 'Not compiled', tone: 'serious', icon: 'alert' },
  disabled: { label: 'Disabled', tone: 'neutral', icon: 'minus' },
}

export function RuleStatusBadge({ status }: { status: RuleStatus }) {
  const s = RULE_STATUS[status]
  return (
    <Chip tone={s.tone} icon={s.icon}>
      {s.label}
    </Chip>
  )
}

// ---------------------------------------------------------------- figures

export function Stats({ children }: { children: ReactNode }) {
  return <dl className="stats">{children}</dl>
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone }) {
  return (
    <div className="stat">
      <dt>{label}</dt>
      <dd className="stat-value">
        {value}
        {tone && (
          <span className={`stat-flag tone-${tone}`}>
            <Icon name={tone === 'good' ? 'check' : 'alert'} size={12} />
          </span>
        )}
      </dd>
      {sub !== undefined && <dd className="stat-sub">{sub}</dd>}
    </div>
  )
}

/** One whole (money decisions) split into parts. The counts always appear as text next to it. */
export function DecisionBar({ counts, thin = false }: { counts: Record<MoneyDecision, number>; thin?: boolean }) {
  const total = MONEY_DECISIONS.reduce((s, d) => s + (counts[d] ?? 0), 0)
  const summary = MONEY_DECISIONS.map((d) => `${DECISIONS[d].past} ${counts[d]}`).join(', ')
  return (
    <div className={`dbar ${thin ? 'dbar-thin' : ''}`} role="img" aria-label={total ? summary : 'No money events yet'}>
      {MONEY_DECISIONS.filter((d) => counts[d] > 0).map((d) => (
        <div
          key={d}
          className={`dbar-seg fill-${DECISIONS[d].tone}`}
          style={{ flexGrow: counts[d] }}
          title={`${DECISIONS[d].past}: ${counts[d]} of ${total} (${share(counts[d], total)})`}
        />
      ))}
    </div>
  )
}

/** A magnitude against a limit. The unfilled track is a lighter step of the fill's own hue. */
export function Gauge({ label, value, fraction, full = false, title }: { label: ReactNode; value: ReactNode; fraction: number; full?: boolean; title?: string }) {
  return (
    <div className="gauge" title={title}>
      <div className="gauge-head">
        <span>{label}</span>
        <span className="gauge-value">{value}</span>
      </div>
      <div className={`gauge-track ${full ? 'gauge-full' : ''}`}>
        <div className="gauge-fill" style={{ width: `${Math.max(0, Math.min(1, fraction)) * 100}%` }} />
      </div>
    </div>
  )
}

export function Meter({ bucket, used, cap }: { bucket: string; used: number; cap: number }) {
  const full = cap > 0 && used >= cap
  return (
    <Gauge
      title={`${hourRange(bucket)} Dhaka: ${used} of ${cap} analyst holds used`}
      label={hourRange(bucket)}
      value={
        <>
          {full && (
            <Chip tone="serious" icon="alert">
              Full
            </Chip>
          )}
          {used} of {cap}
        </>
      }
      fraction={cap > 0 ? used / cap : 1}
      full={full}
    />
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
        <span className="cond-kw">
          {isAll ? 'All of' : 'Any of'}
          {children.length === 0 && <em className="muted"> (empty, so {isAll ? 'always true' : 'never true'})</em>}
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
        <span className="cond-kw">Not</span>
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
      <code className={undefinedFact ? 'fact fact-undefined' : 'fact'}>{leaf.fact}</code>
      <span className="cond-test">
        <span className="op">{OP_TEXT[leaf.op] ?? leaf.op}</span>
        {leaf.op !== 'is_missing' && <code>{valueText(leaf.value)}</code>}
      </span>
      {actual !== undefined && (
        <span className="actual">
          was <code>{valueText(actual)}</code>
        </span>
      )}
    </span>
  )
}

export function CompiledRule({ compiled, facts }: { compiled: Compiled; facts?: Record<string, unknown> }) {
  const [raw, setRaw] = useState(false)
  return (
    <div className="compiled">
      <div className="compiled-bar">
        <div className="chips">
          <DecisionBadge decision={compiled.then.decision} />
          <Chip mono>{compiled.then.reason}</Chip>
          {compiled.then.freeze && (
            <Chip tone="critical" icon="freeze">
              Freezes account
            </Chip>
          )}
          <Chip>{compiled.stop ? 'Stops checking' : 'Keeps checking'}</Chip>
        </div>
        <button className="link" onClick={() => setRaw((r) => !r)}>
          {raw ? 'Show conditions' : 'Show JSON'}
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
          <div className="chips">
            <Chip tone={s.ok ? 'good' : 'critical'} icon={s.ok ? 'check' : 'x'}>
              {s.step}
            </Chip>
            <code>{s.model}</code>
            <span className="muted small tabular">{fmtMs(s.ms)}</span>
          </div>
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

// ---------------------------------------------------------------- layout

export function PageHead({ title, sub, crumb, actions }: { title: ReactNode; sub?: ReactNode; crumb?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        {crumb}
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {actions && <div className="page-head-actions">{actions}</div>}
    </header>
  )
}

/** `flush` lets a table or list run edge to edge inside the panel. */
export function Card({
  title,
  sub,
  actions,
  children,
  flush = false,
  className = '',
}: {
  title?: ReactNode
  sub?: ReactNode
  actions?: ReactNode
  children: ReactNode
  flush?: boolean
  className?: string
}) {
  return (
    <section className={`card ${flush ? 'card-flush' : ''} ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <p className="card-sub">{sub}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  )
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: { id: T; label: ReactNode; count?: number; title?: string }[]
  value: T
  onChange: (id: T) => void
  label: string
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={value === o.id} title={o.title} aria-label={o.title} onClick={() => onChange(o.id)}>
          {o.label}
          {o.count !== undefined && <span className="seg-count">{o.count}</span>}
        </button>
      ))}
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
        <button key={t.id} role="tab" aria-selected={active === t.id} className="tab" onClick={() => onChange(t.id)}>
          {t.label}
          {t.count !== undefined && <span className="tab-count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Drawer({ title, actions, label, onClose, children }: { title: ReactNode; actions?: ReactNode; label: string; onClose: () => void; children: ReactNode }) {
  const panel = useRef<HTMLElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    panel.current?.focus()
    document.body.classList.add('drawer-open')
    return () => {
      document.body.classList.remove('drawer-open')
      before?.focus?.()
    }
  }, [])

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside ref={panel} tabIndex={-1} className="drawer" role="dialog" aria-modal="true" aria-label={label} onClick={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <div className="drawer-title">{title}</div>
          <div className="drawer-actions">
            {actions}
            <button className="btn icon-btn" onClick={onClose} aria-label="Close" title="Close (Esc)">
              <Icon name="x" />
            </button>
          </div>
        </header>
        {/* keyed, so moving to another item starts at the top again */}
        <div className="drawer-body" key={label}>
          {children}
        </div>
      </aside>
    </div>
  )
}

export function Empty({ title, children, icon = 'moon' }: { title?: ReactNode; children?: ReactNode; icon?: IconName }) {
  return (
    <div className="empty">
      <Icon name={icon} size={24} />
      {title && <strong>{title}</strong>}
      {children && <p>{children}</p>}
    </div>
  )
}

export function Notice({ tone, icon, children, alert = false }: { tone: Tone; icon: IconName; children: ReactNode; alert?: boolean }) {
  return (
    <div className={`notice tone-${tone}`} role={alert ? 'alert' : undefined}>
      <Icon name={icon} />
      <div>{children}</div>
    </div>
  )
}

export function ErrorNote({ error }: { error: Error | null }) {
  if (!error) return null
  return (
    <Notice tone="critical" icon="alert" alert>
      {error.message}
    </Notice>
  )
}

// ---------------------------------------------------------------- JSON

const JSON_TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g

/** Splits pretty-printed JSON into colored spans. React escapes the text, so event content stays inert. */
function highlight(text: string): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  for (const m of text.matchAll(JSON_TOKEN)) {
    const at = m.index
    if (at > last) out.push(text.slice(last, at))
    const kind = m[1] ? (m[2] ? 'key' : 'str') : 'lit'
    out.push(
      <span key={at} className={`j-${kind}`}>
        {m[0]}
      </span>,
    )
    last = at + m[0].length
  }
  out.push(text.slice(last))
  return out
}

export function JsonBlock({ value }: { value: unknown }) {
  const [copied, setCopied] = useState(false)
  const text = JSON.stringify(value, null, 2) ?? 'null'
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
        <Icon name={copied ? 'check' : 'copy'} size={12} />
        {copied ? 'Copied' : 'Copy'}
      </button>
      <pre tabIndex={0}>{highlight(text)}</pre>
    </div>
  )
}
