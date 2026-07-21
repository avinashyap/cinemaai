# CinemaAI — Operating System

An AI Operating System for Creative Intelligence. **Atlas** sits at the center and coordinates a living organization of six specialist agents — you speak naturally, Atlas orchestrates, and you watch the organization think, collaborate, and respond in real time.

This is the full source for the CinemaAI hero interface, ported to a standard **Vite + React** project so it runs and builds locally in VS Code.

## Requirements

- **Node.js 18+** (Node 20 LTS recommended)
- npm 9+ (bundled with Node). pnpm/yarn work too.

## Quick start

```bash
npm install
npm run dev
```

Vite prints a local URL (default http://localhost:5173) and opens it automatically. Edit any file in `src/` and the page hot-reloads.

## Scripts

- `npm run server` — start the LLM backend (`server/index.js`) on `:8787` (reads `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`)
- `npm run dev` — start the Vite dev server with hot-module reload, proxying `/api` to the backend
- `npm run build` — production build to `dist/`
- `npm run preview` — serve the built `dist/` locally to verify the production bundle (also proxies `/api`)

## Environment variables

All runtime features work with **no configuration** — the app is fully client-side and degrades gracefully. Optional settings live in `.env`:

```bash
cp .env.example .env
```

### LLM layer (AtlasLLM)

Atlas's spoken replies are produced by **AtlasLLM**, a provider abstraction. The
runtime only ever calls `AtlasLLM.stream(...)` / `AtlasLLM.complete(...)` — it
never knows which model answers, and it never talks to a vendor directly.
Every request is forwarded over `fetch('/api/llm/stream')` to **`server/index.js`**,
a small Node backend that is the only place an API key ever lives. The browser
bundle contains no vendor SDK, no `dangerouslyAllowBrowser`, and no secret.

Run both processes in dev:

```bash
npm run server   # starts the backend on :8787 (reads OPENAI_API_KEY / ANTHROPIC_API_KEY)
npm run dev      # starts Vite on :5173, proxies /api to :8787
```

- `VITE_LLM_PROVIDER` (client) — `openai` (default) or `anthropic`, or a
  comma-separated list for failover. Changing this alone swaps providers; no code changes.
- `OPENAI_API_KEY` / `OPENAI_MODEL` (server-only) — OpenAI, Responses API, streaming.
- `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` (server-only) — Anthropic, Messages API, streaming.

With no key set, the backend returns an error and Atlas falls back to its
built-in templated responses — nothing crashes.

- `VITE_ATLAS_VOICE_LANG` — override the speech-synthesis language (BCP-47, default `en-US`).

Vite only exposes variables prefixed with `VITE_` to the browser; everything else
in `.env` is read exclusively by `server/index.js` and never bundled.

Adding **Gemini, Ollama, Local, Azure OpenAI, OpenRouter, Grok** is a one-file job:
add a `streamX()` function to the `PROVIDERS` map in `server/index.js`. The client
(`AtlasLLM` / `BackendProvider`) never changes.

## Voice runtime & browser support

CinemaAI is voice-first. It uses the **Web Speech API** (`SpeechRecognition` + `SpeechSynthesis`), the **Web Audio API** for the live microphone meter, and `requestAnimationFrame` for the canvas organization field.

- **Chrome / Edge** — full support (live recognition + synthesis).
- **Safari** — synthesis works; recognition is partial.
- **Firefox** — synthesis works; recognition is limited.

The **first click enables the microphone** (browsers require a user gesture). If the mic is denied — or the browser lacks the Speech API — the app falls back cleanly to a click-driven runtime with sample missions. Nothing freezes.

## Project structure

```
cinemaai-app/
├── index.html            # Vite entry
├── package.json
├── vite.config.js        # Vite + @vitejs/plugin-react; proxies /api to the backend (dev AND preview)
├── .env.example          # environment template (client VITE_* vs server-only vars)
├── .vscode/
│   └── extensions.json   # recommended editor extensions
├── server/
│   └── index.js          # LLM backend — the only place a vendor API key lives; zero dependencies
└── src/
    ├── main.jsx          # React root (StrictMode)
    ├── AtlasOS.jsx       # the Atlas interface — canvas field, states, voice runtime, panel
    ├── engine.js         # modular orchestration engine (knowledge, memory, agent selection, validation)
    ├── dc-logic.js       # thin React base class the component is authored against
    ├── specialists.js    # specialist roster — single source of truth for the ring + engine
    ├── log.js            # tiny structured logger (perf instrumentation, dev-only debug output)
    ├── voice/
    │   └── AtlasVoice.js  # Atlas's voice identity — synthesis tuning, voice ranking, cadence, sonic signature
    ├── llm/              # AtlasLLM — provider abstraction (the only LLM gateway)
    │   ├── AtlasLLM.js         # single gateway; reads VITE_LLM_PROVIDER, forwards to BackendProvider
    │   ├── interfaces/
    │   │   └── LLMProvider.js  # the contract every provider implements
    │   └── providers/
    │       └── BackendProvider.js  # the client's ONLY provider — fetches /api/llm/stream (SSE)
    └── styles.css        # fonts, resets, keyframes
```

### Architecture

- **`engine.js`** is the framework-agnostic "brain": conversation → knowledge retrieval → memory → reasoning → agent selection → collaboration → validation → final response. It is imported eagerly by the component (a small, always-needed module — no bundle-size benefit to lazy-loading it).
- **`AtlasOS.jsx`** is the "body": the canvas gravitational field, the six specialist phenomena, the six-state Organization Runtime (Sleep → Listening → Understanding → Collaborating → Validation → Response → Settling), the full-duplex Voice Runtime (streaming recognition, barge-in, voice preloading, exponential-backoff restart), the contextual panel, an ARIA live region for screen-reader parity, and performance-timing marks (mic ready, recognition start, end-of-turn, retrieval, prompt build, provider request, first token, final token, TTS start, playback start, total response time) logged via `log.js`.
- **`server/index.js`** is the only LLM-facing network boundary: it holds the API keys, calls the vendor streaming APIs, and re-emits tokens to the browser over SSE. The browser never sees a key, an SDK, or `dangerouslyAllowBrowser`.

All lifecycle resources (RAF loop, event listeners, microphone stream + AudioContext + source/analyser nodes, speech recognition, in-flight LLM requests, timers, live region) are cleaned up on unmount and are StrictMode-safe.

## Building from a clean environment

```bash
rm -rf node_modules dist
npm install
npm run build      # → dist/
npm run preview    # serve the production build
```

`npm run build` type-checks nothing (plain JSX, no TypeScript) and emits an optimized bundle with sourcemaps to `dist/`.
