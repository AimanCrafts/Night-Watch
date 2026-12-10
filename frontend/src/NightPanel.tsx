import { useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { DECISIONS, DecisionBar, type Tone } from './components'
import { clock, dhakaHM, plural, share, taka } from './format'
import { MONEY_DECISIONS, type EventRow, type NightSummary } from './types'

const HOUR = 3600 * 1000
const LANE_PX = 26
const REACH_PX = 22 // how far the pointer may be from a mark and still pick it

interface Lane {
  id: string
  label: string
  tone: Tone
}
const LANES: Lane[] = [
  { id: 'ERROR', label: 'Error', tone: 'serious' },
  { id: 'DECLINE', label: 'Declined', tone: 'critical' },
  { id: 'HOLD', label: 'Held', tone: 'warning' },
  { id: 'APPROVE', label: 'Approved', tone: 'good' },
  { id: 'ACK', label: 'Other', tone: 'neutral' },
]

const laneOf = (e: EventRow): string => (e.status !== 200 ? 'ERROR' : (e.response.decision ?? 'ACK'))

interface Point {
  event: EventRow
  lane: number
  at: number // 0..1 across the night
}

/** Every event of a night on a clock: one lane per outcome, one mark per event. */
export function NightStrip({ summary, events, onOpen }: { summary: NightSummary; events: EventRow[]; onOpen: (seq: number) => void }) {
  const plot = useRef<HTMLDivElement>(null)
  const [activeSeq, setActiveSeq] = useState<number | null>(null)

  const { lanes, points, hours } = useMemo(() => {
    const timed = events
      .map((event) => ({ event, t: event.ts ? Date.parse(event.ts) : NaN }))
      .filter((x) => Number.isFinite(x.t))
    const lo = timed.reduce((m, x) => Math.min(m, x.t), Date.parse(summary.night_start))
    const hi = timed.reduce((m, x) => Math.max(m, x.t), Date.parse(summary.night_end))
    const span = hi - lo
    const hasErrors = events.some((e) => e.status !== 200)
    const lanes = LANES.filter((l) => l.id !== 'ERROR' || hasErrors)
    if (!(span > 0)) return { lanes, points: [] as Point[], hours: [] as { at: number; label: string }[] }

    const points = timed
      .map(({ event, t }) => ({ event, lane: lanes.findIndex((l) => l.id === laneOf(event)), at: (t - lo) / span }))
      .filter((p) => p.lane >= 0)
      .sort((a, b) => a.at - b.at || a.event.seq - b.event.seq)
    const step = Math.max(1, Math.ceil(span / HOUR / 8)) * HOUR
    const hours: { at: number; label: string }[] = []
    for (let t = Math.ceil(lo / HOUR) * HOUR; t <= hi; t += step) hours.push({ at: (t - lo) / span, label: dhakaHM(t) })
    return { lanes, points, hours }
  }, [events, summary.night_start, summary.night_end])

  const marks = useMemo(
    () =>
      points.map((p) => (
        <i
          key={p.event.seq}
          className={`mark mark-${lanes[p.lane].tone}`}
          style={{ left: `${p.at * 100}%`, top: p.lane * LANE_PX }}
        />
      )),
    [points, lanes],
  )

  const active = points.find((p) => p.event.seq === activeSeq)

  const nearest = (e: MouseEvent): Point | null => {
    const box = plot.current?.getBoundingClientRect()
    if (!box) return null
    const x = e.clientX - box.left
    const lane = Math.floor((e.clientY - box.top) / LANE_PX)
    let best: Point | null = null
    let bestDistance = REACH_PX
    for (const p of points) {
      const distance = Math.abs(p.at * box.width - x) + (p.lane === lane ? 0 : 12)
      if (distance < bestDistance) {
        best = p
        bestDistance = distance
      }
    }
    return best
  }

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter' && active) return onOpen(active.event.seq)
    if (e.key === 'Escape') return setActiveSeq(null)
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
    e.preventDefault()
    const from = points.findIndex((p) => p.event.seq === activeSeq)
    const to = e.key === 'ArrowRight' ? Math.min(points.length - 1, from + 1) : from < 0 ? points.length - 1 : Math.max(0, from - 1)
    setActiveSeq(points[to]?.event.seq ?? null)
  }

  return (
    <figure className="strip">
      <figcaption>
        Events through the night <span className="muted">Dhaka time</span>
      </figcaption>
      <div className="strip-grid">
        <div className="strip-labels" aria-hidden="true">
          {lanes.map((l) => (
            <span key={l.id} style={{ height: LANE_PX }}>
              {l.label}
            </span>
          ))}
        </div>
        <div className="strip-scroll">
          <div
            ref={plot}
            className="strip-plot"
            style={{ height: lanes.length * LANE_PX }}
            tabIndex={0}
            role="img"
            aria-label={`${plural(points.length, 'event')} between ${clock(summary.night_start)} and ${clock(summary.night_end)}. Use the left and right arrow keys to step through them and Enter to open one. The timeline table lists them all.`}
            onPointerMove={(e) => setActiveSeq(nearest(e)?.event.seq ?? null)}
            onPointerLeave={() => setActiveSeq(null)}
            onBlur={() => setActiveSeq(null)}
            onClick={(e) => {
              const p = nearest(e)
              if (p) onOpen(p.event.seq)
            }}
            onKeyDown={onKeyDown}
          >
            {lanes.map((l, i) => (
              <span key={l.id} className="strip-lane" style={{ top: i * LANE_PX, height: LANE_PX }} />
            ))}
            {hours.map((h) => (
              <span key={h.at} className="strip-hour" style={{ left: `${h.at * 100}%` }}>
                <span>{h.label}</span>
              </span>
            ))}
            {marks}
            {active && <StripTip point={active} tone={lanes[active.lane].tone} />}
          </div>
        </div>
      </div>
    </figure>
  )
}

function StripTip({ point, tone }: { point: Point; tone: Tone }) {
  const { event: e, at, lane } = point
  const pos = `${at * 100}%`
  const outcome = e.status === 200 ? (DECISIONS[e.response.decision ?? '']?.label ?? '–') : `${e.status} ${e.response.error ?? ''}`
  return (
    <>
      <i className={`mark mark-active mark-${tone}`} style={{ left: pos, top: lane * LANE_PX }} />
      {/* shifting by its own position keeps the tip inside the plot at both ends */}
      <div className="strip-tip" style={{ left: pos, top: lane * LANE_PX, transform: `translate(-${pos}, calc(-100% - 4px))` }} aria-live="polite">
        <strong>
          <span className={`tip-key fill-${tone}`} aria-hidden="true" />
          {outcome}
          {e.amount !== null && <> · {taka(e.amount)}</>}
        </strong>
        <span>
          {clock(e.ts)} · seq {e.seq} · {e.type ?? 'unknown'}
        </span>
      </div>
    </>
  )
}

/** The night at a glance: how money events were decided, and when. */
export default function NightPanel({ summary, events, onOpen }: { summary: NightSummary; events: EventRow[]; onOpen: (seq: number) => void }) {
  const counts = summary.decisions
  const total = MONEY_DECISIONS.reduce((s, d) => s + (counts[d] ?? 0), 0)
  return (
    <div className="night-panel">
      <div className="mix">
        <p className="mix-title">
          {total === 0 ? 'No money events decided yet' : `${plural(total, 'money event')} decided`}
        </p>
        <div className="mix-figs">
          {MONEY_DECISIONS.map((d) => (
            <div key={d} className="mix-fig">
              <span className="mix-label">
                <span className={`swatch fill-${DECISIONS[d].tone}`} aria-hidden="true" />
                {DECISIONS[d].past}
              </span>
              <span className="mix-value">{counts[d] ?? 0}</span>
              <span className="mix-share">{share(counts[d] ?? 0, total)}</span>
            </div>
          ))}
        </div>
        <DecisionBar counts={counts} />
      </div>
      <NightStrip summary={summary} events={events} onOpen={onOpen} />
    </div>
  )
}
