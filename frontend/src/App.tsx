import { useCallback, useEffect, useState } from 'react'
import { api, ApiError, clearToken, getToken, setToken, UNAUTHORIZED_EVENT } from './api'
import { Segmented } from './components'
import Gate, { type GateState } from './Gate'
import { useLocalStorage, useRoute, type Route } from './hooks'
import { BrandMark, Icon, type IconName } from './icons'
import CompilerPage from './pages/Compiler'
import NightPage from './pages/Night'
import OverviewPage from './pages/Overview'
import ReplayPage from './pages/Replay'
import SendPage from './pages/Send'
import { applyTheme, THEME_KEY, type Theme } from './theme'

const NAV: { group: string; items: { href: string; label: string; icon: IconName; pages: Route['page'][] }[] }[] = [
  { group: 'Monitor', items: [{ href: '#/', label: 'Overview', icon: 'overview', pages: ['overview', 'night'] }] },
  {
    group: 'Tools',
    items: [
      { href: '#/compiler', label: 'Rule compiler', icon: 'compiler', pages: ['compiler'] },
      { href: '#/replay', label: 'Replay a night', icon: 'replay', pages: ['replay'] },
      { href: '#/send', label: 'Send an event', icon: 'send', pages: ['send'] },
    ],
  },
]

export default function App() {
  const [auth, setAuth] = useState<GateState | 'ready'>('checking')
  const [live, setLive] = useState(true)
  const [theme, setTheme] = useLocalStorage(THEME_KEY, 'auto')
  const route = useRoute()

  useEffect(() => applyTheme(theme), [theme])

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

  if (auth !== 'ready') {
    return (
      <Gate
        state={auth}
        onRetry={check}
        onToken={(token) => {
          setToken(token)
          check()
        }}
      />
    )
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <a href="#/" className="brand">
          <BrandMark />
          <span>
            <span className="brand-name">NightWatch</span>
            <span className="brand-sub">Risk Desk</span>
          </span>
        </a>
        <nav aria-label="Main">
          {NAV.map(({ group, items }) => (
            <div key={group} className="nav-group">
              <p className="nav-title">{group}</p>
              {items.map((n) => {
                const active = n.pages.includes(route.page)
                return (
                  <a key={n.href} href={n.href} className="nav-link" aria-current={active ? 'page' : undefined}>
                    <Icon name={n.icon} size={18} />
                    {n.label}
                  </a>
                )
              })}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button className="switch-row" role="switch" aria-checked={live} onClick={() => setLive((l) => !l)} title="Refreshes every 2 to 3 seconds">
            <span>Auto-refresh</span>
            <span className="switch" aria-hidden="true" />
          </button>
          <Segmented<Theme>
            label="Theme"
            value={theme as Theme}
            onChange={setTheme}
            options={[
              { id: 'auto', label: <Icon name="system" />, title: 'Match system theme' },
              { id: 'light', label: <Icon name="sun" />, title: 'Light theme' },
              { id: 'dark', label: <Icon name="moon" />, title: 'Dark theme' },
            ]}
          />
          {getToken() && (
            <button
              className="nav-link"
              onClick={() => {
                clearToken()
                check()
              }}
            >
              <Icon name="signout" size={18} />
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
