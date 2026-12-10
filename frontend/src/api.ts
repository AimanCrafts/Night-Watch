import type { CompileResult, CompilerSnapshot, DecideBody, NightDetail, NightSummary, Overview } from './types'

const TOKEN_KEY = 'nightwatch.console.token'
export const UNAUTHORIZED_EVENT = 'nightwatch:unauthorized'

export const getToken = (): string => sessionStorage.getItem(TOKEN_KEY) ?? ''
export const setToken = (token: string): void => sessionStorage.setItem(TOKEN_KEY, token)
export const clearToken = (): void => sessionStorage.removeItem(TOKEN_KEY)

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let response: Response
  try {
    response = await fetch(path, { ...init, headers, cache: 'no-store' })
  } catch {
    throw new ApiError(0, 'engine unreachable')
  }
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    let message = response.statusText || `HTTP ${response.status}`
    try {
      const body = await response.json()
      message = body.detail || body.error || message
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, message)
  }
  return response.json() as Promise<T>
}

export const api = {
  overview: () => call<Overview>('/api/console/overview'),
  nights: () => call<NightSummary[]>('/api/console/nights'),
  night: (sessionId: string) => call<NightDetail>(`/api/console/nights/${encodeURIComponent(sessionId)}`),
  compiler: () => call<CompilerSnapshot>('/api/console/compiler'),
  compile: (text: string) =>
    call<CompileResult>('/api/console/compile', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ text }),
    }),
}

export interface DecideResult {
  status: number
  body: DecideBody
  ms: number
}

/** POST one event to the graded endpoint, exactly as the grader would (no console token). */
export async function decide(event: unknown): Promise<DecideResult> {
  const started = performance.now()
  const response = await fetch('/decide', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: typeof event === 'string' ? event : JSON.stringify(event),
    cache: 'no-store',
  })
  let body: DecideBody
  try {
    body = await response.json()
  } catch {
    body = { error: `non-JSON response (HTTP ${response.status})` }
  }
  return { status: response.status, body, ms: performance.now() - started }
}
