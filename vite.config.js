import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // Forward API calls to the Django brain backend
      '/api': {
        target: 'http://127.0.0.1:8004',
        changeOrigin: true,
      },
      // AI-generated thumbnails served by Django
      '/media': {
        target: 'http://127.0.0.1:8004',
        changeOrigin: true,
      },
    },
  },
})
