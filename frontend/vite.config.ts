import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  optimizeDeps: {
    include: ['maplibre-gl'],
  },
  server: {
    host: process.env.WEB_HOST || '127.0.0.1',
    port: Number(process.env.WEB_PORT || 5173),
    allowedHosts: true,
    proxy: {
      '/api': {
        target:
          process.env.API_PROXY_TARGET ||
          `http://127.0.0.1:${process.env.API_PORT || 8000}`,
        changeOrigin: true,
        // Sends the browser's address to the API so sign-in limits apply per client.
        xfwd: true,
      },
    },
  },
})
