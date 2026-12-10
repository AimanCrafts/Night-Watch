import { useState, type FormEvent } from 'react'
import { BrandMark } from './icons'

export type GateState = 'checking' | 'login' | 'disabled' | 'down'

export default function Gate({ state, onRetry, onToken }: { state: GateState; onRetry: () => void; onToken: (token: string) => void }) {
  const [token, setTokenInput] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    onToken(token.trim())
  }
  return (
    <div className="gate">
      <div className="gate-side">
        <div className="brand">
          <BrandMark size={36} />
          <span>
            <span className="brand-name">NightWatch</span>
            <span className="brand-sub">Risk Desk</span>
          </span>
        </div>

        <div className="gate-main">
          {state === 'checking' && <p className="muted">Connecting to the engine…</p>}
          {state === 'login' && (
            <>
              <h1>Sign in to the Risk Desk</h1>
              <p className="muted">See what the fraud engine decided overnight, and which rule made the call.</p>
              <form onSubmit={submit}>
                <label htmlFor="token">Console token</label>
                <input id="token" type="password" autoFocus autoComplete="off" value={token} onChange={(e) => setTokenInput(e.target.value)} />
                <p className="muted small">
                  Use the <code>CONSOLE_TOKEN</code> value from the server's <code>.env</code>. It stays in this browser tab.
                </p>
                <button className="btn primary large" disabled={!token.trim()}>
                  Open console
                </button>
              </form>
            </>
          )}
          {state === 'disabled' && (
            <>
              <h1>The console is off</h1>
              <p className="muted">
                Set <code>CONSOLE_TOKEN</code> in this engine's <code>.env</code>, then restart it.
              </p>
            </>
          )}
          {state === 'down' && (
            <>
              <h1>The engine isn't answering</h1>
              <p className="muted">Check that it is running, then try again.</p>
              <button className="btn primary large" onClick={onRetry}>
                Try again
              </button>
            </>
          )}
        </div>
      </div>
      <div className="gate-night" aria-hidden="true">
        <NightDial />
      </div>
    </div>
  )
}

const point = (deg: number, r: number): string => {
  const a = (deg * Math.PI) / 180
  return `${(300 + r * Math.sin(a)).toFixed(2)} ${(300 - r * Math.cos(a)).toFixed(2)}`
}

/** A watch dial with the night shift (22:30 to 04:00) lit around its edge and the current Dhaka time on it. */
function NightDial() {
  const [hours] = useState(() => {
    const dhaka = new Date(Date.now() + 6 * 3600 * 1000)
    return dhaka.getUTCHours() + dhaka.getUTCMinutes() / 60
  })
  return (
    <svg viewBox="0 0 600 600" className="dial">
      <circle cx="300" cy="300" r="288" className="dial-ring" />
      {Array.from({ length: 60 }, (_, i) => {
        const deg = i * 6
        const major = i % 5 === 0
        return <path key={i} d={`M${point(deg, 272)}L${point(deg, major ? 246 : 262)}`} className={major ? 'dial-major' : 'dial-minor'} />
      })}
      <path d={`M${point(315, 288)}A288 288 0 0 1 ${point(120, 288)}`} className="dial-shift" />
      <path d={`M${point(hours * 30, 152)}L${point(hours * 30, 238)}`} className="dial-hand" />
      <circle cx="300" cy="300" r="140" className="dial-moon-dark" />
      <path d="M258 166.5a140 140 0 1 0 176.2 175.5 118 118 0 0 1-176.2-175.5z" className="moon-fill" />
    </svg>
  )
}
