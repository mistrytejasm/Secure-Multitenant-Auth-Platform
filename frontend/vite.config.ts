import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The SPA talks to the API through a same-origin proxy, so the HttpOnly
// refresh cookie (SameSite=Strict, Path=/api/v1/auth) works without CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: process.env.VITE_API_PROXY_TARGET ?? 'http://localhost:8000', changeOrigin: false },
      '/health': { target: process.env.VITE_API_PROXY_TARGET ?? 'http://localhost:8000' },
    },
  },
  build: { sourcemap: false },
})
