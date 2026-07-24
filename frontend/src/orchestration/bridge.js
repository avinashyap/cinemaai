// CinemaAI — Orchestration event bridge
// Forwards the engine's local orchestration events to the backend (server/index.js),
// which fans them out over SSE. This is the real event-driven wire: the browser never
// polls for mission/executive state, and any other connected client would see the
// same live event stream. UI responsiveness never depends on the round trip — AtlasOS
// updates its own view immediately and forwards events here fire-and-forget.
let _connectionState = 'idle';   // idle | connecting | open | closed
export function getConnectionState() { return _connectionState; }

// Delivers an event straight to every current in-page listener — no network
// round trip, no dependence on the SSE stream being connected at all. Used
// for data that already arrived reliably by another path (the `project`
// field on the main turn's own `done` frame) so the workspace still opens
// even if the separate orchestration SSE connection happened to be down or
// mid-reconnect when the backend published its own copy of the event.
export function dispatchLocalOrchestrationEvent(type, payload) {
  const evt = { type, payload, ts: Date.now() };
  _listeners.forEach((fn) => { try { fn(evt); } catch (_) {} });
}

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
// for the debug overlay.
//
// ONE EventSource, MANY listeners. The previous implementation closed the existing
// connection on every subscribe, so a second subscriber silently stole the stream
// from the first — fine while exactly one consumer existed, but it means adding any
// second listener (Mission Control) would stop AtlasOS receiving events. Listeners
// are now held in a set: the socket opens on the first subscribe and closes when the
// last one unsubscribes. The exported API is unchanged.
let _es = null;
const _listeners = new Set();

function _openStream() {
  if (_es) return;
  _connectionState = 'connecting';
  try {
    _es = new EventSource('/api/orchestrate/stream');
    _es.onopen = () => { _connectionState = 'open'; };
    _es.onerror = () => { _connectionState = 'closed'; };   // EventSource auto-retries
    _es.onmessage = (m) => {
      if (!m.data || m.data.charAt(0) === ':') return;
      let evt;
      try { evt = JSON.parse(m.data); } catch (_) { return; }
      // A throwing listener must never take down the stream for the others.
      _listeners.forEach((fn) => { try { fn(evt); } catch (_) {} });
    };
  } catch (_) { _connectionState = 'closed'; }
}

function _closeStreamIfIdle() {
  if (_listeners.size) return;
  _connectionState = 'idle';
  try { _es && _es.close(); } catch (_) {}
  _es = null;
}

export function subscribeOrchestrationEvents(onEvent) {
  if (typeof onEvent !== 'function') return () => {};
  _listeners.add(onEvent);
  _openStream();
  return () => { _listeners.delete(onEvent); _closeStreamIfIdle(); };
}

