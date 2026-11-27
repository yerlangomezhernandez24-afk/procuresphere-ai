import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: { include: ['src/**/*.test.ts'] },
  server: {
    host: '127.0.0.1',
    port: 5277,
    strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:' + (process.env.PROCURE_API_PORT ?? '8107') } },
  },
})
