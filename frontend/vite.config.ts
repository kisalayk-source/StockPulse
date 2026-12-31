import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

const apiProxy = {
  '/api': {
    target: process.env.STOCKPULSE_API_PROXY || 'http://127.0.0.1:8000',
    changeOrigin: true,
    timeout: 600_000,
  },
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    allowedHosts: ['stockapp', 'stockapp.local', 'stockapp.lan', 'stockpulse.trade', '.lan', '.local'],
    proxy: apiProxy,
  },
  preview: {
    host: true,
    allowedHosts: ['stockapp', 'stockapp.local', 'stockapp.lan', 'stockpulse.trade', '.lan', '.local'],
    proxy: apiProxy,
  },
  // SPA routes for /trading-agent and /settings/risk-management
  appType: 'spa',
  test: {
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    css: true,
    // Fork workers often time out on Windows; threads pool is stable here.
    pool: 'threads',
  },
})
