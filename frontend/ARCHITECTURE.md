# AtlasLLM — LLM Layer Architecture & Migration

This document covers the refactor that replaced the `window.claude` browser global
with **AtlasLLM**, a provider-based LLM abstraction. Nothing else in CinemaAI changed.

## Architecture

```
Live Transcript (Voice Runtime — recognition)
        │
        ▼
Organization Runtime  (engine.js: retrieval · memory · selection · validation)
        │   calls ONLY AtlasLLM.stream(...) / AtlasLLM.complete(...)
        ▼
┌─────────────────────────────────────────────┐
│                 AtlasLLM                      │   src/llm/AtlasLLM.js
│  • reads VITE_LLM_PROVIDER at startup          │   single gateway, browser-side
│  • forwards the request to BackendProvider     │   NO vendor SDK, NO API key
│  • forwards streamed tokens                    │   in the browser bundle
│  • handles cancellation & provider errors      │
└───────────────┬───────────────────────────────┘
                │  fetch('/api/llm/stream')  (SSE, same-origin, proxied by vite.config.js)
                ▼
┌─────────────────────────────────────────────┐
│            server/index.js (Node)             │   the ONLY place an API key lives
│  • reads OPENAI_API_KEY / ANTHROPIC_API_KEY    │
│  • walks the provider chain, streams SSE back  │
│  • aborts upstream the instant the client      │
│    disconnects (barge-in / unmount / reset)     │
└───────────────┬───────────────────────────────┘
        ┌───────┴────────┬─────────────┬─────────────┐
        ▼                ▼             ▼             ▼
  streamOpenAI()   streamAnthropic()  (streamGemini)  (streamOllama/Local/…)
  Responses API    Messages API        one new function per provider —
  streaming        streaming           register in PROVIDERS, no client changes
        │                │
        ▼                ▼
   Streaming Response  ──────►  Organization Runtime  ──►  Voice Runtime  ──►  Speech Output
```

Confirmed end-to-end flow:

`Live Transcript → Organization Runtime → AtlasLLM → server/index.js (backend) → Configured Vendor → Streaming Response (SSE) → Organization Runtime → Voice Runtime → Speech Output`

## Contract (`interfaces/LLMProvider.js`)

Every provider implements exactly:

- `stream(request, handlers)` — forwards tokens via `handlers.onToken` as they arrive (no full-response buffering), resolves with the accumulated text.
- `complete(request)` — convenience, built on `stream()`.
- `cancel()` — aborts the in-flight request.

The Organization Runtime never calls a provider-specific method — only `AtlasLLM.stream` / `AtlasLLM.complete`.

## Provider selection (dependency injection)

`VITE_LLM_PROVIDER` (client) chooses the preferred provider chain, forwarded to
the backend on every request:

```
VITE_LLM_PROVIDER=openai              → server tries streamOpenAI
VITE_LLM_PROVIDER=openai,anthropic    → server tries streamOpenAI, then streamAnthropic on failure
```

Changing only that variable switches providers. No code changes. The rest of
CinemaAI is unaware of which provider is active — and the browser never is
either, since the chain is only ever executed server-side.

## Backend (`server/index.js`)

The browser never imports a vendor SDK, never sets `dangerouslyAllowBrowser`,
and never holds an API key. `AtlasLLM` → `BackendProvider` forwards every
request over `fetch('/api/llm/stream')` to a small Node HTTP server
(`server/index.js`, zero dependencies, Node 18+) which:

- holds `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` (server env only, never `VITE_`-prefixed),
- calls the vendor's streaming HTTP API directly (Responses API / Messages API),
- re-emits each token to the client as an SSE `data: {"token": "…"}` event
  (true pass-through streaming — no buffering, first byte forwarded immediately),
- aborts the upstream vendor request the instant the client disconnects
  (`req.on('close', () => controller.abort())`), so `AtlasLLM.cancel()` on the
  client tears down the whole chain in one hop,
- walks the provider chain server-side for failover, but never fails over
  once a token has been sent (would double-speak).

`vite.config.js` proxies `/api` to the backend in dev so the client can call a
same-origin relative path in both dev and prod.

Gemini, Grok, Ollama, Local models, Azure OpenAI, OpenRouter — each is one function:

1. Add a `streamX()` function to `server/index.js` following the `streamOpenAI` /
   `streamAnthropic` shape (forward tokens via the `onToken` callback, return full text).
2. Add one line to the `PROVIDERS` map.

No client, Voice Runtime, Organization Runtime, Atlas orchestration, state
machine, event system, or UI changes.

## Error handling

The backend normalizes failures — missing API key, `401`, `429` (rate limit),
`5xx` (provider unavailable), network errors, and cancellation — into plain
`Error`s forwarded to the client as an SSE `error` event, surfaced through the
runtime's existing `.catch()` path. Atlas never crashes; with no key or on any
failure it falls back to its built-in templated spoken response.

## Environment variables

```
# client (Vite/browser)
VITE_LLM_PROVIDER=openai
VITE_ATLAS_VOICE_LANG=en-US

# server (server/index.js) — never exposed to the browser
PORT=8787
OPENAI_API_KEY=
OPENAI_MODEL=                 # optional (default gpt-4o-mini)
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=               # optional (default claude-3-5-sonnet-latest)
```

Only `VITE_`-prefixed variables are ever bundled into the browser build; the
rest are read exclusively by the Node process running `server/index.js`.

## Dependencies

The client has no LLM-vendor dependency at all (`openai` / `@anthropic-ai/sdk`
were removed from `package.json` — the browser bundle no longer contains
either SDK). `server/index.js` uses only Node's built-in `http` and global
`fetch` (Node 18+) — no new dependencies to install.

## Migration summary

**New files**
- `src/llm/interfaces/LLMProvider.js`
- `src/llm/providers/BackendProvider.js` — the client's only provider; talks to `server/index.js`.
- `src/llm/AtlasLLM.js`
- `server/index.js` — Node backend; the only place a vendor API key lives.

**Modified files**
- `src/AtlasOS.jsx` — imports `AtlasLLM`; the two spoken-reply call sites
  (`speakAtlas`, `speakSpecialist`) call `AtlasLLM.stream(...)` / `AtlasLLM.complete(...)`.
  `engine.js` is now imported eagerly (was a pointless dynamic import). Added
  `AtlasLLM.cancel()` on interrupt/specialist-switch/exit/unmount, mic node
  disconnects on unmount, and perf timing marks throughout the voice pipeline.
- `.env.example` — split into client (`VITE_*`) vs server-only vars.
- `package.json` — removed `openai` / `@anthropic-ai/sdk` (client no longer needs a vendor SDK); added `server` script.
- `vite.config.js` — proxies `/api` to the backend.
- `index.html` — dropped the now-unused `api.openai.com` / `api.anthropic.com` preconnects.
- `README.md` — LLM layer + backend docs.

**Removed**
- `src/llm/providers/OpenAIProvider.js` / `AnthropicProvider.js` — deleted from
  the client; their logic now lives server-side in `server/index.js`, without
  `dangerouslyAllowBrowser` since a trusted Node process is holding the key.
- Every `window.claude` reference across the project → **zero remaining**. No
  browser globals, no runtime-specific injections.

## Unchanged (confirmed)

- ✅ UI — unchanged
- ✅ Voice Runtime — unchanged
- ✅ Organization Runtime (`engine.js`) — unchanged
- ✅ Atlas orchestration — unchanged
- ✅ State machine / event system — unchanged

Only the LLM implementation was replaced.
