import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const devApiTarget = process.env.VITE_DEV_API_TARGET || 'http://127.0.0.1:8004'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // Forward API calls to the Django brain backend. The target is
      // configurable so the same source works locally and in NAS Compose.
      '/api': {
        target: devApiTarget,
        changeOrigin: true,
      },
      // AI-generated thumbnails served by Django
      '/media': {
        target: devApiTarget,
        changeOrigin: true,
      },
    },
  },
})
