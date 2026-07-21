// CinemaAI — Orchestration event bridge
// Forwards the engine's local orchestration events to the backend (server/index.js),
// which fans them out over SSE. This is the real event-driven wire: the browser never
// polls for mission/executive state, and any other connected client would see the
// same live event stream. UI responsiveness never depends on the round trip — AtlasOS
// updates its own view immediately and forwards events here fire-and-forget.
let _connectionState = 'idle';   // idle | connecting | open | closed
export function getConnectionState() { return _connectionState; }

export function emitOrchestrationEvent(type, payload) {
  try {
    fetch('/api/orchestrate/emit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type, payload, ts: Date.now() }),
    }).catch(() => {});
  } catch (_) {}
}

// Reconnects on its own (native EventSource retry), but we surface connection state
// for the debug overlay and guard against duplicate subscriptions from a caller that
// forgets to unsubscribe first.
let _es = null;
export function subscribeOrchestrationEvents(onEvent) {
  if (_es) { try { _es.close(); } catch (_) {} _es = null; }
  _connectionState = 'connecting';
  try {
    _es = new EventSource('/api/orchestrate/stream');
    _es.onopen = () => { _connectionState = 'open'; };
    _es.onerror = () => { _connectionState = 'closed'; };   // EventSource auto-retries
    _es.onmessage = (m) => {
      if (!m.data || m.data.charAt(0) === ':') return;
      try { onEvent(JSON.parse(m.data)); } catch (_) {}
    };
  } catch (_) { _connectionState = 'closed'; }
  return () => { _connectionState = 'idle'; try { _es && _es.close(); } catch (_) {} _es = null; };
}

