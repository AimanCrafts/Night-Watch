import { useCallback, useEffect, useRef, useState } from 'react'

export interface Poll<T> {
  data: T | null
  error: Error | null
  loading: boolean
  reload: () => void
}

/** Fetch now, then every `intervalMs` while `live` is true. Keeps the last good data on errors. */
export function usePoll<T>(fetcher: () => Promise<T>, key: string, intervalMs: number, live: boolean): Poll<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher

  useEffect(() => {
    setData(null)
    setLoading(true)
  }, [key])

  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const run = async () => {
      try {
        const next = await fetcherRef.current()
        if (!alive) return
        setData(next)
        setError(null)
      } catch (e) {
        if (alive) setError(e as Error)
      } finally {
        if (alive) {
          setLoading(false)
          if (live) timer = setTimeout(run, intervalMs)
        }
      }
    }
    run()
    return () => {
      alive = false
      if (timer) clearTimeout(timer)
    }
  }, [key, intervalMs, live, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, reload }
}

export type NightTab = 'timeline' | 'rules' | 'accounts' | 'holds'
const NIGHT_TABS: NightTab[] = ['timeline', 'rules', 'accounts', 'holds']

export type Route =
  | { page: 'overview' }
  | { page: 'night'; sessionId: string; tab: NightTab; seq: number | null }
  | { page: 'compiler' }
  | { page: 'replay' }
  | { page: 'send' }

function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent)
  switch (parts[0]) {
    case 'night': {
      if (!parts[1]) return { page: 'overview' }
      const seq = parts[2] === 'event' && parts[3] ? Number(parts[3]) : null
      const tab = NIGHT_TABS.includes(parts[2] as NightTab) ? (parts[2] as NightTab) : 'timeline'
      return { page: 'night', sessionId: parts[1], tab, seq: Number.isFinite(seq) ? seq : null }
    }
    case 'compiler':
      return { page: 'compiler' }
    case 'replay':
      return { page: 'replay' }
    case 'send':
      return { page: 'send' }
    default:
      return { page: 'overview' }
  }
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash))
  useEffect(() => {
    const onChange = () => setRoute(parse(window.location.hash))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}

export const nightHref = (sessionId: string, tail = '') => `#/night/${encodeURIComponent(sessionId)}${tail ? `/${tail}` : ''}`

export function useLocalStorage(key: string, initial: string): [string, (v: string) => void] {
  const [value, setValue] = useState(() => localStorage.getItem(key) ?? initial)
  const set = useCallback(
    (v: string) => {
      localStorage.setItem(key, v)
      setValue(v)
    },
    [key],
  )
  return [value, set]
}
