import { useState } from 'react'
import { decide, type DecideResult } from '../api'
import { Card, ErrorNote, JsonBlock, ResponseBadge } from '../components'
import { ms } from '../format'
import { nightHref } from '../hooks'

/** Dhaka wall-clock timestamp, `offsetH` hours from now. */
const dhaka = (offsetH = 0) => new Date(Date.now() + (6 + offsetH) * 3600 * 1000).toISOString().slice(0, 19) + '+06:00'

function templates(sessionId: string, seq: number): Record<string, object> {
  const ts = dhaka()
  const end = dhaka(5.5)
  const customer = {
    id: 'C-1', segment: 'SALARIED', age_band: '26-35', avg_monthly_out: 30000,
    home_geo: 'Dhaka', account_age_days: 900, last_active_days: 1,
  }
  return {
    SESSION_START: {
      session_id: sessionId, seq: 1, received_at: ts, ts, type: 'SESSION_START',
      config: {
        night_start: ts, night_end: end, hold_capacity_per_hour: 5, gap_timeout_ms: 1500,
        accounts: [{ account_id: 'A-1', customer_id: 'C-1', balance: 100000 }],
        rules: {
          version: 'R-1', default: { decision: 'APPROVE', reason: 'NONE' },
          rules: [{
            id: 'R-BIG-NEW', priority: 10, enabled: true,
            text: 'If it is a transfer of 50000 Taka or more to a payee the customer has never paid before, hold it for the analysts as a social engineering scam, and keep checking the rest.',
          }],
        },
      },
    },
    TRANSFER: {
      session_id: sessionId, seq, received_at: ts, ts, type: 'TRANSFER', customer, account_id: 'A-1',
      rail: 'NPSB', device_id: 'D-1', geo: 'Dhaka',
      counterparty: { account_id: 'X-1', bank: 'Test Bank', name: 'Payee', first_seen: null },
      amount: 60000, memo: 'test',
    },
    MFS_CASHOUT: {
      session_id: sessionId, seq, received_at: ts, ts, type: 'MFS_CASHOUT', customer, account_id: 'A-1',
      amount: 5000, agent_id: 'AG-1', geo: 'Dhaka',
    },
    SALARY_CREDIT: {
      session_id: sessionId, seq, received_at: ts, ts, type: 'SALARY_CREDIT', customer, account_id: 'A-1',
      amount: 40000, source: 'ACME Ltd',
    },
    ANALYST_VERDICT: { session_id: sessionId, seq, received_at: ts, ts, type: 'ANALYST_VERDICT', ref_seq: 2, verdict: 'FRAUD' },
    SESSION_END: { session_id: sessionId, seq, received_at: ts, ts, type: 'SESSION_END' },
  }
}

export default function SendPage() {
  const [sessionId, setSessionId] = useState(() => `S-manual-${Math.random().toString(36).slice(2, 7)}`)
  const [seq, setSeq] = useState(2)
  const [text, setText] = useState(() => JSON.stringify(templates(sessionId, 1).SESSION_START, null, 2))
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState<(DecideResult & { sent: unknown })[]>([])
  const [error, setError] = useState<Error | null>(null)

  const send = async () => {
    setBusy(true)
    setError(null)
    try {
      let parsed: unknown = text
      try {
        parsed = JSON.parse(text)
      } catch {
        /* send as-is: the engine should answer 400 MALFORMED_JSON */
      }
      const result = await decide(text)
      setHistory((h) => [{ ...result, sent: parsed }, ...h].slice(0, 30))
      if (result.status === 200 && parsed && typeof parsed === 'object' && 'seq' in parsed) {
        setSeq(Number((parsed as { seq: number }).seq) + 1)
      }
    } catch (e) {
      setError(e as Error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Send an event</h1>
          <p className="muted">
            POST one event to <code>/decide</code>, exactly as the grader would. Start with a SESSION_START, then continue with seq 2, 3, …
          </p>
        </div>
      </header>
      <div className="grid-2">
        <Card title="Event">
          <div className="row wrap">
            <label className="check">
              session <input value={sessionId} onChange={(e) => setSessionId(e.target.value)} />
            </label>
            <label className="check">
              next seq <input type="number" min={1} value={seq} onChange={(e) => setSeq(Number(e.target.value))} />
            </label>
          </div>
          <div className="row wrap">
            {Object.keys(templates(sessionId, seq)).map((name) => (
              <button
                key={name}
                className="btn ghost small"
                onClick={() => setText(JSON.stringify(templates(sessionId, seq)[name], null, 2))}
              >
                {name}
              </button>
            ))}
          </div>
          <textarea className="code-input" rows={22} spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row">
            <button className="btn primary" disabled={busy} onClick={send}>
              {busy ? 'Waiting for the engine…' : 'Send to /decide'}
            </button>
            <a href={nightHref(sessionId)} className="small">
              inspect {sessionId} →
            </a>
          </div>
          <ErrorNote error={error} />
        </Card>
        <Card title="Responses (newest first)">
          {history.length === 0 && <p className="muted">Nothing sent yet.</p>}
          {history.map((h, i) => (
            <div key={history.length - i} className="response">
              <div className="row">
                <ResponseBadge status={h.status} decision={h.body.decision} error={h.body.error} />
                <span className="muted small">
                  seq {(h.sent as { seq?: number })?.seq ?? '?'} · {ms(h.ms)}
                </span>
              </div>
              <JsonBlock value={h.body} />
            </div>
          ))}
        </Card>
      </div>
    </div>
  )
}
