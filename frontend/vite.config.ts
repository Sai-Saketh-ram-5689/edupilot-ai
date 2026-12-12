import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies /api to FastAPI so the browser sees one origin (SSE included).
// EDUPILOT_API points it at another backend, e.g. a demo instance on port 8001.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { '/api': { target: process.env.EDUPILOT_API ?? 'http://127.0.0.1:8000', changeOrigin: true } },
  },
})
