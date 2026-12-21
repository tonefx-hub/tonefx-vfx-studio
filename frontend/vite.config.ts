import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The page is the studio's (dist/, served by the backend). In dev the API is on the backend's own port.
export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 4000 },
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api': { target: `http://127.0.0.1:${process.env.TONEFX_STUDIO_PORT ?? 8160}`, changeOrigin: false },
      '/mcp': { target: `http://127.0.0.1:${process.env.TONEFX_STUDIO_PORT ?? 8160}`, changeOrigin: false },
    },
  },
})
