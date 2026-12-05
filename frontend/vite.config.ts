/// <reference types="vitest/config" />
import path from 'node:path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  // ports come from backend/.env (same source as start.ps1)
  const env = loadEnv(mode, path.resolve(__dirname, '../backend'), '')
  return {
    plugins: [react()],
    server: {
      port: Number(env.FRONTEND_PORT || 5173),
      strictPort: true,
      allowedHosts: true,
      proxy: {
        '/api': { target: `http://127.0.0.1:${env.PORT || 8701}`, changeOrigin: false },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      globals: true,
    },
  }
})
