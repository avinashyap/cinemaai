import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  // The single source of truth for env lives at the repo root (../.env) — the
  // backend reads it too. Without this, Vite would look only in frontend/ (its
  // own root), find no .env, and silently fall back to code defaults — which
  // meant VITE_ORCHESTRATOR=backend was never applied and the app ran the
  // local engine.js orchestrator instead of the Python Atlas backend. Vite
  // only ever exposes VITE_*-prefixed vars to client code, so server-only
  // secrets in ../.env (API keys) are never bundled.
  envDir: '..',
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
  // No source maps in the production bundle: `sourcemap: 'hidden'` still emitted
  // .map files into dist/assets/, which nginx serves publicly, exposing the
  // original source. `false` omits them entirely. This affects `vite build`
  // only — the dev server's source maps are independent and remain on.
  build: { target: 'es2020', sourcemap: false },
});
