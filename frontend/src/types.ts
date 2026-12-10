// Shapes of the engine's console API (backend/app/console/api.py) and of /decide answers.

export type Decision = 'APPROVE' | 'HOLD' | 'DECLINE' | 'ACK'
export const MONEY_DECISIONS = ['APPROVE', 'HOLD', 'DECLINE'] as const
export type MoneyDecision = (typeof MONEY_DECISIONS)[number]

export interface Overview {
  uptime_s: number
  journal: boolean
  llm: {
    enabled: boolean
    provider: string
    model: string
    fallback: string | null
    race_after_s: number
    timeout_s: number
    effort: string
  }
  budgets: { compile_wait_s: number; rule_wait_s: number; request_timeout_s: number }
  nights: number
  events: number
  compile_cache: number
  compiling: number
  failed_compiles: number
}

export interface NightSummary {
  session_id: string
  created_at: number
  idle_s: number | null
  events: number
  next_seq: number
  buffered: number[]
  given_up: number
  ended: boolean
  ruleset: string | null
  decisions: Record<MoneyDecision, number>
  accounts: number
  frozen: number
  open_holds: number
  night_start: string
  night_end: string
  counters: { duplicates: number; mismatches: number; stale: number }
}

export interface DecideBody {
  decision?: Decision
  reason_codes?: string[]
  matched_rules?: string[]
  actions?: { type: string; account_id: string }[]
  balance_after?: number
  facts?: Record<string, unknown>
  explanation?: string
  error?: string
}

export interface EventRow {
  seq: number
  type: string | null
  ts: string | null
  account_id: string | null
  amount: number | null
  status: number
  response: DecideBody
  event: Record<string, unknown> | null
  answered_at: number | null
  ms: number | null
}

export interface Account {
  account_id: string
  customer_id: string
  opening: number
  available: number
  frozen_at_seq: number | null
}

export interface Hold {
  seq: number
  account_id: string
  amount: number
  receiver: string | null
  bucket: string
  status: 'OPEN' | 'RELEASED' | 'CAPTURED'
  resolved_by: number | null
}

export interface Capacity {
  bucket: string
  used: number
  cap: number
}

export interface TraceStep {
  step: string
  model: string
  ms: number
  ok: boolean
  errors: string[]
}

export type Cond =
  | { all: Cond[] }
  | { any: Cond[] }
  | { not: Cond }
  | { fact: string; op: string; value?: unknown }

export interface Compiled {
  when: Cond
  then: { decision: string; reason: string; freeze?: boolean }
  stop: boolean
}

export type RuleStatus = 'compiled' | 'compiling' | 'failed' | 'missing' | 'disabled'

export interface RuleRow {
  id: string
  priority: number
  enabled: boolean
  text: string
  hash: string
  status: RuleStatus
  compiled: Compiled | null
  source: string | null
  model: string | null
  trace: TraceStep[]
}

export interface Ruleset {
  from_seq: number
  version: string
  live: boolean
  default: { decision: string; reason: string }
  rules: RuleRow[]
}

export interface NightDetail {
  summary: NightSummary
  events: EventRow[]
  given_up: number[]
  accounts: Account[]
  holds: Hold[]
  hold_capacity: Capacity[]
  fraud_payees: string[]
  rulesets: Ruleset[]
}

export interface CacheEntry {
  hash: string
  text: string | null
  source: string | null
  model: string | null
  at: number | null
  compiled: Compiled | null
  trace: TraceStep[]
}

export interface CompilerSnapshot {
  entries: CacheEntry[]
  inflight: { hash: string; text: string | null }[]
  failed: { hash: string; text: string | null; seconds_ago: number }[]
}

export interface CompileResult {
  compiled: Compiled | null
  model: string | null
  errors: string[]
  outcome: { decision: string | null; reason: string | null; freeze: boolean; stop: boolean | null }
  ms: number
  trace: TraceStep[]
  cached: Compiled | null
}
