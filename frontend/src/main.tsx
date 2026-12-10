import '@fontsource-variable/red-hat-text'
import '@fontsource-variable/red-hat-display'
import '@fontsource-variable/red-hat-mono'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { applyTheme, storedTheme } from './theme'
import './styles.css'

applyTheme(storedTheme()) // before the first paint, so a saved theme never flashes

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
