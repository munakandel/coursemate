import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// COURSEMATE_BROWSER=1 builds the online demo (GitHub Pages): the app talks to
// src/lib/browser/api.js, which runs search and the language model inside the browser,
// instead of the FastAPI backend. Normal `npm run dev` / `npm run build` are unchanged.
const browserDemo = process.env.COURSEMATE_BROWSER === '1'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  base: browserDemo ? (process.env.COURSEMATE_BASE || '/coursemate/') : '/',
  resolve: {
    alias: browserDemo
      ? [{ find: /^\.\.\/lib\/api$/, replacement: fileURLToPath(new URL('./src/lib/browser/api.js', import.meta.url)) }]
      : [],
  },
  worker: { format: 'es' },
})
