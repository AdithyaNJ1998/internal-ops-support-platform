import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', '')
  if (mode === 'production' && !env.VITE_API_BASE?.trim()) {
    throw new Error(
      'VITE_API_BASE is required for production builds. Set it to the backend API URL, for example https://your-api.onrender.com/api',
    )
  }
  return {
    plugins: [react()],
  }
})
