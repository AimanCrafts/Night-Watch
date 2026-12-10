import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, clearToken, getToken, setToken, UNAUTHORIZED_EVENT } from './api'
import { useLocalStorage, useRoute } from './hooks'
import CompilerPage from './pages/Compiler'
import NightPage from './pages/Night'
import OverviewPage from './pages/Overview'
import ReplayPage from './pages/Replay'
import SendPage from './pages/Send'

type Auth = 'checking' | 'ready' | 'login' | 'disabled' | 'down'

export default function App() {
  const [auth, setAuth] = useState<Auth>('checking')
  const [live, setLive] = useState(true)
  const [theme, setTheme] = useLocalStorage('nightwatch.console.theme', 'auto')
  const route = useRoute()

  useEffect(() => {
    if (theme === 'auto') document.documentElement.removeAttribute('data-theme')
    else document.documentElement.setAttribute('data-theme', theme)
  }, [theme])

  const check = useCallback(async () => {
    setAuth('checking')
    try {
      await api.overview()
      setAuth('ready')
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      setAuth(status === 401 ? 'login' : status === 404 ? 'disabled' : 'down')
    }
  }, [])

  useEffect(() => {
    check()
    const onUnauthorized = () => setAuth('login')
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [check])

  if (auth !== 'ready') return <Gate state={auth} onRetry={check} />

  const nav = [
    { href: '#/', label: 'Overview', active: route.page === 'overview' || route.page === 'night' },
    { href: '#/compiler', label: 'Rule compiler', active: route.page === 'compiler' },
    { href: '#/replay', label: 'Replay a night', active: route.page === 'replay' },
    { href: '#/send', label: 'Send an event', active: route.page === 'send' },
  ]

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">◐</span>
          <div>
            <div className="brand-name">NightWatch</div>
            <div className="brand-sub">Risk Desk console</div>
          </div>
        </div>
        <nav>
          {nav.map((n) => (
            <a key={n.href} href={n.href} className={`nav-link ${n.active ? 'nav-active' : ''}`}>
              {n.label}
            </a>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button className={`btn small ${live ? 'live-on' : ''}`} onClick={() => setLive((l) => !l)} title="auto-refresh every 2 s">
            {live ? '● Live' : '❚❚ Paused'}
          </button>
          <select value={theme} onChange={(e) => setTheme(e.target.value)} aria-label="theme">
            <option value="auto">Theme: system</option>
            <option value="light">Theme: light</option>
            <option value="dark">Theme: dark</option>
          </select>
          {getToken() && (
            <button
              className="btn ghost small"
              onClick={() => {
                clearToken()
                check()
              }}
            >
              Sign out
            </button>
          )}
        </div>
      </aside>
      <main className="main">
        {route.page === 'overview' && <OverviewPage live={live} />}
        {route.page === 'night' && <NightPage key={route.sessionId} sessionId={route.sessionId} tab={route.tab} openSeq={route.seq} live={live} />}
        {route.page === 'compiler' && <CompilerPage live={live} />}
        {route.page === 'replay' && <ReplayPage />}
        {route.page === 'send' && <SendPage />}
      </main>
    </div>
  )
}

function Gate({ state, onRetry }: { state: Auth; onRetry: () => void }) {
  const [token, setTokenInput] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setToken(token.trim())
    onRetry()
  }
  return (
    <div className="gate">
      <div className="gate-card">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">◐</span>
          <div>
            <div className="brand-name">NightWatch</div>
            <div className="brand-sub">Risk Desk console</div>
          </div>
        </div>
        {state === 'checking' && <p className="muted">Connecting to the engine…</p>}
        {state === 'login' && (
          <form onSubmit={submit}>
            <label htmlFor="token">Console token</label>
            <input id="token" type="password" autoFocus autoComplete="off" value={token} onChange={(e) => setTokenInput(e.target.value)} />
            <p className="muted small">The CONSOLE_TOKEN value from the server's .env. Kept only in this browser tab.</p>
            <button className="btn primary" disabled={!token.trim()}>
              Open console
            </button>
          </form>
        )}
        {state === 'disabled' && (
          <p>
            The console is switched off on this engine. Set <code>CONSOLE_TOKEN</code> in its <code>.env</code> and restart it.
          </p>
        )}
        {state === 'down' && (
          <>
            <p>The engine is not answering.</p>
            <button className="btn" onClick={onRetry}>
              Try again
            </button>
          </>
        )}
      </div>
    </div>
  )
}
