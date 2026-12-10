// Browser port of backend/app/devtools/replay.py: send a night file to /decide the way the
// grader does (seq waves one by one, "ooo" blocks fired together in waves[block].order) and diff.
import { decide } from './api'
import type { DecideBody } from './types'

export interface Delivery {
  event: Record<string, unknown> & { seq?: number; type?: string; session_id?: string }
  wave?: string
  block?: number
  status?: number
  body?: DecideBody
}

export interface NightFile {
  night?: string
  waves?: { kind?: string; order?: number[] }[]
  deliveries: Delivery[]
}

export interface ReplayOutcome {
  index: number
  seq: number | undefined
  type: string | undefined
  wave: string
  status: number
  body: DecideBody
  ms: number
  problems: string[]
}

const COMPARED = ['decision', 'reason_codes', 'matched_rules', 'actions', 'balance_after', 'facts'] as const

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

export function parseNightFile(text: string): NightFile {
  const data = JSON.parse(text)
  if (!data || !Array.isArray(data.deliveries)) throw new Error('not a night file: no "deliveries" array')
  return data as NightFile
}

export function plan(night: NightFile): number[][] {
  const deliveries = night.deliveries
  const waves = night.waves ?? []
  const steps: number[][] = []
  let i = 0
  while (i < deliveries.length) {
    const d = deliveries[i]
    const wave = d.wave ?? 'seq'
    if (wave === 'seq' || d.block === undefined || d.block === null) {
      steps.push([i])
      i += 1
      continue
    }
    let j = i
    while (j < deliveries.length && deliveries[j].wave === wave && deliveries[j].block === d.block) j += 1
    let group = Array.from({ length: j - i }, (_, k) => i + k)
    const order = waves[d.block]?.order
    if (order?.length) {
      const remaining = [...group]
      const ordered: number[] = []
      for (const seq of order) {
        const at = remaining.findIndex((idx) => deliveries[idx].event.seq === seq)
        if (at >= 0) ordered.push(...remaining.splice(at, 1))
      }
      group = [...ordered, ...remaining]
    }
    steps.push(group)
    i = j
  }
  return steps
}

export function compare(expected: Delivery, status: number, body: DecideBody): string[] {
  const problems: string[] = []
  if (expected.status !== undefined && status !== expected.status) {
    problems.push(`status ${status} ≠ expected ${expected.status}`)
  }
  const want = expected.body
  if (!want) return problems
  if (want.error !== undefined) {
    if (body.error !== want.error) problems.push(`error ${JSON.stringify(body.error)} ≠ expected ${JSON.stringify(want.error)}`)
    return problems
  }
  for (const key of COMPARED) {
    if (!(key in want)) {
      if (key === 'facts' && body.facts !== undefined) problems.push('facts present but not expected')
      continue
    }
    const got = body[key]
    if (!same(got, want[key])) {
      problems.push(`${key}: got ${JSON.stringify(got)} · expected ${JSON.stringify(want[key])}`)
    } else if (key === 'facts' && !same(Object.keys(got ?? {}), Object.keys(want.facts ?? {}))) {
      problems.push(`facts key order: got ${Object.keys(got ?? {}).join(', ')}`)
    }
  }
  return problems
}

export function withSession(night: NightFile, sessionId: string): NightFile {
  const copy: NightFile = JSON.parse(JSON.stringify(night))
  for (const d of copy.deliveries) d.event.session_id = sessionId
  return copy
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export async function replay(
  night: NightFile,
  staggerMs: number,
  onProgress: (done: ReplayOutcome[]) => void,
): Promise<ReplayOutcome[]> {
  const results: ReplayOutcome[] = []
  for (const step of plan(night)) {
    await Promise.all(
      step.map(async (idx, k) => {
        if (k) await sleep(k * staggerMs)
        const d = night.deliveries[idx]
        const r = await decide(d.event)
        results.push({
          index: idx,
          seq: d.event.seq,
          type: d.event.type,
          wave: d.wave ?? 'seq',
          status: r.status,
          body: r.body,
          ms: r.ms,
          problems: compare(d, r.status, r.body),
        })
      }),
    )
    onProgress([...results].sort((a, b) => a.index - b.index))
  }
  return results.sort((a, b) => a.index - b.index)
}
