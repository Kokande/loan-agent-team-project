import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  // Только сервер разработки читает токен. В import.meta.env его нет.
  const env = loadEnv(mode, '..', ['AGENT_PORT', 'AGENT_WEB_TOKEN'])
  return {
    plugins: [react()],
    server: {
      cors: false,
      proxy: {
        '^/api/v1/(info|invoke|get|chats|clients)(\\?|$)': {
          target: `http://127.0.0.1:${env.AGENT_PORT || '8000'}`,
          headers: { Authorization: `Bearer ${env.AGENT_WEB_TOKEN || ''}` },
          bypass(req) {
            if (req.headers['x-chat-client'] !== 'web') return false
          },
        },
      },
    },
  }
})
