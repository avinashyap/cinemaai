import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    open: true,
    // Forward LLM calls to the backend (server/index.js) — the browser never talks
    // to OpenAI/Anthropic directly, so no vendor SDK or API key ships in the client.
    proxy: { '/api': { target: 'http://localhost:8787', changeOrigin: true } },
  },
  // `vite preview` (serving the production build after `npm run build`) does NOT
  // inherit `server.proxy` — it has its own, separate proxy option. Without this,
  // POST /api/llm/stream under `vite preview` falls through to the SPA history
  // fallback and resolves 200 with index.html instead of reaching server/index.js,
  // which is exactly "200 but the backend never logs anything."
  preview: {
    proxy: { '/api': { target: 'http://localhost:8787', changeOrigin: true } },
  },
  build: { target: 'es2020', sourcemap: 'hidden' },
});
