const takaFormat = new Intl.NumberFormat('en-IN') // lakh grouping: 1,00,000

export const taka = (n: number | null | undefined): string =>
  n === null || n === undefined ? '–' : `৳${takaFormat.format(n)}`

export const num = (n: number | null | undefined): string =>
  n === null || n === undefined ? '–' : takaFormat.format(n)

/** "2026-12-10T23:20:00+06:00" -> "23:20:00" (event times are already Dhaka local). */
export const clock = (ts: string | null | undefined): string => (ts ? ts.slice(11, 19) : '–')

/** Hour bucket ISO -> "22:00–23:00". */
export const hourRange = (bucket: string): string => {
  const h = Number(bucket.slice(11, 13))
  const next = String((h + 1) % 24).padStart(2, '0')
  return `${bucket.slice(11, 16)}–${next}:00`
}

export const wallTime = (epochSeconds: number | null | undefined): string =>
  epochSeconds ? new Date(epochSeconds * 1000).toLocaleTimeString([], { hour12: false }) : '–'

export const duration = (seconds: number | null | undefined): string => {
  if (seconds === null || seconds === undefined) return '–'
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
}

export const ms = (value: number | null | undefined): string =>
  value === null || value === undefined ? '–' : value < 10 ? `${value.toFixed(1)} ms` : `${Math.round(value)} ms`

export const factValue = (v: unknown): string => {
  if (v === null || v === undefined) return 'null'
  if (typeof v === 'string') return `"${v}"`
  return JSON.stringify(v)
}
