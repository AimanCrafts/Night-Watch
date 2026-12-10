import { useState } from 'react'
import { api, ApiError } from '../api'
import { Card, Chip, CompiledRule, DecisionBadge, Empty, ErrorNote, StatTile, Trace } from '../components'
import { ms, wallTime } from '../format'
import { usePoll } from '../hooks'
import type { CompileResult } from '../types'

const EXAMPLE =
  'If the account has made 3 or more MFS cash-outs in the 10 minutes before this one, and the amount is 20000 Taka or more, hold it for the analysts as mule activity, and keep checking the rest.'

export default function CompilerPage({ live }: { live: boolean }) {
  const snap = usePoll(api.compiler, 'compiler', 3000, live)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CompileResult | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [filter, setFilter] = useState('')

  const run = async () => {
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      setResult(await api.compile(text))
    } catch (e) {
      setError(e instanceof ApiError && e.status === 503 ? new Error(`LLM unavailable: ${e.message}`) : (e as Error))
    } finally {
      setBusy(false)
    }
  }

  const entries = (snap.data?.entries ?? []).filter(
    (e) => !filter || (e.text ?? '').toLowerCase().includes(filter.toLowerCase()) || e.hash.startsWith(filter),
  )

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Rule compiler</h1>
          <p className="muted">
            English rule → JSON condition. The outcome (decision, reason, freeze, stop) comes from a deterministic parser; the condition
            comes from the LLM and is then checked by a deterministic verifier. Only rule text is ever sent to the LLM.
          </p>
        </div>
      </header>

      <Card title="Try a rule" actions={<span className="muted small">does not change the cache or any night</span>}>
        <textarea
          className="rule-input"
          rows={4}
          value={text}
          placeholder={EXAMPLE}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="row">
          <button className="btn primary" disabled={busy || !text.trim()} onClick={run}>
            {busy ? 'Compiling…' : 'Compile'}
          </button>
          <button className="btn ghost" onClick={() => setText(EXAMPLE)}>
            Use example
          </button>
          {result && <span className="muted small">total {ms(result.ms)}</span>}
        </div>
        <ErrorNote error={error} />
        {result && (
          <div className="compile-result">
            <div className="chips">
              <span className="small muted">Parser read the outcome as:</span>
              {result.outcome.decision ? <DecisionBadge decision={result.outcome.decision} /> : <Chip tone="serious">decision ?</Chip>}
              <Chip tone={result.outcome.reason ? 'neutral' : 'serious'}>{result.outcome.reason ?? 'reason ?'}</Chip>
              {result.outcome.freeze && <Chip tone="critical">freeze</Chip>}
              <Chip>{result.outcome.stop === null ? 'stop ?' : result.outcome.stop ? 'stop' : 'keep checking'}</Chip>
            </div>
            {result.errors.length === 0 ? (
              <div className="notice tone-good">
                <span aria-hidden="true">✓</span> Verifier: clean{result.model && <> · by <code>{result.model}</code></>}
              </div>
            ) : (
              <div className="notice tone-serious">
                <span aria-hidden="true">!</span> Verifier found {result.errors.length} issue(s): {result.errors.join(' · ')}
              </div>
            )}
            {result.compiled && <CompiledRule compiled={result.compiled} />}
            <h4>Attempts</h4>
            <Trace steps={result.trace} />
            {result.cached && (
              <p className="small muted">
                This exact text is already cached
                {JSON.stringify(result.cached) === JSON.stringify(result.compiled) ? ' with the same translation.' : ' with a DIFFERENT translation.'}
              </p>
            )}
          </div>
        )}
      </Card>

      <ErrorNote error={snap.error} />
      {snap.data && (
        <>
          <div className="tiles">
            <StatTile label="Cached translations" value={snap.data.entries.filter((e) => e.compiled).length} />
            <StatTile label="Compiling now" value={snap.data.inflight.length} tone={snap.data.inflight.length ? 'warning' : undefined} />
            <StatTile label="Failed (retry after 30 s)" value={snap.data.failed.length} tone={snap.data.failed.length ? 'serious' : undefined} />
          </div>

          {snap.data.inflight.length > 0 && (
            <Card title="Compiling now">
              <ul className="plain">
                {snap.data.inflight.map((f) => (
                  <li key={f.hash}>{f.text}</li>
                ))}
              </ul>
            </Card>
          )}

          <Card
            title="Translation cache"
            actions={<input type="search" placeholder="Filter text or hash…" value={filter} onChange={(e) => setFilter(e.target.value)} />}
          >
            {entries.length === 0 && <Empty>Nothing cached yet.</Empty>}
            {entries.map((e) => (
              <article key={e.hash} className="rule">
                <header className="rule-head">
                  <code className="small">{e.hash.slice(0, 12)}</code>
                  <Chip tone={e.source === 'llm' ? 'neutral' : 'good'}>{e.source ?? '?'}</Chip>
                  {e.model && <code className="small">{e.model}</code>}
                  <span className="muted small">{wallTime(e.at)}</span>
                  {!e.compiled && <Chip tone="critical">✕ failed</Chip>}
                </header>
                {e.text && <blockquote>{e.text}</blockquote>}
                {e.compiled && <CompiledRule compiled={e.compiled} />}
                {e.trace.length > 0 && (
                  <details>
                    <summary className="small">attempts ({e.trace.length})</summary>
                    <Trace steps={e.trace} />
                  </details>
                )}
              </article>
            ))}
          </Card>
        </>
      )}
    </div>
  )
}
