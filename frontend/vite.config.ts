/// <reference types="vitest/config" />
import fs from 'node:fs'
import path from 'node:path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  // ports come from backend/.env (same source as start.ps1). The '' prefix makes
  // loadEnv also expose process env, and a launcher that sets PORT for *this*
  // dev server would otherwise point the /api proxy back at Vite itself — so
  // read PORT from the file itself, never from the process.
  const backendDir = path.resolve(__dirname, '../backend')
  const env = loadEnv(mode, backendDir, '')
  const envFile = path.join(backendDir, '.env')
  const filePort = fs.existsSync(envFile)
    ? /^\s*PORT\s*=\s*"?(\d+)/m.exec(fs.readFileSync(envFile, 'utf8'))?.[1]
    : undefined
  env.PORT = filePort ?? ''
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
