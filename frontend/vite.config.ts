import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// The built console is served by the engine itself at /console (same origin, no CORS).
// `npm run dev` proxies the API to a running engine; in dev only, the proxy adds the
// CONSOLE_TOKEN from ../.env so you are not asked for it. Nothing from .env reaches the browser bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', '')
  const target = env.ENGINE_URL || 'http://127.0.0.1:8000'
  const token = env.CONSOLE_TOKEN
  return {
    base: '/console/',
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      proxy: {
        '/api': { target, headers: token ? { authorization: `Bearer ${token}` } : undefined },
        '/decide': target,
        '/health': target,
      },
    },
    // assetsInlineLimit 0: the console's CSP only allows fonts from its own origin, never data: URIs.
    build: { outDir: 'dist', sourcemap: false, chunkSizeWarningLimit: 900, assetsInlineLimit: 0 },
  }
})
