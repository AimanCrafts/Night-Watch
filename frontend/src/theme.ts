export const THEME_KEY = 'nightwatch.console.theme'
export type Theme = 'auto' | 'light' | 'dark'

export const storedTheme = (): string => localStorage.getItem(THEME_KEY) ?? 'auto'

export function applyTheme(theme: string): void {
  if (theme === 'light' || theme === 'dark') document.documentElement.setAttribute('data-theme', theme)
  else document.documentElement.removeAttribute('data-theme')
}
