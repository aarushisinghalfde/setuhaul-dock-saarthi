import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `vite --mode mock` loads .env.mock (VITE_MOCK=1): the whole UI runs on in-browser fixtures, no backend.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://localhost:8000' } },
  build: { sourcemap: true, outDir: 'dist' },
})
