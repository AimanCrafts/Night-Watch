import { useState } from 'react'
import { api, ApiError } from '../api'
import { Card, Chip, CompiledRule, DecisionBadge, Empty, ErrorNote, Notice, PageHead, Stat, Stats, Trace } from '../components'
import { ms, plural, wallTime } from '../format'
import { usePoll } from '../hooks'
import { Icon } from '../icons'
import type { CacheEntry, CompileResult } from '../types'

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
      setError(e instanceof ApiError && e.status === 503 ? new Error(`The LLM is unavailable: ${e.message}`) : (e as Error))
    } finally {
      setBusy(false)
    }
  }

  const entries = (snap.data?.entries ?? []).filter(
    (e) => !filter || (e.text ?? '').toLowerCase().includes(filter.toLowerCase()) || e.hash.startsWith(filter),
  )

  return (
    <div className="page">
      <PageHead title="Rule compiler" sub="Write a fraud rule in plain English and see the conditions the engine would check." />

      <div className="grid-2">
        <Card title="Try a rule" sub="A test only: the cache and your nights stay as they are">
          <textarea aria-label="Rule text" className="rule-input" rows={7} value={text} placeholder={EXAMPLE} onChange={(e) => setText(e.target.value)} />
          <div className="actions">
            <button className="btn primary" disabled={busy || !text.trim()} onClick={run}>
              {busy ? 'Compiling…' : 'Compile rule'}
            </button>
            <button className="btn" onClick={() => setText(EXAMPLE)}>
              Use the example
            </button>
          </div>
          <p className="muted small">Only the rule text is sent to the LLM. The decision is read by a fixed parser, and a verifier checks the result.</p>
        </Card>

        <Card title="Result" sub={result ? `Took ${ms(result.ms)}` : undefined}>
          <ErrorNote error={error} />
          {busy && <Empty icon="clock" title="Compiling…" />}
          {!busy && !result && !error && (
            <Empty icon="compiler" title="Nothing compiled yet">
              The conditions appear here, with every LLM attempt.
            </Empty>
          )}
          {result && <Result result={result} />}
        </Card>
      </div>

      <ErrorNote error={snap.error} />
      {snap.data && (
        <>
          <Stats>
            <Stat label="Cached translations" value={snap.data.entries.filter((e) => e.compiled).length} />
            <Stat label="Compiling now" value={snap.data.inflight.length} />
            <Stat
              label="Failed"
              value={snap.data.failed.length}
              tone={snap.data.failed.length ? 'serious' : undefined}
              sub={snap.data.failed.length ? 'tried again after 30 s' : undefined}
            />
          </Stats>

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
            flush={entries.length > 0}
            title="Translation cache"
            sub="Shared by every night"
            actions={
              <label className="search">
                <Icon name="search" />
                <input type="search" aria-label="Filter the cache" placeholder="Rule text or hash" value={filter} onChange={(e) => setFilter(e.target.value)} />
              </label>
            }
          >
            {entries.length === 0 && (
              <Empty icon="search" title={filter ? 'No translations match' : 'Nothing cached yet'}>
                {filter ? 'Try other words, or the start of a hash.' : 'Rules appear here once a night uses them.'}
              </Empty>
            )}
            {entries.map((e) => (
              <CacheRow key={e.hash} e={e} />
            ))}
          </Card>
        </>
      )}
    </div>
  )
}

function Result({ result }: { result: CompileResult }) {
  const o = result.outcome
  return (
    <div className="stack-sm">
      {result.errors.length === 0 ? (
        <Notice tone="good" icon="check">
          Passed the verifier{result.model && <>, translated by <code>{result.model}</code></>}.
        </Notice>
      ) : (
        <Notice tone="serious" icon="alert">
          <strong>The verifier found {plural(result.errors.length, 'problem')}.</strong> {result.errors.join(' · ')}
        </Notice>
      )}

      <section>
        <h3>Outcome, from the parser</h3>
        <div className="chips">
          {o.decision ? <DecisionBadge decision={o.decision} /> : <Chip tone="serious" icon="alert">No decision found</Chip>}
          {o.reason ? <Chip mono>{o.reason}</Chip> : <Chip tone="serious" icon="alert">No reason found</Chip>}
          {o.freeze && <Chip tone="critical" icon="freeze">Freezes account</Chip>}
          <Chip>{o.stop === null ? 'Stop or continue unclear' : o.stop ? 'Stops checking' : 'Keeps checking'}</Chip>
        </div>
      </section>

      {result.compiled && (
        <section>
          <h3>Compiled rule</h3>
          <CompiledRule compiled={result.compiled} />
        </section>
      )}

      {result.trace.length > 0 && (
        <section>
          <h3>Attempts</h3>
          <Trace steps={result.trace} />
        </section>
      )}

      {result.cached && (
        <p className="small muted">
          This exact text is already cached
          {JSON.stringify(result.cached) === JSON.stringify(result.compiled) ? ', with the same translation.' : ', with a different translation.'}
        </p>
      )}
    </div>
  )
}

const SOURCES: Record<string, string> = { llm: 'LLM', seed: 'Built in', db: 'Saved' }

function CacheRow({ e }: { e: CacheEntry }) {
  return (
    <details className="cache-row">
      <summary>
        <Icon name="right" size={14} />
        <span className="cache-text">{e.text ?? <code>{e.hash.slice(0, 12)}</code>}</span>
        <span className="chips">
          {e.compiled ? <DecisionBadge decision={e.compiled.then.decision} /> : <Chip tone="critical" icon="x">Failed</Chip>}
          <Chip title="Where this translation came from">{SOURCES[e.source ?? ''] ?? e.source ?? 'Unknown source'}</Chip>
        </span>
      </summary>
      <div className="cache-body">
        {e.compiled && <CompiledRule compiled={e.compiled} />}
        <Trace steps={e.trace} />
        <p className="muted small">
          <code>{e.hash.slice(0, 12)}</code>
          {e.model && (
            <>
              {' '}by <code>{e.model}</code>
            </>
          )}
          {e.at && <> at {wallTime(e.at)}</>}
        </p>
      </div>
    </details>
  )
}
